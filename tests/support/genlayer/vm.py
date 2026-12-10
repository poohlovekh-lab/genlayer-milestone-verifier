"""VM result types and the leader/validator runner.

`run_nondet` mirrors the SDK contract documented in genlayer.vm:

* the leader runs once and its return value becomes the calldata;
* the validator receives either ``Return(calldata)`` or the leader's error;
* a validator that returns a non-bool is a TypeError;
* a rejected leader result fails the whole call (the harness raises a
  ``[CONSENSUS]`` UserError, where GenVM would rotate to another leader).
"""

from .types import Lazy


class UserError(Exception):
    """Business error raised by contract code."""

    def __init__(self, data, /):
        super().__init__()
        self.data = data

    def __str__(self):
        return "UserError(%r)" % (self.data,)

    def __eq__(self, other):
        if not isinstance(other, UserError):
            return False
        return self.data == other.data

    def __hash__(self):
        return hash(self.data)


class VMError:
    def __init__(self, message):
        self.message = message

    def __str__(self):
        return "VMError(%s)" % self.message


class Return:
    def __init__(self, calldata):
        self.calldata = calldata

    def __eq__(self, other):
        return isinstance(other, Return) and self.calldata == other.calldata

    def __repr__(self):
        return "Return(%r)" % (self.calldata,)


def unpack_result(result):
    if isinstance(result, UserError):
        raise result
    if isinstance(result, VMError):
        raise UserError("vm error: " + result.message)
    return result.calldata


def run_nondet(leader_fn, validator_fn, /, **kwargs):
    def evaluate():
        try:
            leader_value = leader_fn()
        except UserError as err:
            accepted = validator_fn(err)
            if accepted is True:
                raise
            raise UserError("[CONSENSUS] validators disagreed with the leader failure")

        result = Return(leader_value)
        accepted = validator_fn(result)
        if accepted is True:
            return leader_value
        if accepted is False:
            raise UserError("[CONSENSUS] validators rejected the leader result")
        raise TypeError("validator function returned non-bool %r" % (accepted,))

    return Lazy(evaluate)


def run_nondet_unsafe(leader_fn, validator_fn, /):
    return run_nondet(leader_fn, validator_fn)


def spawn_sandbox(fn, *, allow_write_ops=False):
    return Lazy(lambda: Return(fn()))
