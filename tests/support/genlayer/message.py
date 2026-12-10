"""Message context: the sender the next call is made as."""

from .types import Address

_DEFAULT = "0x" + "00" * 19 + "01"


class _Message:
    def __init__(self):
        self.sender_address = Address(_DEFAULT)
        self.origin_address = Address(_DEFAULT)
        self.contract_address = Address("0x" + "00" * 19 + "0c")
        self.value = 0

    def reset(self, sender=None, value=0):
        address = Address(sender) if sender else Address(_DEFAULT)
        self.sender_address = address
        self.origin_address = address
        self.value = value


message = _Message()
