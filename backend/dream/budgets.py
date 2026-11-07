"""Translate operator budgets to LangGraph's strictly positive step limit."""
from __future__ import annotations

import sys


def recursion_limit(*limits: int) -> int:
    """Zero means unlimited; independently configured positive limits still apply."""
    finite = [limit for limit in limits if limit > 0]
    return min(finite) if finite else sys.maxsize
