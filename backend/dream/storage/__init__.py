"""Two-graph store, assembled from per-concern mixins.

    Store = exploration graph + asset graph + constraints + evidence + retests,
            over one exploration (task).

Add a new storage concern by writing a mixin file and adding it to the Store bases below —
the storage package is split across many files, one per concern.
"""
from __future__ import annotations

from .assets import AssetMixin
from .base import StoreBase
from .coldgraph import ColdGraphMixin
from .constraints import ConstraintMixin
from .db import create_pool
from .evidence import EvidenceMixin
from .exploration import ExplorationMixin
from .report import ReportMixin
from .retest import RetestMixin
from .skills import SkillUsageMixin
from .traces import TraceMixin


class Store(ExplorationMixin, AssetMixin, ConstraintMixin,
            EvidenceMixin, RetestMixin, ReportMixin, ColdGraphMixin,
            SkillUsageMixin, TraceMixin, StoreBase):
    """Facade combining every storage concern. Scoped to one exploration (task)."""


__all__ = ["Store", "create_pool"]
