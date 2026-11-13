"""Pure cold-graph algorithm tests (port of Weaver coldgraph.go) — no DB, no LLM."""
import unittest

from dream.storage.coldgraph_algo import (
    Block, CGEdge, CGNode, ColdGraph, ColdParams, apply_stamps_in_place,
    block_signature, compute_stamp_ops, content_hash,
)


def _node(nid, kind, state, **payload):
    return CGNode(id=nid, kind=kind, state=state, payload=payload)


def _edge(src, dst, rel="yields"):
    return CGEdge(src=src, rel=rel, dst=dst)


class HotColdTests(unittest.TestCase):
    def test_live_intent_ancestors_and_direct_children_stay_hot(self):
        # begin#1 -> intent#2(done) -> intent#3(running); intent#3 -> fact#4.
        # fact#5 hangs off the settled intent#2 (not a live branch) -> cold.
        nodes = [_node(1, "begin", "open"), _node(2, "intent", "done"),
                 _node(3, "intent", "running"), _node(4, "fact", "confirmed"),
                 _node(5, "fact", "confirmed")]
        edges = [_edge(1, 2, "spawns"), _edge(2, 3, "spawns"),
                 _edge(3, 4), _edge(2, 5)]
        g = ColdGraph(nodes, edges)
        hot = g.hot_set()
        self.assertEqual(hot, {1, 2, 3, 4})   # whole chain to the live intent + its fresh fact
        self.assertEqual(g.structural_cold(hot), {5})

    def test_only_intent_and_fact_fold(self):
        nodes = [_node(1, "finding", "confirmed"), _node(2, "goal", "open"),
                 _node(3, "digest", "active"), _node(4, "fact", "confirmed"),
                 _node(5, "intent", "done")]
        g = ColdGraph(nodes, [])
        self.assertEqual(g.structural_cold(g.hot_set()), {4, 5})

    def test_covers_edges_do_not_create_reachability(self):
        # A digest covering a fact must not make the fact hot or connect it causally.
        nodes = [_node(1, "intent", "running"), _node(2, "fact", "confirmed"),
                 _node(9, "digest", "active")]
        edges = [_edge(9, 2, "covers")]
        g = ColdGraph(nodes, edges)
        self.assertEqual(g.hot_set(), {1})
        self.assertEqual(g.structural_cold(g.hot_set()), {2})

    def test_eligible_cold_requires_debounce(self):
        nodes = [_node(2, "intent", "done"), _node(3, "fact", "confirmed"),
                 _node(4, "fact", "confirmed")]
        g = ColdGraph(nodes, [])
        cold = g.structural_cold(g.hot_set())
        stamps = {2: 0, 3: 8, 4: None}
        params = ColdParams(r=6, k=2)
        # round 10: #2 cold 10 rounds (eligible), #3 cold 2 (not yet), #4 unstamped.
        self.assertEqual(g.eligible_cold(cold, stamps, 10, params), {2})
        self.assertEqual(g.eligible_cold(cold, stamps, 14, params), {2, 3})


class StampOpsTests(unittest.TestCase):
    def test_stamp_first_cold_clear_revived_never_restamp(self):
        struct_cold = {2, 3}
        stamps = {2: 5, 3: None, 4: 1}   # #4 was cold but is now hot (revived)
        ops = compute_stamp_ops(struct_cold, stamps, 10)
        self.assertEqual(ops, [(3, True, 10), (4, False, 10)])  # #2 already stamped -> untouched
        apply_stamps_in_place(stamps, ops)
        self.assertEqual(stamps, {2: 5, 3: 10, 4: None})


class GroupingTests(unittest.TestCase):
    def test_connected_cold_nodes_form_one_block(self):
        nodes = [_node(2, "intent", "done"), _node(3, "fact", "confirmed"),
                 _node(4, "fact", "confirmed")]
        edges = [_edge(2, 3), _edge(2, 4)]
        g = ColdGraph(nodes, edges)
        blocks = g.group({2, 3, 4}, ColdParams(r=2, k=2))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].members, [2, 3, 4])
        self.assertEqual(blocks[0].anchors, [])

    def test_shared_parent_rescues_flat_leaves_under_hot_hub(self):
        # Hot running intent#1 produces flat cold facts #2,#3,#4 (no edges among them).
        nodes = [_node(1, "intent", "running"), _node(2, "fact", "confirmed"),
                 _node(3, "fact", "confirmed"), _node(4, "fact", "confirmed")]
        edges = [_edge(1, 2), _edge(1, 3), _edge(1, 4)]
        g = ColdGraph(nodes, edges)
        blocks = g.group({2, 3, 4}, ColdParams(r=2, k=2))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].members, [2, 3, 4])
        self.assertEqual(blocks[0].anchors, [1])   # the hot hub anchors but is not a member

    def test_singleton_below_k_is_dropped(self):
        nodes = [_node(1, "intent", "running"), _node(2, "fact", "confirmed")]
        g = ColdGraph(nodes, [_edge(1, 2)])
        self.assertEqual(g.group({2}, ColdParams(r=2, k=2)), [])

    def test_digest_parent_is_not_an_anchor(self):
        nodes = [_node(2, "fact", "confirmed"), _node(3, "fact", "confirmed"),
                 _node(9, "digest", "active")]
        edges = [_edge(9, 2, "covers"), _edge(9, 3, "covers")]
        g = ColdGraph(nodes, edges)
        # covers excluded -> #2,#3 are singletons with no real parent -> no block.
        self.assertEqual(g.group({2, 3}, ColdParams(r=2, k=2)), [])


class SignatureTests(unittest.TestCase):
    def test_signature_stable_until_content_changes(self):
        n2 = _node(2, "intent", "done", summary="probe login")
        n3 = _node(3, "fact", "confirmed", summary="login ok", confidence="observed")
        b = Block(members=[2, 3], anchors=[])
        hashes = {2: content_hash(n2), 3: content_hash(n3)}
        sig1 = block_signature(b, hashes)
        self.assertEqual(sig1, block_signature(b, hashes))
        n3.payload["summary"] = "login rate-limited"
        hashes[3] = content_hash(n3)
        self.assertNotEqual(sig1, block_signature(b, hashes))

    def test_anchor_content_change_invalidates_signature(self):
        n2 = _node(2, "fact", "confirmed", summary="x")
        anchor = _node(1, "intent", "done", summary="parent intent")
        b = Block(members=[2], anchors=[1])
        hashes = {2: content_hash(n2), 1: content_hash(anchor)}
        sig1 = block_signature(b, hashes)
        anchor.state = "exhausted"
        hashes[1] = content_hash(anchor)
        self.assertNotEqual(sig1, block_signature(b, hashes))

    def test_content_hash_tracks_state_and_payload(self):
        n = _node(2, "fact", "confirmed", summary="a")
        h1 = content_hash(n)
        n.state = "dismissed"
        self.assertNotEqual(h1, content_hash(n))


if __name__ == "__main__":
    unittest.main()