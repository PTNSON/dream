"""Pure cold-graph algorithms (port of ScopeWeaver agent/coldgraph.go).

Deliberately free of any DB or LLM dependency so the hot/cold judgment, connectivity
grouping and the same-parent singleton rescue can be unit-tested in isolation. Callers
translate store rows into the light CGNode/CGEdge structs and feed the per-node
bookkeeping (cold_since stamps, content hashes) alongside.

Edge direction convention (matches Dream exploration_edges + exploration._lineage):
every edge src->dst means src is the parent/upstream and dst the child/downstream, for
ALL relations (yields: intent->fact, derived_from/spawns: parent->child). "Downstream"
therefore follows src->dst. The derived digest layer (rel='covers') is filtered out so
it can never distort causal reachability or grouping.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

LIVE_INTENT_STATES = frozenset({"open", "running", "paused"})
FOLDABLE_KINDS = frozenset({"intent", "fact"})


@dataclass(frozen=True)
class ColdParams:
    r: int = 6   # debounce: a node must be continuously inactive >= r planner rounds
    k: int = 2   # min block size to fold; k=2 skips only degenerate singletons


@dataclass
class CGNode:
    id: int
    kind: str
    state: str
    payload: dict = field(default_factory=dict)


@dataclass
class CGEdge:
    src: int
    rel: str
    dst: int


@dataclass
class Block:
    members: list[int]   # sorted; the nodes this digest covers
    anchors: list[int]   # sorted; external (non-member) parents, context only


def _is_live_intent(n: CGNode) -> bool:
    return n.kind == "intent" and n.state in LIVE_INTENT_STATES


class ColdGraph:
    """In-memory adjacency view over real exploration edges (covers excluded)."""

    def __init__(self, nodes: list[CGNode], edges: list[CGEdge]):
        self.nodes: dict[int, CGNode] = {n.id: n for n in nodes}
        self.children: dict[int, list[int]] = {}   # src -> [dst] (downstream)
        self.parents: dict[int, list[int]] = {}    # dst -> [src] (upstream)
        for e in edges:
            if e.rel == "covers":
                continue
            if e.src not in self.nodes or e.dst not in self.nodes:
                continue
            self.children.setdefault(e.src, []).append(e.dst)
            self.parents.setdefault(e.dst, []).append(e.src)

    def hot_set(self) -> set[int]:
        """A node is hot iff it is a live intent, an ancestor of a live intent, or a
        direct child of a live intent (its freshly produced facts). Any live branch
        keeps the whole upstream chain hot. Iterative to tolerate deep chains/cycles."""
        hot: set[int] = set()
        stack = [n.id for n in self.nodes.values() if _is_live_intent(n)]
        while stack:
            nid = stack.pop()
            if nid in hot:
                continue
            hot.add(nid)
            stack.extend(self.parents.get(nid, ()))
        for n in self.nodes.values():
            if _is_live_intent(n):
                hot.update(self.children.get(n.id, ()))
        return hot

    def structural_cold(self, hot: set[int]) -> set[int]:
        """Foldable nodes that are currently not hot, before the >= r debounce."""
        return {nid for nid, n in self.nodes.items()
                if n.kind in FOLDABLE_KINDS and nid not in hot}

    def eligible_cold(self, struct_cold: set[int], stamps: dict[int, int | None],
                      round_no: int, params: ColdParams) -> set[int]:
        """Narrow structural_cold to nodes continuously cold for >= r rounds."""
        out: set[int] = set()
        for nid in struct_cold:
            cs = stamps.get(nid)
            if cs is not None and round_no - cs >= params.r:
                out.add(nid)
        return out

    def group(self, node_set: set[int], params: ColdParams) -> list[Block]:
        """Partition node_set into foldable blocks via two union-find passes:
        (1) connect cold nodes joined by a real exploration edge;
        (2) connect LEFTOVER singletons that share a common direct parent (rescues the
            'hot hub + flat dead leaves' fan-out) without disturbing any >= 2 block.
        Only components of size >= k survive."""
        uf = _UnionFind(node_set)
        for src in node_set:
            for dst in self.children.get(src, ()):
                if dst in node_set:
                    uf.union(src, dst)
        by_parent: dict[int, list[int]] = {}
        for ids in uf.components().values():
            if len(ids) != 1:
                continue   # only rescue singletons; never re-shuffle >= 2 blocks
            s = ids[0]
            for par in self.parents.get(s, ()):
                pn = self.nodes.get(par)
                if pn is None or pn.kind == "digest":
                    continue   # anchor must be a real node, not a digest
                by_parent.setdefault(par, []).append(s)
        for sibs in by_parent.values():
            if len(sibs) < 2:
                continue   # a lone cold child under a parent stays a true singleton
            for i in range(1, len(sibs)):
                uf.union(sibs[0], sibs[i])
        blocks: list[Block] = []
        for ids in uf.components().values():
            if len(ids) < params.k:
                continue
            members = sorted(ids)
            member_set = set(members)
            anchor_set: set[int] = set()
            for m in members:
                for par in self.parents.get(m, ()):
                    if par in member_set:
                        continue
                    pn = self.nodes.get(par)
                    if pn is None or pn.kind == "digest":
                        continue
                    anchor_set.add(par)
            blocks.append(Block(members=members, anchors=sorted(anchor_set)))
        blocks.sort(key=lambda b: b.members[0])
        return blocks


def compute_stamp_ops(struct_cold: set[int], stamps: dict[int, int | None],
                      round_no: int) -> list[tuple[int, bool, int]]:
    """Derive cold_since_round changes: stamp a node the round it FIRST goes cold
    (None -> round_no), clear the stamp when it is no longer cold (revived/hot). Never
    re-stamp an already-stamped cold node — that preserves 'how long it has been cold'.
    Returns (id, set, round) tuples sorted by id."""
    ops: list[tuple[int, bool, int]] = []
    for nid in sorted(struct_cold):
        if stamps.get(nid) is None:
            ops.append((nid, True, round_no))
    for nid, cs in stamps.items():
        if cs is not None and nid not in struct_cold:
            ops.append((nid, False, round_no))
    ops.sort(key=lambda o: o[0])
    return ops


def apply_stamps_in_place(stamps: dict[int, int | None],
                          ops: list[tuple[int, bool, int]]) -> None:
    for nid, set_, rnd in ops:
        stamps[nid] = rnd if set_ else None


def content_hash(node: CGNode) -> str:
    """Change-detection key for one node: hash of its state + canonical payload. Dream
    has no content_version column, so the payload/state hash plays that role (any edit
    invalidates a cached digest body, exactly like Weaver's content_version)."""
    raw = json.dumps({"state": node.state, "payload": node.payload},
                     sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def block_signature(block: Block, hashes: dict[int, str]) -> str:
    """Hash over sorted member ids + each member's content hash, plus anchor ids +
    hashes (an anchor's summary/state change also invalidates the cached body). A
    re-compaction whose block matches an active digest's signature reuses the stored
    body and skips the LLM entirely."""
    h = hashlib.sha256()
    for m in block.members:
        h.update(f"m:{m}:{hashes.get(m, '')};".encode())
    for a in block.anchors:
        h.update(f"a:{a}:{hashes.get(a, '')};".encode())
    return h.hexdigest()


class _UnionFind:
    def __init__(self, node_set: set[int]):
        self.parent = {nid: nid for nid in node_set}

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb

    def components(self) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for nid in self.parent:
            out.setdefault(self.find(nid), []).append(nid)
        return out