# SPDX-License-Identifier: Apache-2.0
"""Words and truths that may depend on inputs, what they are for given inputs, and how they are written for an SMT solver.

A word that is known is a Python int and a truth that is known a bool, so the same rule can be asked of a real state and of one
that isn't known yet. Every instruction means what it means in `reference.py`, which passes Ethereum's tests. Nothing here has to
be right: what the solver says is only a guess, which `replay.py` tries out.
"""

import hashlib
import sys

import reference

M = 1 << 256
MASK = M - 1


class E:
    """A word, or a truth if `width` is 0. The same term is the same object. `width` is how many bits a word has at most."""

    __slots__ = ("op", "args", "width", "n")
    known = {}

    def __repr__(self):
        return show(self)


def make(op, args, width):
    key = (op, *(id(a) if isinstance(a, E) else a for a in args), len(args))
    e = E.known.get(key)
    if e is None:
        e = E()
        e.op, e.args, e.width, e.n = op, args, width, len(E.known)
        E.known[key] = e
    return e


def var(name, width=256):
    return make("var", (name, width), width)


def sel(name, key):
    """What is at this key in a part of the starting state: storage, transient storage, balances."""
    return make("sel", (name, key), 256)


def width(x):
    return x.bit_length() if isinstance(x, int) else x.width


def show(e, depth=6):
    if not isinstance(e, E):
        return hex(e) if isinstance(e, int) and not isinstance(e, bool) and e > 9999 else str(e)
    if e.op == "var":
        return e.args[0]
    if depth == 0:
        return "..."
    return f"{e.op}({', '.join(show(a, depth - 1) if isinstance(a, (E, int)) else str(a) for a in e.args)})"


# Truths.


def not_(a):
    if isinstance(a, bool):
        return not a
    return a.args[0] if a.op == "not" else make("not", (a,), 0)


def and_(*xs):
    out = []
    for x in xs:
        if x is False:
            return False
        if x is True:
            continue
        out += x.args if x.op == "and" else [x]
    out = list(dict.fromkeys(out))
    if any(not_(x) in out for x in out):
        return False
    return True if not out else out[0] if len(out) == 1 else make("and", tuple(sorted(out, key=lambda e: e.n)), 0)


def or_(*xs):
    return not_(and_(*map(not_, xs)))


def implies(a, b):
    return or_(not_(a), b)


def hash_and_offset(x):
    """A word that is a hash and so much more."""
    if isinstance(x, E):
        if x.op == "hash":
            return x, 0
        if x.op == 0x01 and isinstance(x.args[0], int) and isinstance(x.args[1], E) and x.args[1].op == "hash":
            return x.args[1], x.args[0]
    return None


def eq(a, b):
    if a is b:
        return True
    if isinstance(a, int) and isinstance(b, int):
        return a == b
    if isinstance(a, int):
        a, b = b, a
    if isinstance(b, int):
        if width(b) > a.width:
            return False
        if a.op == "bit":
            return a.args[0] if b == 1 else not_(a.args[0])
        if a.op == "ite":
            return ite_b(a.args[0], eq(a.args[1], b), eq(a.args[2], b))
        if a.op == 0x01 and isinstance(a.args[0], int):
            return eq(a.args[1], (b - a.args[0]) % M)
    # Taken for granted: no hash is a number that somebody chose, or close to another. A replay shows if that is wrong.
    x, y = hash_and_offset(a), hash_and_offset(b)
    if x and isinstance(b, int):
        # Unless it is the hash of something that is known.
        if x[1] == 0 and b in HASHED and HASHED[b][0] == x[0].args[0]:
            return and_(*(eq(p, q) for p, q in zip(x[0].args[1:], HASHED[b][1:])))
        return False
    if x and y:
        if x[1] != y[1] or x[0].args[0] != y[0].args[0]:
            return False
        return and_(*(eq(p, q) for p, q in zip(x[0].args[1:], y[0].args[1:])))
    if isinstance(b, E) and b.n < a.n:
        a, b = b, a
    return make("eq", (a, b), 0)


def ite_b(c, a, b):
    if isinstance(c, bool):
        return a if c else b
    if a is b:
        return a
    return or_(and_(c, a), and_(not_(c), b))


def ite(c, a, b):
    if isinstance(c, bool):
        return a if c else b
    if a is b or (isinstance(a, int) and isinstance(b, int) and a == b):
        return a
    if c.op == "not":
        c, a, b = c.args[0], b, a
    if isinstance(a, int) and isinstance(b, int) and (a, b) == (1, 0):
        return bit(c)
    return make("ite", (c, a, b), max(width(a), width(b)))


def bit(c):
    return int(c) if isinstance(c, bool) else make("bit", (c,), 1)


def truth(x):
    return not_(eq(x, 0))


def lt(a, b):
    if isinstance(a, int) and isinstance(b, int):
        return a < b
    if a is b or (isinstance(b, int) and b == 0):
        return False
    if isinstance(b, int) and width(a) < width(b) and b >= 1 << width(a):
        return True
    if isinstance(a, int) and a >= (1 << width(b)) - 1:
        return False
    if isinstance(a, int) and a == 0:
        return not_(eq(b, 0))
    return make("lt", (a, b), 0)


def le(a, b):
    return not_(lt(b, a))


# Words.


def add(a, b):
    return two(0x01, a, b)


def sub(a, b):
    return two(0x03, a, b)


def flat(o, a, b):
    if isinstance(b, int):
        a, b = b, a
    return a, b


def two(o, a, b):
    """What an instruction makes of two words, the first from the top of the stack."""
    if isinstance(a, int) and isinstance(b, int):
        return pow(a, b, M) if o == 0x0A else reference.TWO[o](a, b)
    # Zero shifted, or the rest of zero: a term of no width would be taken for a truth.
    if (o in (0x1B, 0x1C, 0x1D) and isinstance(b, int) and b == 0) or (o == 0x06 and isinstance(a, int) and a == 0):
        return 0
    if o == 0x01:
        a, b = flat(o, a, b)
        if isinstance(a, int):
            if a == 0:
                return b
            if b.op == 0x01 and isinstance(b.args[0], int):
                return two(0x01, (a + b.args[0]) % M, b.args[1])
        elif b.n < a.n:
            a, b = b, a
        # A number that was added goes to the front, so that a place and so much more are the same however they were added up.
        for x, y in ((a, b), (b, a)):
            if isinstance(x, E) and x.op == 0x01 and isinstance(x.args[0], int) and isinstance(y, E):
                return two(0x01, x.args[0], two(0x01, x.args[1], y))
        return make(o, (a, b), min(256, max(width(a), width(b)) + 1))
    if o == 0x03:
        if a is b:
            return 0
        if isinstance(b, int):
            return two(0x01, (-b) % M, a)
        if isinstance(a, E) and a.op == 0x01:
            if a.args[1] is b:
                return a.args[0]
            if a.args[0] is b:
                return a.args[1]
        return make(o, (a, b), 256)
    if o == 0x02:
        a, b = flat(o, a, b)
        if isinstance(a, int):
            if a in (0, 1):
                return b if a else 0
            if a & (a - 1) == 0:
                return two(0x1B, a.bit_length() - 1, b)
        elif b.n < a.n:
            a, b = b, a
        return make(o, (a, b), min(256, width(a) + width(b)))
    if o == 0x04:
        if isinstance(b, int):
            if b in (0, 1):
                return a if b else 0
            if b & (b - 1) == 0:
                return two(0x1C, b.bit_length() - 1, a)
        return 0 if isinstance(a, int) and a == 0 else make(o, (a, b), width(a))
    if o == 0x06:
        if isinstance(b, int) and b & (b - 1) == 0:
            return two(0x16, b - 1, a) if b else 0
        return make(o, (a, b), min(width(a), width(b)))
    if o == 0x0A:
        if isinstance(a, int) and a and a & (a - 1) == 0 and a > 1:
            by = two(0x02, a.bit_length() - 1, b)
            return ite(lt(b, 256), two(0x1B, by, 1), 0)
        if isinstance(b, int) and b <= 8:
            out = 1
            for _ in range(b):
                out = two(0x02, out, a)
            return out
        return make(o, (a, b), 256)
    if o == 0x0B:
        if isinstance(a, int):
            if a > 30 or width(b) <= 8 * a + 7:
                return b
        return make(o, (a, b), 256)
    if o in (0x10, 0x11):
        return bit(lt(a, b) if o == 0x10 else lt(b, a))
    if o in (0x12, 0x13):
        if o == 0x13:
            a, b = b, a
        if width(a) < 256 and width(b) < 256:
            return bit(lt(a, b))
        if isinstance(b, int) and b == 0:
            return bit(not_(lt(a, M // 2)))
        return 0 if a is b else bit(make("slt", (a, b), 0))
    if o == 0x14:
        return bit(eq(a, b))
    if o == 0x16:
        a, b = flat(o, a, b)
        if a is b:
            return a
        if isinstance(a, int):
            if a == 0:
                return 0
            if a & (a + 1) == 0 and b.width <= a.bit_length():
                return b
            if b.op == 0x16 and isinstance(b.args[0], int):
                return two(0x16, a & b.args[0], b.args[1])
            if b.op == 0x17:
                return two(0x17, two(0x16, a, b.args[0]), two(0x16, a, b.args[1]))
            if b.op == "ite" and (isinstance(b.args[1], int) or isinstance(b.args[2], int)):
                return ite(b.args[0], two(0x16, a, b.args[1]), two(0x16, a, b.args[2]))
            if b.op == 0x1B and isinstance(b.args[0], int) and a & ((1 << min(256, b.args[0] + width(b.args[1]))) - (1 << b.args[0])) == 0:
                return 0
        elif b.n < a.n:
            a, b = b, a
        return make(o, (a, b), min(width(a), width(b)))
    if o in (0x17, 0x18):
        a, b = flat(o, a, b)
        if a is b:
            return a if o == 0x17 else 0
        if isinstance(a, int):
            if a == 0:
                return b
            if b.op == o and isinstance(b.args[0], int):
                return two(o, reference.TWO[o](a, b.args[0]), b.args[1])
        elif b.n < a.n:
            a, b = b, a
        return make(o, (a, b), max(width(a), width(b)))
    if o == 0x1A:
        return two(0x16, 255, two(0x1C, 8 * (31 - a), b)) if isinstance(a, int) and a < 32 else 0 if isinstance(a, int) else make(o, (a, b), 8)
    if o == 0x1B:
        if isinstance(a, int):
            if a == 0:
                return b
            if a > 255:
                return 0
            if b is not None and isinstance(b, E) and b.op == 0x1B and isinstance(b.args[0], int):
                return two(0x1B, a + b.args[0], b.args[1]) if a + b.args[0] < 256 else 0
            if isinstance(b, E) and b.op == 0x17 and isinstance(b.args[0], int):
                return two(0x17, two(o, a, b.args[0]), two(o, a, b.args[1]))
            return make(o, (a, b), min(256, width(b) + a))
        return make(o, (a, b), 256)
    if o == 0x1C:
        if isinstance(a, int):
            if a == 0:
                return b
            if a >= width(b):
                return 0
            if b.op == 0x1C and isinstance(b.args[0], int):
                return two(0x1C, a + b.args[0], b.args[1])
            if b.op == 0x1B and isinstance(b.args[0], int) and b.args[0] + width(b.args[1]) <= 256:
                by = b.args[0]
                return two(0x1C, a - by, b.args[1]) if a >= by else two(0x1B, by - a, b.args[1])
            if b.op == 0x17:
                return two(0x17, two(o, a, b.args[0]), two(o, a, b.args[1]))
            return make(o, (a, b), width(b) - a)
        return make(o, (a, b), width(b))
    if o == 0x1D:
        if width(b) < 256:
            return two(0x1C, a, b)
        return make(o, (a, b), 256)
    return make(o, (a, b), 256)


def inverse(a):
    return MASK - a if isinstance(a, int) else a.args[0] if a.op == 0x19 else make(0x19, (a,), 256)


def three(o, a, b, m):
    if isinstance(m, int) and m == 0:
        return 0
    if isinstance(a, int) and isinstance(b, int) and isinstance(m, int):
        return (a + b if o == 0x08 else a * b) % m
    return make(o, (a, b, m), 256)


# Bytes: a known byte is an int, and the others are (word, which of its 32 bytes).


def bytes_in(x):
    return list(x.to_bytes(32, "big")) if isinstance(x, int) else [0 if 8 * (31 - i) >= x.width else (x, i) for i in range(32)]


def word_of(some):
    """These bytes, 32 at most, as one number."""
    n = len(some)
    some = [0] * (32 - n) + list(some)
    held = [(j, b) for j, b in enumerate(some) if not isinstance(b, int)]
    known = int.from_bytes(bytes(b if isinstance(b, int) else 0 for b in some), "big")
    if not held:
        return known
    e = held[0][1][0]
    if not known and all(b[0] is e and b[1] == j for j, b in held) and len(held) == (e.width + 7) // 8:
        return e
    out, at = known, 0
    while at < len(held):
        end = at
        while end + 1 < len(held) and held[end + 1][0] == held[end][0] + 1 and held[end + 1][1] == (held[end][1][0], held[end][1][1] + 1):
            end += 1
        (j, (e, i)), count = held[at], end - at + 1
        part = two(0x16, (1 << 8 * count) - 1, two(0x1C, 8 * (32 - i - count), e))
        out = two(0x17, out, two(0x1B, 8 * (32 - j - count), part))
        at = end + 1
    return out


# What was hashed, for each hash of known bytes.
HASHED = {}


def hashed(some):
    """The hash of these bytes."""
    if all(isinstance(b, int) for b in some):
        out = int.from_bytes(reference.keccak(bytes(some)), "big")
        HASHED[out] = len(some), *(word_of(some[i : i + 32]) for i in range(0, len(some), 32))
        return out
    return make("hash", (len(some), *(word_of(some[i : i + 32]) for i in range(0, len(some), 32))), 256)


def given(name, size, words, width_=256):
    """What a contract that is part of the EVM gives for these words: `recover` or `sha256`."""
    if all(isinstance(x, int) for x in words):
        return real(name, size, words)
    return make(name, (size, *words), width_)


def real(op, size, words):
    data = b"".join(x.to_bytes(min(32, size - 32 * i), "big") for i, x in enumerate(words))
    if op == "hash":
        return int.from_bytes(reference.keccak(data), "big")
    if op == "sha256":
        return int.from_bytes(hashlib.sha256(data).digest(), "big")
    return int.from_bytes(reference.recover(data), "big")


ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
OPAQUE = ("hash", "recover", "sha256")


# What terms are for given inputs.


class Model:
    """Values for inputs, and for the words of the starting state by their keys. All others are 0."""

    def __init__(self, inputs=None, state=None):
        self.inputs, self.state, self.seen = inputs or {}, state or {}, {}

    def __call__(self, e):
        if not isinstance(e, E):
            return e
        seen, todo = self.seen, [e]
        while todo:
            x = todo[-1]
            if x in seen:
                todo.pop()
                continue
            if missing := [a for a in x.args if isinstance(a, E) and a not in seen]:
                todo += missing
                continue
            seen[x] = self.one(x, [seen[a] if isinstance(a, E) else a for a in x.args])
            todo.pop()
        return seen[e]

    def one(self, e, a):
        op = e.op
        if op == "var":
            return self.inputs.get(e.args[0], 0)
        if op == "sel":
            return self.state.get((a[0], a[1]), 0)
        if op == "not":
            return not a[0]
        if op == "and":
            return all(a)
        if op == "eq":
            return a[0] == a[1]
        if op == "lt":
            return a[0] < a[1]
        if op == "slt":
            return reference.signed(a[0]) < reference.signed(a[1])
        if op == "ite":
            return a[1] if a[0] else a[2]
        if op == "bit":
            return int(a[0])
        if op in OPAQUE:
            return real(op, a[0], a[1:])
        if op == 0x19:
            return MASK - a[0]
        if op in (0x08, 0x09):
            return three(op, *a)
        return two(op, *a)


# How a solver is asked.

PLAIN = {0x01: "bvadd", 0x02: "bvmul", 0x03: "bvsub", 0x16: "bvand", 0x17: "bvor", 0x18: "bvxor"}
SHIFT = {0x1B: "bvshl", 0x1C: "bvlshr", 0x1D: "bvashr"}
DIVIDE = {0x04: "bvudiv", 0x05: "bvsdiv", 0x06: "bvurem", 0x07: "bvsrem"}


def num(x):
    return f"#x{x:064x}"


class Script:
    """Terms as text for a solver. Each gets a name, so that one that is used twice is written once."""

    def __init__(self):
        self.lines, self.names, self.arrays, self.opaque, self.inputs, self.selected = [], {}, set(), [], [], []

    @staticmethod
    def inside(some):
        """All terms in these."""
        seen, todo = {}, [x for x in some if isinstance(x, E)]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen[x] = None
                todo += [a for a in x.args if isinstance(a, E)]
        return seen

    def ref(self, e):
        if isinstance(e, bool):
            return str(e).lower()
        if isinstance(e, int):
            return num(e)
        todo = [e]
        while todo:
            x = todo[-1]
            if x in self.names:
                todo.pop()
                continue
            if missing := [a for a in x.args if isinstance(a, E) and a not in self.names]:
                todo += missing
                continue
            self.define(x)
            todo.pop()
        return self.names[e]

    def define(self, e):
        name, sort = f"t{e.n}", "(_ BitVec 256)" if e.width else "Bool"
        self.names[e] = name
        a = [self.names[x] if isinstance(x, E) else num(x) if isinstance(x, int) else x for x in e.args]
        if e.op == "var":
            self.lines.append(f"(declare-const {name} {sort})")
            if e.args[1] < 256:
                self.lines.append(f"(assert (bvult {name} {num(1 << e.args[1])}))")
            self.inputs.append(e)
            return
        if e.op in OPAQUE:
            self.lines.append(f"(declare-const {name} {sort})")
            if e.width < 256:
                self.lines.append(f"(assert (bvult {name} {num(1 << e.width)}))")
            if e.op == "hash":
                self.lines.append(f"(assert (bvult {num(1 << 200)} {name}))")
            if e.op == "recover":
                v, r, s = (self.ref(x) for x in e.args[2:])
                fine = " ".join(f"(bvult {num(0)} {x}) (bvult {x} {num(ORDER)})" for x in (r, s))
                self.lines.append(f"(assert (=> (not (and (or (= {v} {num(27)}) (= {v} {num(28)})) {fine})) (= {name} {num(0)})))")
            for x in self.opaque:
                if x.op != e.op:
                    continue
                if x.args[0] != e.args[0]:
                    if e.op == "hash":
                        self.lines.append(f"(assert (distinct {self.names[x]} {name}))")
                    continue
                same = " ".join(f"(= {self.ref(p)} {self.ref(q)})" for p, q in zip(x.args[1:], e.args[1:]))
                self.lines.append(f"(assert ({'=' if e.op == 'hash' else '=>'} (and true {same}) (= {self.names[x]} {name})))")
            self.opaque.append(e)
            return
        if e.op == "sel":
            if a[0] not in self.arrays:
                self.arrays.add(a[0])
                self.lines.append(f"(declare-const {a[0]} (Array (_ BitVec 256) (_ BitVec 256)))")
            self.selected.append(e)
        self.lines.append(f"(define-fun {name} () {sort} {self.body(e, a)})")

    def body(self, e, a):
        op = e.op
        if op == "sel":
            return f"(select {a[0]} {a[1]})"
        if op in ("not", "and"):
            return f"({op} {' '.join(a)})"
        if op in ("eq", "lt", "slt"):
            return f"({ {'eq': '=', 'lt': 'bvult', 'slt': 'bvslt'}[op]} {a[0]} {a[1]})"
        if op == "ite":
            return f"(ite {' '.join(a)})"
        if op == "bit":
            return f"(ite {a[0]} {num(1)} {num(0)})"
        if op in PLAIN:
            return f"({PLAIN[op]} {a[0]} {a[1]})"
        if op in SHIFT:
            return f"({SHIFT[op]} {a[1]} {a[0]})"
        if op in DIVIDE:
            return f"(ite (= {a[1]} {num(0)}) {num(0)} ({DIVIDE[op]} {a[0]} {a[1]}))"
        if op == 0x19:
            return f"(bvnot {a[0]})"
        if op == 0x1A:
            return f"(ite (bvult {a[0]} {num(32)}) (bvand {num(255)} (bvlshr {a[1]} (bvmul {num(8)} (bvsub {num(31)} {a[0]})))) {num(0)})"
        if op == 0x0B:
            by = f"(bvsub {num(248)} (bvmul {num(8)} {a[0]}))"
            return f"(ite (bvult {a[0]} {num(31)}) (bvashr (bvshl {a[1]} {by}) {by}) {a[1]})"
        if op in (0x08, 0x09):
            wide = [f"(concat {num(0)} {x})" for x in a]
            made = f"({'bvadd' if op == 0x08 else 'bvmul'} {wide[0]} {wide[1]})"
            return f"(ite (= {a[2]} {num(0)}) {num(0)} ((_ extract 255 0) (bvurem {made} {wide[2]})))"
        raise Unknown(f"no solver is told what {op:#x} of two unknown words is")


class Unknown(Exception):
    """This can't be asked."""


sys.setrecursionlimit(max(sys.getrecursionlimit(), 100_000))
