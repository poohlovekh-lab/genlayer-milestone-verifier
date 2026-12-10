"""Value types used by the contract: Address, sized integers and Lazy."""

__all__ = [
    "Address",
    "Lazy",
    "bigint",
    "i8",
    "i16",
    "i32",
    "i64",
    "i128",
    "i256",
    "u8",
    "u16",
    "u32",
    "u64",
    "u128",
    "u256",
]

# In the real SDK these are typing.NewType aliases; at runtime they behave like int.
u8 = int
u16 = int
u32 = int
u64 = int
u128 = int
u256 = int
i8 = int
i16 = int
i32 = int
i64 = int
i128 = int
i256 = int
bigint = int


class Lazy:
    """Mirror of genlayer.types.Lazy: evaluates once on get()."""

    def __init__(self, evaluate):
        self._evaluate = evaluate
        self._value = None
        self._done = False

    def get(self):
        if not self._done:
            self._value = self._evaluate()
            self._done = True
        return self._value


class Address:
    """20-byte address, hex in / hex out, like the SDK's Address."""

    SIZE = 20
    ZERO = None  # assigned below

    def __init__(self, value):
        if isinstance(value, Address):
            self._hex = value._hex
            return
        if isinstance(value, (bytes, bytearray)):
            data = bytes(value)
            if len(data) != Address.SIZE:
                raise Exception("invalid address %r" % (data,))
            self._hex = "0x" + data.hex()
            return
        text = str(value).strip()
        if len(text) == 2 + Address.SIZE * 2 and text.lower().startswith("0x"):
            int(text[2:], 16)  # raises on non-hex
            self._hex = text.lower()
            return
        raise Exception("invalid address %r" % (value,))

    @property
    def as_hex(self):
        return self._hex

    @property
    def as_bytes(self):
        return bytes.fromhex(self._hex[2:])

    def __str__(self):
        return self._hex

    def __repr__(self):
        return "Address(%s)" % self._hex

    def __eq__(self, other):
        if isinstance(other, Address):
            return self._hex == other._hex
        return NotImplemented

    def __hash__(self):
        return hash(self._hex)


Address.ZERO = Address("0x" + "00" * 20)
