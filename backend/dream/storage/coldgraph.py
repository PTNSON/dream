"""ColdGraphMixin — persistence for cold-node compression (port of ScopeWeaver db/digest.go).

As a task runs, settled nodes (terminal intents, confirmed facts) go "cold". Once they
have been cold for a few planner rounds they are FOLDED into a `digest` node (a compact
LLM-compressed body) via `covers` edges. graph_overview then shows the digest instead of
the individual cold nodes, keeping the planner's context small while the graph keeps
growing. The planner can `expand_digest` to recover the folded members' detail on demand.

This mixin is the STORE layer only: primitive reads/writes plus the cheap synchronous
`cold_maintain` (stamp/clear hot/cold). The LLM compression and the background minor/major
runs live in agents/coldcompactor.py; the pure graph algorithms live in coldgraph_algo.py.
"""
from __future__ import annotations

from .base import scrub
from .coldgraph_algo import (
    CGEdge, CGNode, ColdGraph, ColdParams, apply_stamps_in_place, compute_stamp_ops,
)


class ColdGraphMixin:
    # ---- synchronous maintain (no LLM, no fold) ---------------------------

    async def cold_maintain(self, round_no: int, threshold: int,
                            min_fold: int = 2, max_fold: int = 40) -> dict:
        """Stamp newly-cold nodes and clear revived ones, then report the counts that
        drive background compaction. Cheap per planner round; never calls the LLM and
        never folds (folding is the compactor's background job, off the planner hot path).

        Returns {stamped, folded:0, uncompressed, active_digests}: `uncompressed` is the
        number of eligible-cold nodes not yet covered by an active digest (minor trigger),
        `active_digests` the number of live digests (major trigger)."""
        nodes, edges = await self.load_cold_graph()
        g = ColdGraph(nodes, edges)
        stamps = await self.cold_stamps()
        struct_cold = g.structural_cold(g.hot_set())
        ops = compute_stamp_ops(struct_cold, stamps, round_no)
        await self.apply_stamp_ops(ops)
        apply_stamps_in_place(stamps, ops)
        params = ColdParams(r=threshold, k=max(2, min_fold))
        eligible = g.eligible_cold(struct_cold, stamps, round_no, params)
        covered = await self.covered_members()
        uncompressed = sum(1 for nid in eligible if nid not in covered)
        active = await self.active_digest_nodes()
        return {"stamped": True, "folded": 0,
                "uncompressed": uncompressed, "active_digests": len(active)}

    # ---- primitive reads (compactor inputs) -------------------------------

    async def load_cold_graph(self) -> tuple[list[CGNode], list[CGEdge]]:
        """Read the WHOLE graph (no row caps) so compaction sees true reachability."""
        async with self.pool.acquire() as con:
            nrows = await con.fetch(
                "SELECT id, kind, state, payload FROM exploration_nodes "
                "WHERE exploration_id=$1", self.exp_id)
            erows = await con.fetch(
                "SELECT src_id, rel, dst_id FROM exploration_edges "
                "WHERE exploration_id=$1", self.exp_id)
        nodes = [CGNode(id=r["id"], kind=r["kind"], state=r["state"], payload=r["payload"] or {})
                 for r in nrows]
        edges = [CGEdge(src=r["src_id"], rel=r["rel"], dst=r["dst_id"]) for r in erows]
        return nodes, edges

    async def cold_stamps(self) -> dict[int, int | None]:
        """id -> cold_since_round (None when hot/unstamped) for every foldable node."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, cold_since_round FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind IN ('intent','fact')", self.exp_id)
        return {r["id"]: r["cold_since_round"] for r in rows}

    async def round_no(self) -> int:
        async with self.pool.acquire() as con:
            return await con.fetchval("SELECT round_no FROM explorations WHERE id=$1", self.exp_id)

    async def covered_members(self) -> dict[int, int]:
        """member id -> covering ACTIVE digest id. Lowest digest id wins if a member
        somehow carries two covers edges (a torn major write)."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT e.dst_id, e.src_id FROM exploration_edges e "
                "JOIN exploration_nodes d ON d.id=e.src_id AND d.exploration_id=e.exploration_id "
                "WHERE e.exploration_id=$1 AND e.rel='covers' AND d.kind='digest' AND d.state='active' "
                "ORDER BY e.src_id", self.exp_id)
        out: dict[int, int] = {}
        for r in rows:
            out.setdefault(r["dst_id"], r["src_id"])
        return out

    async def active_digest_nodes(self) -> list[dict]:
        """Live digest nodes (state='active'), oldest first, with full payload."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload, state FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='digest' AND state='active' ORDER BY id",
                self.exp_id)
        return [{"id": r["id"], "payload": r["payload"] or {}, "state": r["state"]} for r in rows]

    # ---- primitive writes -------------------------------------------------

    async def apply_stamp_ops(self, ops: list[tuple[int, bool, int]]) -> None:
        if not ops:
            return
        async with self.pool.acquire() as con:
            async with con.transaction():
                for nid, set_, rnd in ops:
                    if set_:
                        await con.execute(
                            "UPDATE exploration_nodes SET cold_since_round=$1 "
                            "WHERE id=$2 AND exploration_id=$3", rnd, nid, self.exp_id)
                    else:
                        await con.execute(
                            "UPDATE exploration_nodes SET cold_since_round=NULL "
                            "WHERE id=$1 AND exploration_id=$2", nid, self.exp_id)

    async def add_digest(self, payload: dict, member_ids: list[int]) -> int:
        """Write one digest node + its covers edges (digest->member) atomically."""
        async with self.pool.acquire() as con:
            async with con.transaction():
                did = await con.fetchval(
                    "INSERT INTO exploration_nodes(exploration_id, kind, payload, state) "
                    "VALUES($1,'digest',$2,'active') RETURNING id",
                    self.exp_id, scrub(payload))
                for m in member_ids:
                    if m == did:
                        continue
                    await con.execute(
                        "INSERT INTO exploration_edges(exploration_id, src_id, dst_id, rel) "
                        "VALUES($1,$2,$3,'covers') ON CONFLICT DO NOTHING",
                        self.exp_id, did, m)
        return did

    async def supersede_digests(self, ids: list[int]) -> None:
        """Retire digests (state->superseded) AND drop their covers edges atomically, so
        the active-coverage set never double-counts a member during a major recompaction.
        The digest node is kept (node_detail can still resolve it)."""
        if not ids:
            return
        async with self.pool.acquire() as con:
            async with con.transaction():
                for did in ids:
                    await con.execute(
                        "DELETE FROM exploration_edges "
                        "WHERE exploration_id=$1 AND src_id=$2 AND rel='covers'", self.exp_id, did)
                    await con.execute(
                        "UPDATE exploration_nodes SET state='superseded' "
                        "WHERE id=$1 AND exploration_id=$2 AND kind='digest'", did, self.exp_id)

    # ---- on-demand restore (planner tool) ---------------------------------

    async def expand_digest(self, digest_id: int) -> list[dict]:
        """Return the detail of nodes a digest folded (covers edges)."""
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT n.id, n.kind, n.state, n.payload FROM exploration_edges e "
                "JOIN exploration_nodes n ON n.id=e.dst_id "
                "WHERE e.exploration_id=$1 AND e.src_id=$2 AND e.rel='covers' ORDER BY n.id",
                self.exp_id, digest_id)
        return [dict(r) for r in rows]

    async def active_digests(self) -> list[dict]:
        async with self.pool.acquire() as con:
            rows = await con.fetch(
                "SELECT id, payload FROM exploration_nodes "
                "WHERE exploration_id=$1 AND kind='digest' AND state='active' "
                "ORDER BY id DESC LIMIT 20", self.exp_id)
        return [{"id": r["id"], **r["payload"]} for r in rows]
