# SPDX-License-Identifier: Apache-2.0
"""What the compiler knows about the library in evm/library.

A function here is replaced by the instructions beside it, and a type here has
that many words and no visible fields. Each function's source says the same.
"""

from keccak import keccak

# Types whose fields only the functions below may touch.
TYPES = {
    "evm::word::U256": 1,
    "evm::int::I256": 1,
    "evm::bytes::Bytes": 1,
    "evm::items::Items": 1,
    "evm::env::Address": 1,
    "evm::env::Env": 0,
    "evm::store::Slot": 1,
    "evm::store::Map": 1,
    "evm::store::List": 1,
    "evm::store::Text": 1,
    # One that isn't the first in its slot takes none of its own.
    "evm::store::Packed": lambda program, generics: int(generics[0][1] == 0),
    "evm::store::Row": lambda program, generics: generics[1][1] * program.words(generics[0]),
}
# Those whose references are slots.
STORED = {"evm::store::Slot", "evm::store::Map", "evm::store::List", "evm::store::Row", "evm::store::Text", "evm::store::Packed"}

LOW = (1 << 128) - 1
ACCOUNT = (1 << 160) - 1
SHORT = (1 << 32) - 1


def value(make):
    """A function whose results are these expressions over its arguments' words."""

    def build(at, results, words, generics):
        return at.put(results, make(*words))

    return build


def op(name):
    return value(lambda *words: [(name, *words)])


def swapped(name):
    return value(lambda a, b: [(name, b, a)])


def join(high, low):
    if isinstance(high, int) and isinstance(low, int):
        return high << 128 | low
    return low if high == 0 else ("OR", ("SHL", 128, high), low)


def plus(a, b):
    return ("ADD", b, a) if isinstance(b, int) else ("ADD", a, b)


def length_of(pointer):
    """A string's length. It never changes, so this isn't MLOAD, whose result a write may change."""
    return ("LEN", ("MLOAD", pointer))


def within(at, pointer, place, size):
    """Check that these bytes are inside a string."""
    return at.guard(("GT", plus(place, size), length_of(pointer)), 0x32)


def word_at(at, results, words, generics):
    pointer, place = words
    return [*within(at, pointer, place, 32), *at.put(results, [("MLOAD", inside(pointer, place))])]


def new_bytes(at, results, words, generics):
    (length,) = words
    (here,) = at.f.fresh()
    end = ("AND", (1 << 256) - 32, ("ADD", 63, length))
    return [
        ("set", here, ("FREE",)),
        ("do", "FREE", ("ADD", ("r", here), end)),
        ("do", "MSTORE", ("r", here), length),
        *at.put(results, [("r", here)]),
    ]


def set_word(at, results, words, generics):
    pointer, place, word = words
    return [*within(at, pointer, place, 32), ("do", "MSTORE", inside(pointer, place), word)]


def set_last(at, results, words, generics):
    pointer, place, word = words
    end = ("LT", place, length_of(pointer))
    return [*at.guard(("ISZERO", end), 0x32), ("do", "MSTORE", inside(pointer, place), word)]


def set_start(at, results, words, generics):
    pointer, selector = words
    return [*within(at, pointer, 0, 4), ("do", "MSTORE", ("ADD", 32, ("MLOAD", pointer)), ("SHL", 224, selector))]


def inside(pointer, place=0):
    """The address of a byte of a string."""
    return ("ADD", 32, plus(("MLOAD", pointer), place))


def filled(length, *copy):
    """A new string that an instruction copies from somewhere."""

    def build(at, results, words, generics):
        (size, here) = at.f.fresh(2)
        return [
            ("set", size, length(*words)),
            *new_bytes(at, [here], [("r", size)], generics),
            ("do", copy[0], ("ADD", 32, ("r", here)), copy[1](*words), ("r", size)),
            *at.put(results, [("r", here)]),
        ]

    return build


def code_of(at, results, words, generics):
    """A new string with the code at an address."""
    env, of = words
    (size, here) = at.f.fresh(2)
    return [
        ("set", size, ("EXTCODESIZE", of)),
        *new_bytes(at, [here], [("r", size)], generics),
        ("do", "EXTCODECOPY", of, ("ADD", 32, ("r", here)), 0, ("r", size)),
        *at.put(results, [("r", here)]),
    ]


def do(make):
    def build(at, results, words, generics):
        return [("do", *make(*words))]

    return build


def put(at, results, words, generics):
    pointer, place, other = words
    size = length_of(other)
    return [*within(at, pointer, place, size), ("do", "MCOPY", inside(pointer, place), inside(other), size)]


def copy_input(at, results, words, generics):
    env, place, size, to, start = words
    return [*within(at, to, start, size), ("do", "CALLDATACOPY", inside(to, start), place, size)]


def part(at, results, words, generics):
    pointer, place, size = words
    copy = filled(lambda *words: size, "MCOPY", lambda *words: inside(pointer, place))
    return [*within(at, pointer, place, size), *copy(at, results, words, generics)]


def new_items(at, results, words, generics):
    """In memory, how many items there is room for, how many there are, and the items."""
    (room,) = words
    (here,) = at.f.fresh()
    size = 32 * at.p.words(generics[0])
    return [
        ("set", here, ("FREE",)),
        ("do", "FREE", ("ADD", ("r", here), ("ADD", 64, ("MUL", size, room)))),
        ("do", "MSTORE", ("r", here), room),
        *at.put(results, [("r", here)]),
    ]


def count_of(pointer):
    """How many items there are. Unlike their room, this changes."""
    return ("MLOAD", ("ADD", 32, ("MLOAD", pointer)))


def item_at(at, results, words, generics):
    """The address of an item."""
    pointer, i = words
    return at.put(results, [place_of(at, pointer, i, generics)])


def place_of(at, pointer, i, generics):
    return ("ADD", ("ADD", 64, ("MLOAD", pointer)), ("MUL", 32 * at.p.words(generics[0]), i))


def add_item(at, results, words, generics):
    pointer, *value = words
    count, here = at.f.fresh(2)
    return [
        ("set", count, count_of(pointer)),
        ("set", here, place_of(at, pointer, ("r", count), generics)),
        *(("do", "MSTORE", ("ADD", 32 * i, ("r", here)), word) for i, word in enumerate(value)),
        ("do", "MSTORE", ("ADD", 32, ("MLOAD", pointer)), ("ADD", 1, ("r", count))),
    ]


def packed(at, results, words, generics):
    """One of the numbers in a slot."""
    (slot,) = words
    start, bits = (g[1] for g in generics)
    return at.put(results, [("AND", (1 << bits) - 1, ("SHR", start, ("SLOAD", slot)))])


def set_packed(at, results, words, generics):
    slot, number = words
    start, bits = (g[1] for g in generics)
    others = ((1 << 256) - 1) ^ (((1 << bits) - 1) << start)
    return [("do", "SSTORE", slot, ("OR", ("SHL", start, number), ("AND", others, ("SLOAD", slot))))]


def entry(at, results, words, generics):
    """The slot of a map's value."""
    at.p.first_in_slot(generics[0])
    slot, key = words
    return [("do", "MSTORE", 0, key), ("do", "MSTORE", 32, slot), *at.put(results, [("KECCAK256", 0, 64)])]


def item(at, results, words, generics):
    """The slot of a list's item."""
    at.p.first_in_slot(generics[0])
    slot, i = words
    size = at.p.words(generics[0])
    further = i if size == 1 else ("MUL", size, i)
    return [("do", "MSTORE", 0, slot), *at.put(results, [("ADD", ("KECCAK256", 0, 32), further)])]


def text_word(at, results, words, generics):
    """The slot of a long string's word."""
    slot, i = words
    return [("do", "MSTORE", 0, slot), *at.put(results, [("ADD", ("KECCAK256", 0, 32), i)])]


def neighbour(at, results, words, generics):
    """The slot of a row's item."""
    at.p.first_in_slot(generics[0])
    slot, i = words
    size = at.p.words(generics[0])
    return at.put(results, [("ADD", slot, i if size == 1 else ("MUL", size, i))])


def attached(at, results, words, generics):
    env, i = words
    back = ("SUB", ("CODESIZE",), ("MUL", 32, plus(1, i) if isinstance(i, int) else ("ADD", 1, i)))
    return [("do", "CODECOPY", 0, back, 32), *at.put(results, [("MLOAD", 0)])]


def panicking(code):
    return lambda at, results, words, generics: [("panic", code)]


def log(count):
    def make(env, *words):
        *topics, data = words
        return (f"LOG{count}", inside(data), length_of(data), *topics)

    return do(make)


def mark(number):
    """What stands in the code for the address of a contract's part. No other number is like it.

    Crotal is what Perch was called before. The word stays, since the bytecode that was proved has these marks.
    """
    return int.from_bytes(b"\xc0" + keccak(f"crotal part {number}".encode())[:19], "big")


def compare(name):
    """An `Ordering`: 0 for less, 1 for equal and 2 for greater."""

    def build(at, results, words, generics):
        a, b = at.f.fresh(2)
        return [
            ("set", a, ("MLOAD", words[0])),
            ("set", b, ("MLOAD", words[1])),
            *at.put(results, [(name, ("r", a), ("r", b))]),
        ]

    return build


def nothing(at, results, words, generics):
    return []


def drop_items(at, results, words, generics):
    """The end of a list. Memory isn't given back, so this does nothing, as long as its items do nothing then."""
    drop = at.p.method(generics[-1], 0, ())
    if not at.p.harmless(*drop):
        at.fail("a list of values that do something when they are dropped")
    return []


WORD = "evm::word::impl-U256::"
INT = "evm::int::impl-I256::"
BYTES = "evm::bytes::impl-Bytes::"
ENV = "evm::env::impl-Env::"
ADDRESS = "evm::env::impl-Address::"
STORE = "evm::store::"
ITEMS = "evm::items::impl-Items-T::"
PACKED = STORE + "impl-Packed-AT-BITS::"
FUNCTIONS = {
    WORD + "ZERO": value(lambda: [0]),
    WORD + "ONE": value(lambda: [1]),
    WORD + "MAX": value(lambda: [(1 << 256) - 1]),
    WORD + "new": value(lambda high, low: [join(high, low)]),
    WORD + "from": value(lambda low: [low]),
    WORD + "low": value(lambda x: [("AND", LOW, x)]),
    WORD + "high": value(lambda x: [("SHR", 128, x)]),
    "evm::word::impl-Ord-for-U256::cmp": compare("CMP"),
    "evm::int::impl-Ord-for-I256::cmp": compare("SCMP"),
    WORD + "is": op("EQ"),
    WORD + "below": op("LT"),
    WORD + "wrapping_add": op("ADD"),
    WORD + "wrapping_sub": op("SUB"),
    WORD + "wrapping_mul": op("MUL"),
    WORD + "over": op("DIV"),
    WORD + "modulo": op("MOD"),
    WORD + "add_mod": op("ADDMOD"),
    WORD + "mul_mod": op("MULMOD"),
    WORD + "wrapping_pow": op("EXP"),
    WORD + "leading_zeros": op("CLZ"),
    WORD + "and": op("AND"),
    WORD + "or": op("OR"),
    WORD + "xor": op("XOR"),
    WORD + "flip": op("NOT"),
    WORD + "left": swapped("SHL"),
    WORD + "right": swapped("SHR"),
    INT + "ZERO": value(lambda: [0]),
    INT + "of": value(lambda x: [x]),
    INT + "bits": value(lambda x: [x]),
    INT + "from": value(lambda x: [x]),
    INT + "low": value(lambda x: [("SIGNEXTEND", 15, x)]),
    INT + "is_negative": value(lambda x: [("SLT", x, 0)]),
    INT + "below": op("SLT"),
    INT + "right": swapped("SAR"),
    BYTES + "new": new_bytes,
    BYTES + "len": value(lambda pointer: [length_of(pointer)]),
    BYTES + "word": word_at,
    BYTES + "set_word": set_word,
    BYTES + "set_start": set_start,
    BYTES + "put": put,
    BYTES + "slice": part,
    BYTES + "set_last": set_last,
    BYTES + "hash": value(lambda pointer: [("KECCAK256", inside(pointer), length_of(pointer))]),
    "evm::bytes::Bytes::impl-Drop::drop": nothing,
    STORE + "impl-Slot::get": value(lambda slot: [("SLOAD", slot)]),
    STORE + "impl-Slot::set": do(lambda slot, word: ("SSTORE", slot, word)),
    "evm::items::Items::impl-Drop::drop": drop_items,
    "core::ops::impl-Drop-for-T-N::drop": drop_items,
    ITEMS + "new": new_items,
    ITEMS + "len": value(lambda pointer: [count_of(pointer)]),
    ITEMS + "room": value(lambda pointer: [length_of(pointer)]),
    ITEMS + "item": item_at,
    ITEMS + "item_mut": item_at,
    ITEMS + "add": add_item,
    PACKED + "get": packed,
    PACKED + "put": set_packed,
    STORE + "impl-Map-V::at": entry,
    STORE + "impl-Map-V::at_mut": entry,
    STORE + "impl-List-V::len": value(lambda slot: [("SLOAD", slot)]),
    STORE + "impl-List-V::item": item,
    STORE + "impl-List-V::item_mut": item,
    STORE + "impl-List-V::resize": do(lambda slot, length: ("SSTORE", slot, length)),
    STORE + "impl-Row-V-N::item": neighbour,
    STORE + "impl-Row-V-N::item_mut": neighbour,
    STORE + "impl-Text::head": value(lambda slot: [("SLOAD", slot)]),
    STORE + "impl-Text::set_head": do(lambda slot, word: ("SSTORE", slot, word)),
    STORE + "impl-Text::item": text_word,
    STORE + "impl-Text::item_mut": text_word,
    "evm::refuse::overflow": panicking(0x11),
    "evm::refuse::zero_division": panicking(0x12),
    "evm::refuse::no_variant": panicking(0x21),
    "evm::refuse::nothing_left": panicking(0x31),
    "evm::refuse::out_of_range": panicking(0x32),
    "evm::refuse::too_long": panicking(0x41),
    "evm::abi::part_address": lambda at, results, words, generics: at.put(results, [mark(generics[0][1])]),
    "evm::env::Env::impl-Drop::drop": nothing,
    ADDRESS + "of": value(lambda word: [("AND", ACCOUNT, word)]),
    ADDRESS + "bits": value(lambda x: [x]),
    ENV + "caller": value(lambda env: [("CALLER",)]),
    ENV + "this": value(lambda env: [("ADDRESS",)]),
    ENV + "value": value(lambda env: [("CALLVALUE",)]),
    ENV + "size": value(lambda env: [("AND", SHORT, ("CALLDATASIZE",))]),
    ENV + "word": value(lambda env, place: [("CALLDATALOAD", place)]),
    ENV + "input": filled(lambda env, place, length: length, "CALLDATACOPY", lambda env, place, length: place),
    ENV + "copy_input": copy_input,
    ENV + "attached": attached,
    ENV + "trailing": filled(
        lambda env: ("SUB", ("CODESIZE",), ("code", "end")), "CODECOPY", lambda env: ("code", "end")
    ),
    ENV + "embedded": filled(
        lambda env, place, length: length, "CODECOPY", lambda env, place, length: ("ADD", ("code", "start"), place)
    ),
    ENV + "code_size": value(lambda env, of: [("AND", SHORT, ("EXTCODESIZE", of))]),
    ENV + "code_hash": value(lambda env, of: [("EXTCODEHASH", of)]),
    ENV + "code": code_of,
    ENV + "time": value(lambda env: [("TIMESTAMP",)]),
    ENV + "block_number": value(lambda env: [("NUMBER",)]),
    ENV + "chain": value(lambda env: [("CHAINID",)]),
    ENV + "base_fee": value(lambda env: [("BASEFEE",)]),
    ENV + "blob_base_fee": value(lambda env: [("BLOBBASEFEE",)]),
    ENV + "gas_limit": value(lambda env: [("GASLIMIT",)]),
    ENV + "coinbase": value(lambda env: [("COINBASE",)]),
    ENV + "randao": value(lambda env: [("PREVRANDAO",)]),
    ENV + "block_hash": value(lambda env, number: [("BLOCKHASH", number)]),
    ENV + "blob_hash": value(lambda env, i: [("BLOBHASH", i)]),
    ENV + "origin": value(lambda env: [("ORIGIN",)]),
    ENV + "gas_price": value(lambda env: [("GASPRICE",)]),
    ENV + "gas": value(lambda env: [("GAS",)]),
    ENV + "balance": value(lambda env, of: [("BALANCE", of)]),
    ENV + "own_balance": value(lambda env: [("SELFBALANCE",)]),
    ENV + "temporary": value(lambda env, slot: [("TLOAD", slot)]),
    ENV + "set_temporary": do(lambda env, slot, word: ("TSTORE", slot, word)),
    ENV + "peek": value(lambda env, state, slot: [("SLOAD", slot)]),
    ENV + "call": value(
        lambda env, state, to, value, data: [("CALL", ("GAS",), to, value, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "look": value(
        lambda env, state, to, data: [("STATICCALL", ("GAS",), to, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "delegate": value(
        lambda env, state, to, data: [("DELEGATECALL", ("GAS",), to, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "call_with_gas": value(
        lambda env, state, gas, to, value, data: [("CALL", gas, to, value, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "look_with_gas": value(
        lambda env, state, gas, to, data: [("STATICCALL", gas, to, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "delegate_with_gas": value(
        lambda env, state, gas, to, data: [("DELEGATECALL", gas, to, inside(data), length_of(data), 0, 0)]
    ),
    ENV + "destroy": lambda at, results, words, generics: [("stop", "SELFDESTRUCT", words[2])],
    ENV + "create": value(lambda env, state, value, data: [("CREATE", value, inside(data), length_of(data))]),
    ENV + "create_at": value(
        lambda env, state, value, data, salt: [("CREATE2", value, inside(data), length_of(data), salt)]
    ),
    ENV + "answered": value(lambda env: [("AND", SHORT, ("RETURNDATASIZE",))]),
    ENV + "answer": filled(lambda env: ("RETURNDATASIZE",), "RETURNDATACOPY", lambda env: 0),
    ENV + "log0": log(0),
    ENV + "log1": log(1),
    ENV + "log2": log(2),
    ENV + "log3": log(3),
    ENV + "log4": log(4),
}


def panic(at, results, words, generics):
    return [("stop", "REVERT", 0, 0)]


def failed_operator(at, results, words, generics):
    """An operator of Rattle's own integers. Its reasons are numbered in core's `panicking.rt`."""
    reason = words[0]
    if isinstance(reason, int):
        return [("panic", 0x12 if reason >= 8 else 0x11)]
    return [("panic", ("ADD", 0x11, ("GT", reason, 7)))]


def in_part(kept):
    """What differs in a part of a contract, which finds this many kept words before the input."""

    def after(place):
        return plus(place, 32 * kept)

    def copied(at, results, words, generics):
        env, place, size, to, start = words
        return copy_input(at, results, (env, after(place), size, to, start), generics)

    def attached(at, results, words, generics):
        env, i = words
        if isinstance(i, int):
            return at.put(results, [("CALLDATALOAD", 32 * (kept - 1 - i)) if i < kept else 0])
        there = ("CALLDATALOAD", ("MUL", 32, ("SUB", kept - 1, i)))
        return at.put(results, [("MUL", ("LT", i, kept), there)])

    return {
        ENV + "size": value(lambda env: [("AND", SHORT, ("SUB", ("CALLDATASIZE",), 32 * kept))]),
        ENV + "word": value(lambda env, place: [("CALLDATALOAD", after(place))]),
        ENV + "input": filled(
            lambda env, place, length: length, "CALLDATACOPY", lambda env, place, length: after(place)
        ),
        ENV + "copy_input": copied,
        ENV + "attached": attached,
    }


def find(name):
    if name.startswith("core::panicking::failed_operator"):
        return failed_operator
    if name.startswith("core::panicking::") or name == "core::process::abort":
        return panic
    return FUNCTIONS.get(name)
