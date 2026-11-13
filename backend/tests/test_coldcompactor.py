"""ColdCompactor tests (port of Weaver compaction.go) — fake store + fake model, no DB.

Covers: minor folds uncovered cold blocks via the LLM; major reuses unchanged signatures
(skip LLM) and supersedes stale ones; commit-time liveness recheck drops revived members;
compress failure skips a block; concurrency + cooldown; hot nodes never fold.
"""
import unittest

from langchain_core.messages import AIMessage

from dream.agents.coldcompactor import ColdCompactor
from dream.storage.coldgraph_algo import (
    Block, CGEdge, CGNode, ColdParams, block_signature, content_hash,
)


def _node(nid, kind, state, **payload):
    return CGNode(id=nid, kind=kind, state=state, payload=payload)


class FakeStore:
    """In-memory stand-in for the ColdGraphMixin primitives the compactor calls."""

    def __init__(self, nodes, edges, round_no=10, stamps=None):
        self.exp_id = 1
        self._nodes = {n.id: n for n in nodes}
        self._edges = list(edges)
        self._stamps = dict(stamps or {})
        self._digests = {}
        self._covers = {}
        self._next_id = 1000
        self._round = round_no
        self.added = []
        self.superseded = []

    async def load_cold_graph(self):
        return list(self._nodes.values()), list(self._edges)

    async def cold_stamps(self):
        return dict(self._stamps)

    async def round_no(self):
        return self._round

    async def covered_members(self):
        return {m: d for m, d in self._covers.items()
                if self._digests.get(d, {}).get("state") == "active"}

    async def active_digest_nodes(self):
        return [self._digests[k] for k in sorted(self._digests)
                if self._digests[k]["state"] == "active"]

    async def add_digest(self, payload, member_ids):
        did = self._next_id
        self._next_id += 1
        self._digests[did] = {"id": did, "payload": payload, "state": "active"}
        for m in member_ids:
            self._covers[m] = did
        self.added.append((did, payload, list(member_ids)))
        return did

    async def supersede_digests(self, ids):
        for did in ids:
            self._digests[did]["state"] = "superseded"
            self._covers = {m: d for m, d in self._covers.items() if d != did}
        self.superseded.extend(ids)

    # test helpers
    def seed_digest(self, member_ids, signature, generation=1, body="old body"):
        payload = {"summary": body, "member_ids": list(member_ids),
                   "member_count": len(member_ids), "signature": signature,
                   "generation": generation, "anchor_ids": []}
        did = self._next_id
        self._next_id += 1
        self._digests[did] = {"id": did, "payload": payload, "state": "active"}
        for m in member_ids:
            self._covers[m] = did
        return did

    def hashes(self):
        return {n.id: content_hash(n) for n in self._nodes.values()}


class FakeModel:
    def __init__(self, body="COMPRESSED BODY", fail=False, on_call=None):
        self.body = body
        self.fail = fail
        self.on_call = on_call
        self.calls = 0
        self.inputs = []

    async def ainvoke(self, messages):
        self.calls += 1
        self.inputs.append(messages)
        if self.on_call is not None:
            self.on_call()
        if self.fail:
            raise RuntimeError("simulated compressor outage")
        return AIMessage(content=self.body)


def _cold_triangle():
    """Settled intent#2 -> cold facts #3,#4; all stamped cold at round 0, round 10."""
    nodes = [_node(2, "intent", "done", summary="probe login"),
             _node(3, "fact", "confirmed", summary="login ok", confidence="observed"),
             _node(4, "fact", "confirmed", summary="no rate limit", confidence="observed")]
    edges = [CGEdge(2, "yields", 3), CGEdge(2, "yields", 4)]
    return FakeStore(nodes, edges, round_no=10, stamps={2: 0, 3: 0, 4: 0})


def _compactor(store, model, **kw):
    opts = dict(params=ColdParams(r=2, k=2), n=2, m=8, cooldown=0.0, max_fold=40)
    opts.update(kw)
    return ColdCompactor(store, model_getter=lambda: model, **opts)


class MinorTests(unittest.IsolatedAsyncioTestCase):
    async def test_minor_folds_uncovered_cold_block_via_llm(self):
        store = _cold_triangle()
        model = FakeModel()
        comp = _compactor(store, model)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        self.assertIsNotNone(comp._task)
        await comp._task
        self.assertGreaterEqual(model.calls, 1)
        self.assertEqual(len(store.added), 1)
        did, payload, members = store.added[0]
        self.assertEqual(members, [2, 3, 4])
        self.assertEqual(payload["summary"], "COMPRESSED BODY")
        self.assertEqual(payload["generation"], 1)
        self.assertTrue(payload["signature"])
        self.assertEqual(await store.covered_members(), {2: did, 3: did, 4: did})

    async def test_below_threshold_does_nothing(self):
        store = _cold_triangle()
        model = FakeModel()
        comp = _compactor(store, model, n=20, m=8)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        self.assertIsNone(comp._task)
        self.assertEqual(model.calls, 0)
        self.assertEqual(store.added, [])

    async def test_compress_failure_skips_block_without_crashing(self):
        store = _cold_triangle()
        model = FakeModel(fail=True)
        comp = _compactor(store, model)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        await comp._task
        self.assertEqual(model.calls, 1)
        self.assertEqual(store.added, [])   # no digest written on a failed body

    async def test_hot_nodes_are_never_folded(self):
        # Settled intent#2 is an ANCESTOR of live intent#1 -> hot; its lone fact#3 is a
        # singleton (k=2) -> nothing folds.
        nodes = [_node(1, "intent", "running", summary="live"),
                 _node(2, "intent", "done", summary="parent"),
                 _node(3, "fact", "confirmed", summary="leaf")]
        edges = [CGEdge(2, "spawns", 1), CGEdge(2, "yields", 3)]
        store = FakeStore(nodes, edges, round_no=10, stamps={2: 0, 3: 0})
        model = FakeModel()
        comp = _compactor(store, model)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        await comp._task
        self.assertEqual(model.calls, 0)
        self.assertEqual(store.added, [])


class MajorTests(unittest.IsolatedAsyncioTestCase):
    async def test_major_reuses_unchanged_signature_without_llm(self):
        store = _cold_triangle()
        sig = block_signature(Block([2, 3, 4], []), store.hashes())
        store.seed_digest([2, 3, 4], sig, generation=1)
        model = FakeModel()
        comp = _compactor(store, model)
        await comp._major()
        self.assertEqual(model.calls, 0)        # unchanged -> skip the LLM
        self.assertEqual(store.added, [])
        self.assertEqual(store.superseded, [])

    async def test_major_supersedes_stale_and_recompresses_changed(self):
        store = _cold_triangle()
        old_sig = block_signature(Block([2, 3, 4], []), store.hashes())
        old_id = store.seed_digest([2, 3, 4], old_sig, generation=1)
        # A member's content changes -> the block signature no longer matches.
        store._nodes[3].payload["summary"] = "login now rate-limited"
        model = FakeModel(body="NEW BODY")
        comp = _compactor(store, model)
        await comp._major()
        self.assertEqual(store.superseded, [old_id])
        self.assertEqual(model.calls, 1)
        self.assertEqual(len(store.added), 1)
        did, payload, members = store.added[0]
        self.assertEqual(members, [2, 3, 4])
        self.assertEqual(payload["summary"], "NEW BODY")
        self.assertEqual(payload["generation"], 2)   # merged over the gen-1 fragment
        self.assertNotEqual(payload["signature"], old_sig)
        self.assertEqual(await store.covered_members(), {2: did, 3: did, 4: did})


class LivenessTests(unittest.IsolatedAsyncioTestCase):
    async def test_commit_recheck_drops_member_that_revived_during_compress(self):
        store = _cold_triangle()

        def revive():
            # While the body is generating, a new live intent starts producing fact#3,
            # so #3 turns hot and must be dropped from the covers set at commit.
            store._nodes[5] = _node(5, "intent", "running", summary="retest")
            store._edges.append(CGEdge(5, "yields", 3))

        model = FakeModel(on_call=revive)
        comp = _compactor(store, model)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        await comp._task
        self.assertEqual(len(store.added), 1)
        _, _, members = store.added[0]
        self.assertEqual(members, [2, 4])   # #3 revived -> excluded
        self.assertNotIn(3, await store.covered_members())


class ConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_run_at_a_time_and_cooldown(self):
        store = _cold_triangle()
        model = FakeModel()
        comp = _compactor(store, model, cooldown=60.0)
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        first = comp._task
        self.assertIsNotNone(first)
        # A second trigger while running must not start another compaction.
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        self.assertIs(comp._task, first)
        await first
        self.assertEqual(model.calls, 1)
        # After finishing, the cooldown still blocks an immediate re-run.
        comp.on_round(10, {"uncompressed": 3, "active_digests": 0})
        self.assertIs(comp._task, first)
        self.assertEqual(model.calls, 1)
        await comp.aclose()


if __name__ == "__main__":
    unittest.main()