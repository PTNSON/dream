"""ColdCompactor — background cold-node compression (port of ScopeWeaver agent/compaction.go).

Ties the pure algorithms (storage/coldgraph_algo.py) to the store (storage/coldgraph.py)
and the LLM. Two modes, exactly like Weaver:

  maintain — cheap, synchronous, once per planner round (store.cold_maintain): stamp/clear
             hot/cold. Never calls the LLM. The engine does this before reading the overview.
  minor/major — background, off the planner hot path: group cold nodes and compress each
             >=2 block into a digest via the LLM. minor folds only the not-yet-covered cold
             set (tiered append); major re-derives the whole grouping from source and merges
             fragments, reusing bodies whose signature is unchanged.

Concurrency: one compaction per task at a time, >=cooldown between runs, and a commit-time
liveness recheck drops any member that revived while the body was being generated so a
digest never covers a hot node. The background task outlives the planner round (its writes
are not gated by the round's budget), mirroring Weaver's context.WithoutCancel.
"""
from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import Callable, Optional

from langchain_core.messages import HumanMessage, SystemMessage

from ..execution import execution_scope
from ..llm import get_compaction_model
from ..storage.coldgraph_algo import (
    Block, ColdGraph, ColdParams, block_signature, content_hash,
)

log = logging.getLogger("dream.coldcompactor")

_COMPRESSION_SYSTEM = (
    "Compact a group of RELATED exploration nodes into an integrated conclusion (body) so the "
    "planner can quickly understand what this area has established.\n"
    "Input is a connected subgraph:\n"
    "- Nodes: one-sentence intent/fact summaries with id, type, state, and confidence when present.\n"
    "- Relationships: lineage edges showing how one node derives from or produces another.\n"
    "- If nodes lack direct edges but share an upstream intent supplied as common parent #p, "
    "synthesize what that intent discovered. The common parent is context, not a member to compact.\n"
    "Write the body as follows:\n"
    "1. Synthesize rather than enumerate. Follow causal relationships: which fact motivated an intent "
    "and which intent produced a conclusion. Do not copy every summary.\n"
    "2. Preserve distinctions between different conclusions instead of merging them into a vague sentence.\n"
    "3. Preserve evidence strength with observed/inferred labels. Inferred negative/uncertain conclusions "
    "remain tentative and open to verification, never definitive.\n"
    "4. Cite source node IDs after each conclusion, such as (#12,#28), so the planner can retrieve originals.\n"
    "5. State only what the input supports; introduce no invented information or judgments.\n"
    "6. Adapt length to the number of distinct conclusions, while remaining substantially shorter than all "
    "input summaries combined.\n"
    "Output only the body."
)

_INPUT_CHAR_LIMIT = 24000   # bound the compressor's own input


def _node_summary(node) -> str:
    if node is None:
        return ""
    p = node.payload or {}
    return p.get("summary") or p.get("title") or p.get("text") or p.get("goal") or ""


def _node_confidence(node) -> str:
    if node is None:
        return ""
    return (node.payload or {}).get("confidence", "")


def _response_text(resp) -> str:
    text = getattr(resp, "text", None)
    if callable(text) and not isinstance(text, str):
        text = text()
    if text is None:
        text = resp.content
    return str(text).strip()


class ColdCompactor:
    """Per-task background compactor. A None store makes every method a safe no-op."""

    def __init__(self, store, *, model_getter: Callable = get_compaction_model,
                 params: Optional[ColdParams] = None, n: int = 20, m: int = 8,
                 cooldown: float = 60.0, max_dur: float = 300.0, max_fold: int = 40,
                 should_stop: Optional[Callable[[], bool]] = None):
        self._store = store
        self._model_getter = model_getter
        self._params = params or ColdParams()
        self._n = n                       # minor trigger: uncompressed eligible-cold >= n
        self._m = m                       # major trigger: active digests >= m
        self._cooldown = cooldown
        self._max_dur = max_dur
        self._max_fold = max_fold         # cap members folded per background run
        self._should_stop = should_stop
        self._running = False
        self._last_run = 0.0
        self._task: Optional[asyncio.Task] = None

    # ---- entry point the engine calls each planner round ------------------

    def on_round(self, round_no: int, stats: dict) -> None:
        """Sync trigger: maintain already ran (stats carry the counts). Launch a background
        minor/major if a threshold is hit and no compaction is running / cooling down."""
        if self._store is None:
            return
        need_minor = (stats.get("uncompressed") or 0) >= self._n
        need_major = (stats.get("active_digests") or 0) >= self._m
        if not need_minor and not need_major:
            return
        if not self._try_start():
            return
        self._task = asyncio.create_task(self._run(need_major), name=f"coldcomp-{self._store.exp_id}")

    async def _run(self, need_major: bool) -> None:
        # Outlive the planner round: a fresh, unrestricted scope (Weaver WithoutCancel) and
        # our own hard timeout, so compaction is never cut by the round's budget.
        try:
            with execution_scope(None):
                async with asyncio.timeout(self._max_dur):
                    if self._stopped():
                        return
                    if need_major:
                        await self._major()
                    else:
                        await self._minor()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — compaction is best-effort, never crash the engine
            log.exception("[coldcompactor] background compaction failed")
        finally:
            self._finish()

    def _stopped(self) -> bool:
        return self._should_stop is not None and self._should_stop()

    # ---- minor: fold the not-yet-covered cold set (tiered append) ---------

    async def _minor(self) -> None:
        g, by_id, stamps, hashes, covered, _active = await self._load()
        eligible = g.eligible_cold(g.structural_cold(g.hot_set()), stamps,
                                   await self._round_no(), self._params)
        uncompressed = {nid for nid in eligible if nid not in covered}
        blocks = g.group(uncompressed, self._params)
        folded = 0
        for b in blocks:
            if folded >= self._max_fold or self._stopped():
                break
            folded += await self._fold_block(g, b, by_id, hashes, self._generation_for(b, None))
        # A minor may have pushed the segment count over M -> merge in the same run.
        active = await self._store.active_digest_nodes()
        if len(active) >= self._m and not self._stopped():
            await self._major()

    # ---- major: re-derive grouping from source, reconcile by signature ----

    async def _major(self) -> None:
        g, by_id, stamps, hashes, _covered, active = await self._load()
        eligible = g.eligible_cold(g.structural_cold(g.hot_set()), stamps,
                                   await self._round_no(), self._params)
        blocks = g.group(eligible, self._params)
        by_sig = {}
        for d in active:
            sig = (d["payload"] or {}).get("signature")
            if sig:
                by_sig[sig] = d
        desired = set()
        to_create = []
        for b in blocks:
            sig = block_signature(b, hashes)
            desired.add(sig)
            if sig in by_sig:
                continue   # unchanged -> reuse the existing digest, skip the LLM
            to_create.append(b)
        # Supersede stale digests FIRST (atomic drop of covers edges) so a member is never
        # covered by both an old and a new digest.
        stale = [d["id"] for d in active
                 if (d["payload"] or {}).get("signature") not in desired]
        if stale:
            await self._store.supersede_digests(stale)
        folded = 0
        for b in to_create:
            if folded >= self._max_fold or self._stopped():
                break
            folded += await self._fold_block(g, b, by_id, hashes, self._generation_for(b, active))

    # ---- fold one block: compress, liveness recheck, write ----------------

    async def _fold_block(self, g: ColdGraph, b: Block, by_id: dict, hashes: dict,
                          generation: int) -> int:
        body = await self._compress(g, b, by_id)
        if not body:
            return 0
        # Re-read fresh state and drop any member that revived while we compressed.
        fresh_nodes, fresh_edges = await self._store.load_cold_graph()
        fresh_hot = ColdGraph(fresh_nodes, fresh_edges).hot_set()
        members = [m for m in b.members if m not in fresh_hot]
        if len(members) < self._params.k:
            return 0   # block revived out from under us — leave those nodes hot
        final = Block(members=members, anchors=b.anchors)
        payload = {
            "summary": body,                       # graph_overview/planner read `summary`
            "member_count": len(members),
            "member_ids": members,
            "anchor_ids": final.anchors,
            "generation": generation,
            "signature": block_signature(final, hashes),
        }
        await self._store.add_digest(payload, members)
        return len(members)

    async def _compress(self, g: ColdGraph, b: Block, by_id: dict) -> str:
        prompt = self._build_input(g, b, by_id)
        try:
            resp = await self._model_getter().ainvoke(
                [SystemMessage(_COMPRESSION_SYSTEM), HumanMessage(prompt)])
            return _response_text(resp)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — a failed body just skips this block
            log.warning("[coldcompactor] compress block %s failed", b.members, exc_info=True)
            return ""

    @staticmethod
    def _build_input(g: ColdGraph, b: Block, by_id: dict) -> str:
        member_set = set(b.members)
        lines = ["[Member nodes to compact]:"]
        for m in b.members:
            n = by_id.get(m)
            kind = n.kind if n else "fact"
            state = n.state if n else ""
            line = f"- #{m} [{kind}/{state}] {_node_summary(n)}"
            conf = _node_confidence(n)
            if conf:
                line += f" (confidence={conf})"
            lines.append(line)
        edge_lines = []
        for m in b.members:
            for to in g.children.get(m, ()):
                if to in member_set:
                    edge_lines.append(f"- #{m} produces/derives -> #{to}")
        if edge_lines:
            lines.append("\n[Lineage edges between members (parent -> child)]:")
            lines.extend(sorted(edge_lines))
        if b.anchors:
            lines.append("\n[Common parent/context anchor: not a member; identifies the intent "
                         "that produced these results]:")
            for a in b.anchors:
                n = by_id.get(a)
                state = n.state if n else ""
                lines.append(f"- #{a} [{state}] {_node_summary(n)}")
        text = "\n".join(lines)
        if len(text) > _INPUT_CHAR_LIMIT:
            text = text[:_INPUT_CHAR_LIMIT] + "\n…[input truncated]"
        return text

    @staticmethod
    def _generation_for(b: Block, active: Optional[list]) -> int:
        if not active:
            return 1
        member_set = set(b.members)
        best = 0
        for d in active:
            p = d["payload"] or {}
            gen = p.get("generation") or 0
            members = p.get("member_ids") or []
            if any(m in member_set for m in members):
                best = max(best, gen)
        return best + 1

    # ---- shared loads -----------------------------------------------------

    async def _load(self):
        nodes, edges = await self._store.load_cold_graph()
        g = ColdGraph(nodes, edges)
        by_id = {n.id: n for n in nodes}
        stamps = await self._store.cold_stamps()
        hashes = {n.id: content_hash(n) for n in nodes}
        covered = await self._store.covered_members()
        active = await self._store.active_digest_nodes()
        return g, by_id, stamps, hashes, covered, active

    async def _round_no(self) -> int:
        return await self._store.round_no()

    # ---- concurrency: one run per task, honoring the cooldown -------------

    def _try_start(self) -> bool:
        if self._running:
            return False
        if self._last_run and monotonic() - self._last_run < self._cooldown:
            return False
        self._running = True
        return True

    def _finish(self) -> None:
        self._running = False
        self._last_run = monotonic()

    async def aclose(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass