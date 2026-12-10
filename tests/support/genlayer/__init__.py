"""A minimal, in-process stand-in for the GenLayer Python SDK.

The real SDK only runs inside GenVM, and `genlayer-test`'s direct mode needs a
~300 MB GenVM bundle. This package models the same public surface the contract
uses (`import genlayer as gl`, `gl.contract.Contract`, `gl.storage.TreeMap`,
`gl.vm.run_nondet`, `gl.nondet.web`, `gl.nondet.exec_prompt`) so the contract's
state machine and consensus comparison can be exercised with plain ``python3``.

It is deliberately small and deterministic: no crypto, no network. Storage
collections are backed by dict/list, and the non-deterministic layer is replaced
by queues the tests control.

Note: like the SDK, ``genlayer.message`` is the message *context object*
(``gl.message.sender_address``), not the module that defines it.
"""

from . import contract, eq_principle, public, storage, types, vm
from .message import message
from .nondet import nondet
from .types import Address

__all__ = [
    "contract",
    "eq_principle",
    "message",
    "nondet",
    "public",
    "storage",
    "types",
    "vm",
    "Address",
]
