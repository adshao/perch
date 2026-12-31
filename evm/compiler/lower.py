# SPDX-License-Identifier: Apache-2.0
"""Turn MIR into a small language whose only values are the EVM's words.

An expression is a number, ("r", i) for a register, ("frame", n) for the address
of the function's own memory, ("data", i) for the address of a constant, or
an instruction's name with its operands, the top of the stack first. Besides the
EVM's, there are CMP and SCMP, which give 0 for less, 1 for equal and 2 for greater.

A statement is one of
  ("set", i, e)               ("do", NAME, e..)      an instruction with no result
  ("call", f, [e], [i])       ("stop", NAME, e..)    an instruction that ends the run
  ("if", e, [s], [s])         ("return", [e])
  ("panic", e)               ends the run as Solidity's Panic(uint256) does
  ("block", [s]) ("loop", [s]) ("exit", n)           as in MIR

Rattle has no checks at run time that numbers fit and that indices are inside, since
a proof covers them. A contract may have no proof, so there are checks here instead,
with the same panics as in Solidity.

A generic function becomes one function for each list of arguments.
"""

from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property

import primitives
from mir import require

WIDTHS = {"U8": 8, "U16": 16, "U32": 32, "U64": 64, "U128": 128, "U256": 256}
WORDY = {"Bool", "Usize", "Isize", "RawPointer", "NonNull", "Int"}
NUMBERS = {"Usize", "Isize", "Int"}
# The numbers of Solidity's panics.
OVERFLOW, NO_DIVISOR, OUTSIDE = 0x11, 0x12, 0x32


@dataclass
class Function:
    name: str
    params: list
    results: int
    registers: int = 0
    words: int = 0
    body: list = field(default_factory=list)
    rooms: list = field(default_factory=list)

    def fresh(self, count=1):
        first = self.registers
        self.registers += count
        return list(range(first, first + count))

    def room(self, count):
        """The address of new words in the function's own memory."""
        first = self.words
        self.words += count
        self.rooms.append((32 * first, 32 * count))
        return ("frame", 32 * first)


def bits(ty):
    """An integer type's width, and whether it has a sign."""
    if ty[0] in ("Usize", "RawPointer", "NonNull"):
        return 256 if ty[0] != "Usize" else 64, False
    if ty[0] == "Isize":
        return 64, True
    require(ty[0] == "Int", f"{ty} isn't an integer")
    name = ty[1][0]
    return WIDTHS["U" + name[1:]], name[0] == "I"


def fit(ty, e):
    """The number of this type with the same low bits. A signed one is sign-extended."""
    if ty[0] == "Bool":
        return ("AND", 1, e)
    width, sign = bits(ty)
    if width == 256:
        return e
    if isinstance(e, int):
        e &= (1 << width) - 1
        return e | ((1 << 256) - (1 << width)) if sign and e >> (width - 1) else e
    return ("SIGNEXTEND", width // 8 - 1, e) if sign else ("AND", (1 << width) - 1, e)


class Program:
    def __init__(self, *crates, checked=True, kept=None):
        # Whether to check what Rattle leaves to a proof: that numbers fit and that indices are inside.
        self.checked = checked
        # For a part of a contract: how many kept words it finds before the input.
        self.special = {} if kept is None else primitives.in_part(kept)
        self.items = {k: v for crate in crates for k, v in crate.items()}
        self.names = {}
        for ident, (name, _) in self.items.items():
            self.names.setdefault(name, ident)
        self.functions = {}
        self.shapes = {}
        # The types whose packed numbers were checked.
        self.sound = set()
        self.active = []
        self.count = 0

    def name(self, ident):
        require(ident in self.items, f"no item {ident:#x}: give the crate that has it")
        return self.items[ident][0]

    # Types.

    def fields(self, ty):
        """The types of the fields of each variant."""
        require(ty[0] == "Named", f"{ty} has no fields")
        _, (_, (_, generics, variants, _, _)) = self.items[ty[1]]
        env = Env(self, ty[2], generics)
        return [[env.type(t) for t in v] for v in variants]

    def words(self, ty):
        """How many registers, words of memory or slots of storage a value takes."""
        if ty not in self.shapes:
            self.shapes[ty] = None
            self.shapes[ty] = self.measure(ty)
        require(self.shapes[ty] is not None, f"{ty} contains itself")
        return self.shapes[ty]

    def measure(self, ty):
        if ty[0] == "Unit":
            return 0
        if ty[0] in WORDY:
            return 1
        if ty[0] == "Array":
            return ty[2] * self.words(ty[1])
        if ty[0] == "MaybeUninit":
            return self.words(ty[1])
        require(ty[0] == "Named", f"no words for {ty}")
        opaque = primitives.TYPES.get(self.name(ty[1]))
        if opaque is not None:
            return opaque(self, ty[2]) if callable(opaque) else opaque
        sizes = [sum(map(self.words, v)) for v in self.fields(ty)]
        return sizes[0] if len(sizes) == 1 else 1 + max(sizes, default=0)

    def stored(self, ty):
        """Whether a reference to this type is a slot of storage instead of an address."""
        if ty[0] != "Named":
            return False
        name = self.name(ty[1])
        if name in primitives.STORED:
            return True
        if name in primitives.TYPES:
            return False
        parts = [t for v in self.fields(ty) for t in v]
        kinds = {self.stored(t) for t in parts if self.words(t)}
        require(True not in kinds or kinds == {True}, f"{name} mixes storage with plain values")
        return kinds == {True}

    def part(self, ty, variant, index):
        """A field's type, and how many words come before it."""
        variants = self.fields(ty)
        if ty not in self.sound:
            self.check_packed(self.name(ty[1]), variants[variant])
            self.sound.add(ty)
        before = sum(self.words(t) for t in variants[variant][:index])
        packed = self.packed(variants[variant][index])
        # It is in the slot of the one before it.
        return variants[variant][index], before + (len(variants) != 1) - bool(packed and packed[0])

    def packed(self, ty):
        """Which bits of its slot a packed number has: the first and the one after the last."""
        if ty[0] != "Named" or self.name(ty[1]) != "evm::store::Packed":
            return None
        start, bits = (g[1] for g in ty[2])
        require(0 < bits <= 256 - start, f"no {bits} bits after {start} in a slot")
        return start, start + bits

    def first_in_slot(self, ty):
        packed = self.packed(ty)
        require(not packed or packed[0] == 0, "a packed number that isn't the first in its slot stands alone")

    def check_packed(self, name, fields):
        """See that each packed number is after the one before it, in the same slot."""
        end = 0
        for ty in fields:
            packed = self.packed(ty)
            fits = not packed or packed[0] == 0 or 0 < end <= packed[0]
            require(fits, f"{name}: packed numbers overlap, or the first isn't at 0")
            end = packed[1] if packed else 0

    # Items.

    def witness(self, w):
        require(w[0] == "Impl", f"unknown witness {w}")
        _, (_, impl) = self.items[w[1]]
        return impl, Env(self, w[2], impl[2])

    def method(self, w, index, more):
        impl, env = self.witness(w)
        _, function, arguments = impl[5][index]
        return function, (*(env[i] for i in arguments), *more)

    def instance(self, ident, arguments):
        """The name of the function for these arguments. It is lowered when first asked for."""
        key = (ident, arguments)
        if key not in self.functions:
            require(key not in self.active, f"{self.name(ident)} calls itself")
            self.active.append(key)
            self.count += 1
            made = Lowering(self, ident, arguments).run(f"{self.name(ident)}#{self.count}")
            self.active.pop()
            self.functions[key] = made
        return self.functions[key].name

    def harmless(self, ident, arguments):
        """Whether a function that gives nothing also does nothing."""
        make = primitives.find(self.name(ident))
        if make is primitives.drop_items:
            return self.harmless(*self.method(arguments[-1], 0, ()))
        if make:
            return make is primitives.nothing
        name = self.instance(ident, arguments)
        return self.idle(next(f for f in self.functions.values() if f.name == name).body)

    def idle(self, body):
        """Whether these statements only set registers."""
        named = {f.name: f for f in self.functions.values()}
        for s in body:
            if s[0] == "if" and self.idle(s[2]) and self.idle(s[3]) or s[0] == "block" and self.idle(s[1]):
                continue
            if s[0] not in ("set", "return", "exit") and not (s[0] == "call" and self.idle(named[s[1]].body)):
                return False
        return True

    def constant(self, value, env):
        """The words of a constant."""
        kind = value[0]
        if kind == "Scalar":
            ty = env.type(value[1])
            return [fit(ty, value[2])] if self.words(ty) else []
        if kind == "Aggregate":
            ty = env.type(value[1])
            parts = value[3]
            if isinstance(parts, bytes):
                parts = [("Scalar", ("Int", ("U8",)), x) for x in parts]
            words = [w for p in parts for w in self.constant(p, env)]
            if ty[0] == "Named" and self.name(ty[1]) == "evm::word::U256":
                # The library has it in two halves.
                return [primitives.join(*words)]
            return self.build(ty, value[2], words)
        if kind == "Repeat":
            return self.constant(value[3][0], env) * value[2]
        if kind == "Static" and value[2] == 0:
            return [("data", value[1])]
        raise ValueError(f"no constant like {kind}")

    def static(self, ident):
        _, (_, (_, _, terms, _, value, _)) = self.items[ident]
        return self.constant(value, Env(self, (), (0, 0, terms)))

    def build(self, ty, variant, words):
        """A variant's words, from those of its fields."""
        if ty[0] == "Named" and len(self.fields(ty)) != 1:
            words = [variant, *words]
        return words + [0] * (self.words(ty) - len(words))


class Env:
    """An item's generic arguments and terms."""

    def __init__(self, program, arguments, generics):
        self.program, self.known = program, list(arguments)
        _, count, self.terms = generics
        require(len(arguments) == count, "generic arguments")
        self.known += [None] * len(self.terms)
        self.count = count

    def __getitem__(self, i):
        if self.known[i] is None:
            self.known[i] = self.term(self.terms[i - self.count])
        return self.known[i]

    def type(self, ty):
        return self[ty[1]] if ty[0] == "Term" else ty

    def term(self, t):
        kind = t[0]
        if kind == "Type":
            return self.type(t[1])
        if kind in ("Named", "Impl"):
            return (kind, t[1], tuple(self[i] for i in t[2]))
        if kind == "Const":
            return t
        if kind == "MaybeUninit":
            return (kind, self.type(t[1]))
        if kind == "FixedArray":
            return ("Array", self.type(t[1]), t[2])
        if kind == "Array":
            return ("Array", self[t[1]], self[t[2]][1])
        if kind == "Apply":
            w = self[t[1]]
            return (w[0], w[1], (*w[2], *(self[i] for i in t[2])))
        if kind == "Part":
            impl, env = self.program.witness(self[t[1]])
            return env[impl[3][t[2]]]
        raise ValueError(f"no term like {kind}")


class Lowering:
    def __init__(self, program, ident, arguments):
        self.p = program
        self.name, record = program.items[ident]
        require(record[0] == "Function", f"{self.name} isn't a function")
        _, generics, params, result, variables, entry, self.source = record
        require(entry == ("Start",), f"{self.name} is a coroutine")
        self.env = Env(program, arguments, generics)
        self.types = [self.env.type(t) for t in (*params, *variables)]
        self.arity, self.result = len(params), self.env.type(result)

    @cached_property
    def locals(self):
        return [self.f.fresh(self.p.words(t)) for t in self.types]

    def run(self, name):
        self.f = Function(name, [], self.p.words(self.result))
        self.before = []
        # The variables that say where a constant is and nothing else, each with its item.
        self.statics, self.written = {}, Counter(range(self.arity))
        self.count(self.source)
        self.f.params = [r for regs in self.locals[: self.arity] for r in regs]
        self.f.body = self.block(self.source)
        return self.f

    def count(self, body):
        """How often each variable gets a value."""
        for s in body if isinstance(body, (tuple, list)) else ():
            if isinstance(s, tuple) and s and s[0] in ("Assign", "Call", "ReadConstant", "WithStorage"):
                self.written[s[1]] += 1
            self.count(s)

    def fail(self, reason):
        raise ValueError(f"{self.name}: {reason}")

    # Checks.

    def guard(self, bad, code):
        """Statements that end with a panic if this is so."""
        if not self.p.checked or bad == 0:
            return []
        return [("if", bad, [("panic", code)], [])]

    def expect(self, bad, code):
        """Check this before the statement that is being lowered."""
        self.before += self.guard(bad, code)

    def exact(self, ty, e):
        """A result that has to fit its type."""
        width, sign = bits(ty)
        if width == 256 or not self.p.checked:
            return e
        if isinstance(e, int):
            self.expect(int(fit(ty, e) != e), OVERFLOW)
            return e
        (r,) = self.f.fresh()
        self.before.append(("set", r, e))
        e = ("r", r)
        self.expect(("ISZERO", ("EQ", e, fit(ty, e))) if sign else ("GT", e, (1 << width) - 1), OVERFLOW)
        return e

    # Values.

    def operand(self, o):
        if o[0] == "Copy":
            if o[1] in self.statics:
                return [self.copied(self.statics[o[1]])]
            return [("r", r) for r in self.locals[o[1]]]
        ty = self.env.type(o[1])
        return [fit(ty, o[2])] if self.p.words(ty) else []

    def copied(self, ident):
        """The address of a constant's copy in new memory, since a function may give it to its caller."""
        words = self.p.static(ident)
        (here,) = self.f.fresh()
        self.before.append(("set", here, ("FREE",)))
        self.before.append(("do", "FREE", ("ADD", 32 * len(words), ("r", here))))
        self.before += [("do", "MSTORE", add(("r", here), 32 * i), w) for i, w in enumerate(words)]
        return ("r", here)

    def one(self, o):
        words = self.operand(o)
        require(len(words) == 1, f"{self.name}: {o} isn't one word")
        return words[0]

    def type_of(self, o):
        return self.types[o[1]] if o[0] == "Copy" else self.env.type(o[1])

    def place(self, place):
        """The address of a place, its type, and whether it is in storage."""
        _, pointer, ty, projections = place
        ty, at = self.env.type(ty), self.one(pointer)
        stored = self.p.stored(ty)
        unit = 1 if stored else 32
        offset = 0
        for p in projections:
            if p[0] == "Field":
                ty, before = self.p.part(ty, p[1], p[2])
                offset += before * unit
            elif p[0] in ("Element", "Further"):
                if p[0] == "Element":
                    require(ty[0] == "Array", f"{self.name}: an element of {ty}")
                    self.expect(("ISZERO", ("LT", self.one(p[1]), ty[2])), OUTSIDE)
                    ty = ty[1]
                at = add(at, mul(self.one(p[1]), unit * self.p.words(ty)))
            else:
                self.fail("an unaligned place")
        return add(at, offset), ty, stored

    def load(self, place):
        if place[1][0] == "Copy" and place[1][1] in self.statics and not place[3]:
            return self.p.static(self.statics[place[1][1]])
        at, ty, stored = self.place(place)
        require(not stored, f"{self.name} copies storage")
        return [("MLOAD", add(at, 32 * i)) for i in range(self.p.words(ty))]

    def rvalue(self, v, ty):
        kind = v[0]
        if kind == "Operand":
            return self.operand(v[1])
        if kind == "Unary":
            return [self.unary(v[1], self.env.type(v[2]), self.one(v[3]))]
        if kind == "Binary":
            return [self.binary(v[1], self.env.type(v[2]), self.one(v[3]), self.one(v[4]))]
        if kind == "Cast":
            return self.cast(self.env.type(v[1]), self.env.type(v[2]), v[3])
        if kind in ("TruncatingCast", "BitCast"):
            return [fit(self.env.type(v[2]), self.one(v[3]))]
        if kind == "Construct":
            words = [w for o in v[3] for w in self.operand(o)]
            return self.p.build(self.env.type(v[1]), v[2], words)
        if kind == "Extract":
            part, before = self.p.part(self.type_of(v[1]), v[2], v[3])
            return self.operand(v[1])[before : before + self.p.words(part)]
        if kind == "VariantOf":
            return [self.operand(v[1])[0] if len(self.p.fields(self.type_of(v[1]))) != 1 else 0]
        if kind == "Load":
            return self.load(v[1])
        if kind == "AddressOf":
            return [self.place(v[1])[0]]
        if kind == "VariantAt":
            at, inner, _ = self.place(v[1])
            return [("MLOAD", at) if len(self.p.fields(inner)) != 1 else 0]
        if kind == "SizeOf":
            return [32 * self.p.words(self.env.type(v[1]))]
        if kind == "AlignOf":
            return [32]
        if kind == "ConstValue":
            return [self.env[v[1]][1]]
        if kind == "StaticPointer":
            return [self.copied(v[1])]
        if kind == "Intrinsic":
            return self.intrinsic(v[1], v[2], ty)
        self.fail(f"no value like {kind}")

    def cast(self, old, new, o):
        """The same number as another type, which has to have it."""
        words = self.operand(o)
        if not {old[0], new[0]} <= NUMBERS:
            return words
        (width, sign), (room, signed) = bits(old), bits(new)
        fits = room >= width if sign == signed else signed and room > width
        return words if fits else [self.exact(new, words[0])]

    def unary(self, op, ty, x):
        if op[0] == "Not":
            if ty == ("Bool",):
                return ("ISZERO", x)
            width, sign = bits(ty)
            return ("NOT", x) if sign else ("XOR", (1 << width) - 1, x)
        if op[0] == "Neg":
            return self.exact(ty, ("SUB", 0, x))
        self.fail(f"no operator {op}")

    def binary(self, op, ty, a, b):
        name = op[0]
        width, sign = (1, False) if ty == ("Bool",) else bits(ty)
        less, more = ("SLT", "SGT") if sign else ("LT", "GT")
        if name in ("Add", "Sub", "Mul", "Div", "Rem"):
            code = {"Div": "SDIV" if sign else "DIV", "Rem": "SMOD" if sign else "MOD"}
            e = (code.get(name, name.upper()), a, b)
            require(op[1][0] in ("Strict", "Wrapping"), f"{self.name}: {op}")
            if name in ("Div", "Rem"):
                self.expect(("ISZERO", b) if not isinstance(b, int) else int(b == 0), NO_DIVISOR)
            return self.exact(ty, e) if op[1][0] == "Strict" and name != "Rem" else fit(ty, e)
        simple = {"BitAnd": "AND", "BitOr": "OR", "BitXor": "XOR", "Eq": "EQ", "Lt": less, "Gt": more}
        if name in simple:
            return (simple[name], a, b)
        if name in ("Ne", "Le", "Ge"):
            return ("ISZERO", ({"Ne": "EQ", "Le": more, "Ge": less}[name], a, b))
        if name in ("Shl", "Shr"):
            if op[1][0] == "Wrapping":
                b = ("AND", width - 1, b)
            else:
                self.expect(("GT", b, width - 1) if not isinstance(b, int) else int(b >= width), OVERFLOW)
            return fit(ty, ("SHL", b, a)) if name == "Shl" else ("SAR" if sign else "SHR", b, a)
        if name in ("Min", "Max"):
            swap = (more if name == "Min" else less, a, b)
            return ("XOR", a, ("MUL", swap, ("XOR", a, b)))
        if name == "ThreeWay":
            # An `Ordering`, whose variants are 0, 1 and 2.
            return ("SCMP" if sign else "CMP", a, b)
        self.fail(f"no operator {op}")

    def intrinsic(self, i, operands, ty):
        kind = i[0]
        if kind == "Wide":
            op, over = i[1][0], self.env.type(i[2])
            a, b = map(self.one, operands[:2])
            width, sign = bits(over)
            require(not sign and width < 256, f"{self.name}: {i}")
            full = ({"OverflowingAdd": "ADD", "OverflowingSub": "SUB"}.get(op, "MUL"), a, b)
            low = fit(over, full)
            if op == "WideningMul":
                return [low, ("SHR", width, full)]
            if op == "OverflowingSub":
                return [low, ("LT", a, b)]
            require(op != "WideningCarrylessMul", op)
            return [low, ("ISZERO", ("ISZERO", ("SHR", width, full)))]
        if kind == "Select":
            c = self.one(operands[0])
            pairs = zip(self.operand(operands[1]), self.operand(operands[2]))
            return [("XOR", y, ("MUL", c, ("XOR", x, y))) for x, y in pairs]
        if kind in ("BlackBox", "Transmute"):
            words = self.operand(operands[0])
            require(len(words) == self.p.words(ty), f"{self.name}: a transmute changes the size")
            return words
        self.fail(f"no intrinsic {kind}")

    # Statements.

    def assign(self, local, words):
        return self.put(self.locals[local], words)

    def put(self, targets, words):
        """Assign several registers at once."""
        require(len(targets) == len(words), f"{self.name}: {len(targets)} registers for {len(words)} words")
        out, late = [], []
        for i, (r, w) in enumerate(zip(targets, words)):
            if any(mentions(later, r) for later in words[i + 1 :]):
                (spare,) = self.f.fresh()
                out.append(("set", spare, w))
                late.append(("set", r, ("r", spare)))
            else:
                late.append(("set", r, w))
        return out + late

    def block(self, body):
        out = []
        for s in body:
            outer, self.before = self.before, []
            made = self.statement(s)
            out += self.before + made
            self.before = outer
            if out and out[-1][0] in ("stop", "panic", "return", "exit"):
                break
        return out

    def statement(self, s):
        kind = s[0]
        if kind == "Assign" and s[2][0] == "StaticPointer" and self.written[s[1]] == 1:
            self.statics[s[1]] = s[2][1]
            return []
        if kind == "Assign":
            return self.assign(s[1], self.rvalue(s[2], self.types[s[1]]))
        if kind == "Store":
            at, ty, stored = self.place(s[1])
            require(not stored, f"{self.name} overwrites storage")
            words = self.operand(s[2])
            require(len(words) == self.p.words(ty), f"{self.name}: a store of another size")
            return [("do", "MSTORE", add(at, 32 * i), w) for i, w in enumerate(words)]
        if kind == "Call":
            return self.call(s)
        if kind == "ReadConstant":
            w = self.generic(s[2])
            impl, env = self.p.witness(w)
            constant = impl[4][s[4]]
            require(constant[0] == "InStatic", f"{self.name}: {constant}")
            return self.assign(s[1], self.p.static(constant[1]))
        if kind == "WithStorage":
            ty = self.env.type(s[2])
            require(not self.p.stored(ty), f"{self.name} makes storage at run time")
            return self.assign(s[1], [self.f.room(self.p.words(ty))]) + self.block(s[3])
        if kind == "Cond":
            return [("if", self.one(s[1]), self.block(s[2]), self.block(s[3]))]
        if kind == "Switch":
            return self.switch(self.one(s[1]), self.type_of(s[1]), s[2], s[3])
        if kind in ("Block", "Loop"):
            return [(kind.lower(), self.block(s[1]))]
        if kind == "Exit":
            return [("exit", s[1])]
        if kind == "Return":
            return [("return", self.operand(s[1]))]
        if kind == "Abort":
            return [("stop", "REVERT", 0, 0)]
        if kind == "Unreachable":
            return [("stop", "INVALID")]
        self.fail(f"no statement like {kind}")

    def switch(self, x, ty, arms, last):
        if not arms:
            return self.block(last)
        # The proof excludes the last body, so the last arm needs no test.
        if last and last[0] == ("Unreachable",) and len(arms) == 1:
            return self.block(arms[0][2])
        test = 0
        for key in arms[0][1]:
            same = ("EQ", x, fit(ty, key)) if key else ("ISZERO", x)
            test = ("OR", test, same) if test else same
        return [("if", test, self.block(arms[0][2]), self.switch(x, ty, arms[1:], last))]

    def generic(self, g):
        require(g[0] == "Known", f"{self.name} uses a type that is only known at run time")
        return self.env[g[1]]

    def call(self, s):
        _, local, f, operands = s
        if f[0] == "Function":
            ident, arguments = f[1], tuple(map(self.generic, f[2]))
        elif f[0] == "Method":
            ident, arguments = self.p.method(self.generic(f[1]), f[3], tuple(map(self.generic, f[4])))
        else:
            self.fail("a call through a pointer")
        words = [w for o in operands for w in self.operand(o)]
        name = self.p.name(ident)
        make = self.p.special.get(name) or primitives.find(name)
        if make:
            return make(self, self.locals[local], words, arguments)
        return [("call", self.p.instance(ident, arguments), words, self.locals[local])]


def mentions(e, r):
    if isinstance(e, tuple):
        return e == ("r", r) or any(mentions(x, r) for x in e[1:])
    return False


def add(a, b):
    if isinstance(a, int) and isinstance(b, int):
        return (a + b) % (1 << 256)
    if b == 0:
        return a
    if isinstance(b, int) and a[0] == "frame":
        return ("frame", a[1] + b)
    return ("ADD", b, a) if isinstance(b, int) else ("ADD", a, b)


def mul(a, b):
    return a * b if isinstance(a, int) and isinstance(b, int) else ("MUL", a, b)
