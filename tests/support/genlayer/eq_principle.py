"""Equivalence-principle convenience wrappers (not used by MilestoneVerifier,
provided so contracts can be swapped in without touching the harness)."""

from .types import Lazy


def strict_eq(fn, /):
    return Lazy(fn)


def prompt_comparative(fn, principle, /, **kwargs):
    return Lazy(fn)


def prompt_non_comparative(fn, task, criteria, /, **kwargs):
    return Lazy(fn)
