"""Contract base class: gives declared class annotations zero-value defaults,
which is what the real SDK does when storage is read before being written."""

import typing

from .storage import DynArray, TreeMap
from .types import Address, i8, i16, i32, i64, i128, i256, u8, u16, u32, u64, u128, u256

_INT_TYPES = (u8, u16, u32, u64, u128, u256, i8, i16, i32, i64, i128, i256)


def _origin(annotation):
    """TreeMap[str, X] is a generic alias; reduce it to TreeMap."""
    origin = typing.get_origin(annotation)
    return origin if origin is not None else annotation


def _zero_value(annotation):
    base = _origin(annotation)
    if base is TreeMap:
        return TreeMap()
    if base is DynArray:
        return DynArray()
    if base is Address:
        return Address.ZERO
    if base is str:
        return ""
    if base is bool:
        return False
    if base in _INT_TYPES:
        return 0
    return None


class Contract:
    """Base class for intelligent contracts under test."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        annotations = {}
        for klass in reversed(type(self).__mro__):
            annotations.update(getattr(klass, "__annotations__", {}) or {})
        if name in annotations:
            value = _zero_value(annotations[name])
            object.__setattr__(self, name, value)
            return value
        raise AttributeError("%r object has no attribute %r" % (type(self).__name__, name))


def deploy(*args, **kwargs):
    raise NotImplementedError("contract deployment is not modelled by the test harness")


def get_at(*args, **kwargs):
    raise NotImplementedError("cross-contract calls are not modelled by the test harness")
