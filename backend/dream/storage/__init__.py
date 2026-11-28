"""Two-graph store, assembled from per-concern mixins.

    Store = exploitation graph + attack surface (ASM) + constraints + evidence + retests,
            over one exploration (task).

Add a new storage concern by writing a mixin file and adding it to the Store bases below —
the storage package is split across many files, one per concern.
"""
from __future__ import annotations

from .asm import AsmMixin
from .agent_logs import AgentLogMixin
from .base import StoreBase
from .coldgraph import ColdGraphMixin
from .constraints import ConstraintMixin
from .db import create_pool
from .evidence import EvidenceMixin
from .exploration import ExplorationMixin
from .finding_evidence import FindingEvidenceMixin
from .report import ReportMixin
from .retest import RetestMixin
from .skills import SkillUsageMixin
from .traces import TraceMixin
from .sources import SourceContextMixin


class Store(SourceContextMixin, ExplorationMixin, AsmMixin, ConstraintMixin,
            EvidenceMixin, FindingEvidenceMixin, RetestMixin, ReportMixin, ColdGraphMixin,
            SkillUsageMixin, TraceMixin, AgentLogMixin, StoreBase):
    """Facade combining every storage concern. Scoped to one exploration (task)."""


__all__ = ["Store", "create_pool"]
