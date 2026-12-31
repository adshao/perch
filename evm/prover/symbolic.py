# SPDX-License-Identifier: Apache-2.0
"""Write an AnTT proof that a runtime meets its statement, by symbolic execution.

Nothing here is trusted. Each state on a path becomes the type of a proof step
and both kernels recompute it from the bytecode with Machine.antt.in.
"""

W = 2**256
FUEL = 800


def le(code):
    return int.from_bytes(code + b"\x01", "little")


def rank(x):
    if isinstance(x, int):
        return (3, "")
    return (2, x) if "/" in x else (1, x) if "+" in x else (0, x.replace("c.", "~"))


def text(x):
    return str(x)


class Prover:
    def __init__(self, code, image, goal, hints=None):
        self.code, self.goal = code, goal
        self.call = f"{image} c"
        self.hints = hints or {}
        self.count = 0
        self.leaves = []
        self.steps = 0
        self.path = {}
        self.differences = {}
        self.bounded = {}

    def tested(self, pc):
        """Whether the code from pc on only jumps if the top of the stack is not zero."""
        width = self.code[pc] - 0x5F
        return 1 <= width <= 2 and self.code[pc + 1 + width] == 0x57

    def fresh(self):
        self.count += 1
        return f"f{self.count}"

    def stack(self, st, top=None):
        out = "nil"
        for x in reversed(st):
            out = f"(push {text(x)} {out})"
        return out if top is None else f"(push {top} {out})"

    def phase(self, pc, st, mem, db, top=None):
        return f"(at {pc} {self.stack(st, top)} {mem[1]} {db[1]})"

    def motive(self, fuel, pc, st, mem, db):
        return f"(λ z. {self.goal} (run {fuel} {self.call} db {self.phase(pc, st, mem, db, 'z')}))"

    def prove(self, selectors):
        """A proof for every call, given the selectors in the order of the rules."""
        self.selectors = selectors
        return self.go(FUEL, 0, [], ((), "blank"), ({}, "db"))

    def leaf(self, kind, pc, db):
        self.leaves.append((kind, pc))
        clash = "(λ ok. absurd (omega ok))"
        if kind == "bad":
            return f"({clash}, {clash}, (λ d. λ r. refl))"
        # The selector on this path says which of the two calls was accepted.
        if self.path["method"] == 0:
            return f"((λ ok. refl), {clash}, (λ d. λ r. absurd (d omega)))"
        return f"({clash}, (λ ok. refl), (λ d. λ r. absurd (r omega)))"

    def learn(self, a, b, equal, fact):
        """Record a comparison on this path. Return further facts to state."""
        if equal and "c.sig" in (a, b):
            self.path["method"] = self.selectors.index(b if a == "c.sig" else a)
        return []

    def loaded(self, key, value):
        """Optionally give a loaded word another form, with the proof."""
        return None

    def lets(self, facts):
        return "".join(f"let {self.fresh()} : {ty} = {pf} in " for ty, pf in facts)

    def go(self, fuel, pc, st, mem, db):
        """Return a proof of goal (run fuel call db (at pc st mem db))."""
        code = self.code
        while True:
            if fuel < 2:
                raise ValueError("out of fuel")
            if pc >= len(code):
                raise ValueError(f"ran off the code at {pc}")
            op, at = code[pc], pc
            pc += 1
            fuel -= 1
            self.steps += 1
            if 0x5F <= op <= 0x7F:
                n = op - 0x5F
                st = [int.from_bytes(code[pc : pc + n], "big")] + st
                pc += n
            elif 0x80 <= op <= 0x8F:
                st = [st[op - 0x80]] + st
            elif 0x90 <= op <= 0x9F:
                k = op - 0x8F
                st = st[:]
                st[0], st[k] = st[k], st[0]
            elif op in (1, 2, 3, 4, 0x10, 0x11, 0x12, 0x14, 0x15, 0x16, 0x1B, 0x1C):
                if op == 0x15:
                    a, b, rest = st[0], 0, st[1:]
                else:
                    a, b, rest = st[0], st[1], st[2:]
                if isinstance(a, int) and isinstance(b, int):
                    st = [self.concrete(op, a, b)] + rest
                    continue
                m = self.motive(fuel, pc, rest, mem, db)
                f = self.fresh()
                if op in (0x10, 0x11, 0x12, 0x14, 0x15):
                    x, y = (b, a) if op == 0x11 else (a, b)
                    if op == 0x12:
                        x, y = f"(flip {text(a)})", f"(flip {text(b)})"
                    name = "splitEQ" if op in (0x14, 0x15) else "splitLT"
                    before = dict(self.path)
                    known = self.lets(self.learn(a, b, True, f)) if op == 0x14 else ""
                    hit = known + self.go(fuel, pc, [1] + rest, mem, db)
                    self.path = dict(before)
                    known = self.lets(self.learn(a, b, False, f)) if op == 0x14 else ""
                    miss = known + self.go(fuel, pc, [0] + rest, mem, db)
                    self.path = before
                    return f"{name} {m} {text(x)} {text(y)}\n (λ {f}. {hit})\n (λ {f}. {miss})"
                if op == 0x1C and isinstance(a, int):
                    st = [f"({text(b)} / 2 ^ {a})"] + rest
                    continue
                if op == 3 and (a == 0 or self.tested(pc)):
                    # A difference that is only compared with zero stays as it is.
                    v = f"(subW {text(a)} {text(b)})"
                    self.differences[v] = (a, b)
                    st = [v] + rest
                    continue
                value, why, extra = self.arithmetic(op, a, b)
                body = self.go(fuel, pc, [value] + rest, mem, db)
                return f"become {m} _ {value} ({why})\n ({self.lets(extra)}{body})"
            elif op == 0x34:
                st = ["c.payment"] + st
            elif op == 0x33:
                st = ["c.caller"] + st
            elif op == 0x36:
                st = ["c.size"] + st
            elif op == 0x35:
                if st[0] == 0 and code[pc : pc + 3] == b"\x60\xe0\x1c":
                    st = ["c.sig"] + st[1:]
                    pc += 3
                elif st[0] == 4:
                    st = ["c.arg"] + st[1:]
                elif st[0] == 36:
                    st = ["c.other"] + st[1:]
                else:
                    raise ValueError(f"calldata read at {at}")
            elif op == 0x50:
                st = st[1:]
            elif op == 0x51:
                value, steps = self.reading(mem, st[0], text(st[0]))
                body = self.go(fuel, pc, [value] + st[1:], mem, db)
                return self.follow(fuel, steps, body)
            elif op in (0x52, 0x55):
                key, value = text(st[0]), text(st[1])
                if op == 0x52:
                    mem = self.put(mem, st[0], st[1])
                else:
                    db = (db[0] | {st[0]: st[1]}, f"(set {db[1]} {key} {value})")
                st = st[2:]
            elif op == 0x20:
                if st[1] != 64 or self.load(mem, st[0] + 32) != 2:
                    raise ValueError(f"hash at {at}")
                st = [f"(slot c {text(self.load(mem, st[0]))})"] + st[2:]
            elif op == 0x19:
                st = [W - 1 - st[0]] + st[1:]
            elif op == 0x30:
                st = ["c.self"] + st
            elif op == 0x3D:
                st = [self.replied(mem)] + st
            elif op == 0x3E:
                a, b, n, *rest = st
                if b != 0 or n != self.replied(mem):
                    raise ValueError(f"copy of return data at {at}")
                here = f"(λ z. {self.goal} (run {fuel} {self.call} db z))"
                mem = ((("echo", a, n), *mem[0]), f"(echo {text(a)} {text(n)} {mem[1]})")
                return f"itself {here} {text(n)} _ _\n ({self.go(fuel, pc, rest, mem, db)})"
            elif op == 0x5A:
                if code[pc] != 0xF1:
                    raise ValueError(f"gas at {at}")
                steps = self.requested(st, mem)
                return self.follow(fuel, steps, self.ask(fuel, pc + 1, st, mem, db))
            elif op == 0x54:
                key, rest = st[0], st[1:]
                value = self.read(db, key)
                form = self.loaded(key, value)
                if form:
                    m = self.motive(fuel, pc, rest, mem, db)
                    body = self.go(fuel, pc, [form[0]] + rest, mem, db)
                    return f"become {m} _ {form[0]} ({form[1]})\n ({body})"
                st = [value] + rest
            elif op == 0x56:
                pc, st = self.target(st[0]), st[1:]
            elif op == 0x57:
                to, v, rest = self.target(st[0]), st[1], st[2:]
                if isinstance(v, int):
                    pc, st = (to if v else pc), rest
                    continue
                f = self.fresh()
                before, parts = dict(self.path), []
                for equal, next_ in ((True, pc), (False, to)):
                    self.path, known = dict(before), ""
                    if v in self.differences:
                        a, b = self.differences[v]
                        g = self.fresh()
                        fact = f"{text(a)} {'≡' if equal else '≢'} {text(b)}"
                        more = self.learn(a, b, equal, g)
                        if more:
                            known = f"let {g} : {fact} = omega in " + self.lets(more)
                    parts.append(known + self.go(fuel, next_, rest, mem, db))
                self.path = before
                hit, miss = parts
                m = f"(λ z. {self.goal} (run {fuel} {self.call} db z))"
                p, q = self.phase(pc, rest, mem, db), self.phase(to, rest, mem, db)
                return f"splitZero {m} {v}\n {p}\n {q}\n (λ {f}. {hit})\n (λ {f}. {miss})"
            elif op == 0x5B:
                pass
            elif op == 0xF3:
                value, steps = self.reading(mem, st[0], text(st[0]))
                if st[1] != 32 or value != 1:
                    raise ValueError(f"return at {at}")
                return self.follow(fuel, steps, self.leaf("ok", at, db))
            elif op == 0xFD:
                # A revert with data is reachable only if the facts clash.
                a, n = st[:2]
                if isinstance(n, int):
                    return self.leaf("bad", at, db) if n == 0 else self.clash(at)
                if mem[0][0] != ("echo", a, n):
                    raise ValueError(f"revert data at {at}")
                here = f"(λ z. {self.goal} (run {fuel} {self.call} db z))"
                f, g = self.fresh(), self.fresh()
                empty = f"(λ {f}. {self.leaf('bad', at, db)})"
                data = f"(λ {g}. itself {here} {n} _ _ {self.leaf('passed', at, db)})"
                p, q = "(ended (undone db))", f"(bounce {text(a)} {n} {mem[1]} db)"
                return f"splitZero {here} {n}\n {p}\n {q}\n {empty}\n {data}"
            else:
                raise ValueError(f"opcode {op:#x} at {at}")

    @staticmethod
    def put(mem, a, v):
        return ((("put", a, v), *mem[0]), f"(put {text(a)} {text(v)} {mem[1]})")

    @classmethod
    def place(cls, a):
        """An address as its unknown terms and the sum of its numbers."""
        a = text(a)
        if a.isdigit():
            return (), int(a)
        depth = 0
        for i, ch in enumerate(a):
            depth += (ch == "(") - (ch == ")")
            if depth == 1 and a.startswith(" + ", i):
                (x, m), (y, n) = cls.place(a[1:i]), cls.place(a[i + 3 : -1])
                return tuple(sorted(x + y)), m + n
        return (a,), 0

    def reading(self, mem, a, name, wide=32):
        """What the model reads at a, and the steps where an address is not known.

        `name` is how the model writes the address.
        """
        steps = []
        for kind, *entry in mem[0]:
            if kind == "gave":
                continue
            if kind == "echo":
                raise ValueError("read behind a copied reply")
            b, v = entry
            (x, i), (y, j) = self.place(a), self.place(b)
            literal = not x and not y
            if (x, i) == (y, j):
                if not literal:
                    steps.append(f"finds HERE {name} {text(b)} _ _ omega")
                return v, steps
            # An unknown address is at least the number in it.
            if (x == y or not x) and i + wide <= j:
                side = "inl"
            elif (x == y or not y) and j + 32 <= i:
                side = "inr"
            else:
                raise ValueError(f"overlapping read at {a}")
            if not literal:
                steps.append(f"skips HERE {wide} {name} {text(b)} _ _ omega ({side} omega)")
        return 0, steps

    def load(self, mem, a):
        value, steps = self.reading(mem, a, text(a))
        if steps:
            raise ValueError(f"read at an unknown address {a}")
        return value

    def follow(self, fuel, steps, proof):
        """Put the steps of a read before the proof of what comes after it."""
        here = f"(λ z. {self.goal} (run {fuel} {self.call} db z))"
        for s in reversed(steps):
            proof = f"{s.replace('HERE', here)}\n ({proof})"
        return proof

    def requested(self, st, mem):
        """The steps with which the model reads the input of an outgoing call."""
        a, n = st[2:4]
        if not isinstance(n, int) or n % 32 != 4 or st[5] != 32:
            raise ValueError("a call with other than whole words")
        name = text(a)
        steps = self.reading(mem, a, name, 4)[1]
        name = f"({name} + 4)"
        for i in range(n // 32):
            at = a + 4 + 32 * i if isinstance(a, int) else f"({a} + {4 + 32 * i})"
            steps += self.reading(mem, at, name)[1]
            name = f"({name} + 32)"
        return steps

    @staticmethod
    def replied(mem):
        return next((e[1] for e in mem[0] if e[0] == "gave"), 0)

    def ask(self, fuel, pc, st, mem, db):
        """The proof at an outgoing call. A statement that has calls defines it."""
        raise ValueError(f"call at {pc}")

    def resume(self, fuel, pc, st, mem, reply, new):
        """Go on after an outgoing call, with any reply and any storage."""
        out, rest = st[4], st[6:]
        size = f"(sized {reply})"
        mem = ((("gave", size), *mem[0]), f"(gave {size} {mem[1]})")
        mem, db = self.put(mem, out, f"{reply}.word"), ({}, new)
        m = self.motive(fuel - 1, pc, rest, mem, db)
        f = self.fresh()
        hit, miss = (self.go(fuel - 1, pc, [ok] + rest, mem, db) for ok in (1, 0))
        return f"splitLT {m} 0 {reply}.good\n (λ {f}. {hit})\n (λ {f}. {miss})"

    @staticmethod
    def read(db, key):
        if key in db[0]:
            return db[0][key]
        if not db[0]:
            return f"({db[1]} {key})"
        if all(isinstance(k, int) for k in [key, *db[0]]):
            return f"(db {key})"
        return f"({db[1]} {key})"

    def clash(self, at):
        self.leaves.append(("unreachable", at))
        return "absurd omega"

    def target(self, to):
        pc = 0
        while pc < to:
            pc += 1 + max(0, self.code[pc] - 0x5F if self.code[pc] <= 0x7F else 0)
        if pc != to or self.code[to] != 0x5B:
            raise ValueError(f"bad jump target {to}")
        return to

    @staticmethod
    def concrete(op, a, b):
        sign = lambda x: (x + W // 2) % W  # noqa: E731
        return {
            1: lambda: (a + b) % W,
            2: lambda: a * b % W,
            3: lambda: (a - b) % W,
            4: lambda: a // b if b else 0,
            0x10: lambda: int(a < b),
            0x11: lambda: int(a > b),
            0x12: lambda: int(sign(a) < sign(b)),
            0x14: lambda: int(a == b),
            0x15: lambda: int(a == 0),
            0x16: lambda: a & b,
            0x1B: lambda: (b << a) % W,
            0x1C: lambda: b >> a,
        }[op]()

    def arithmetic(self, op, a, b):
        x, y = text(a), text(b)
        if op in (1, 2):
            p, q = sorted((a, b), key=rank)
            v = f"({text(p)} {'+' if op == 1 else '*'} {text(q)})"
            if op == 1:
                return v, f"addIs {x} {y} {v} omega omega", []
            return v, f"mulIs {x} {y} {v} omega omega omega", []
        if op == 3:
            # The distance from an unknown address to one a fixed way behind it.
            step = x[len(y) + 4 : -1] if x.startswith(f"({y} + ") else ""
            if step.isdigit():
                return int(step), f"subIs {x} {y} {step} omega omega omega", []
            v = f"({x} - {y})"
            return v, f"subIs {x} {y} {v} omega omega refl", []
        if op == 4:
            v = f"({x} / {y})"
            return v, f"divIs {x} {y} omega", self.hints.get(v, [])
        if op == 0x16 and 2**160 - 1 in (a, b):
            flip = ""
            if a == 2**160 - 1:
                a, x, flip = b, y, f"bit_and_comm {x} {y} ∙ "
            if a in self.path.get("addresses", ()):
                return a, f"{flip}bit_and-two-pow-sub-one 160 {x} ∙ mod-eq_of_lt omega", []
            return f"({x} % 2 ^ 160)", f"{flip}bit_and-two-pow-sub-one 160 {x}", []
        if op == 0x16 and b == W - 32:
            v = f"(bit_and {x} {y})"
            return v, "refl", [(f"{v} ≤ {x}", f"bit_and-le_left {x} {y}")]
        raise ValueError(f"symbolic opcode {op:#x}")


class FlowProver:
    """The same for the source semantics in Flow.antt.in."""

    # Steps that a contract's Flow lets nothing follow.
    last = ()

    def __init__(self, label, goal, ops, hints=None):
        self.label, self.goal, self.ops = label, goal, ops
        self.eval = "eval db"
        self.hints = hints or {}
        self.count = 0

    def definitions(self):
        """One name for each suffix, so that proof steps stay short."""

        def arg(a):
            return f"({a[0]} {a[1]})"

        n = len(self.ops)
        lines = [f"abbrev {self.label}{n} : Flow\n{self.label}{n} = accept\n"]
        for i in reversed(range(n)):
            name, *rest = self.ops[i]
            words = " ".join(arg(x) if isinstance(x, tuple) else str(x) for x in rest)
            then = "" if name in self.last else f" {self.label}{i + 1}"
            lines.append(f"abbrev {self.label}{i} : Flow\n{self.label}{i} = {name} {words}{then}\n")
        return "".join(lines)

    def fresh(self):
        self.count += 1
        return f"f{self.count}"

    def prove(self):
        return self.go(0, ({}, "db"), ({3: "n"}, "(set (λ k. 0) 3 n)"))

    def go(self, i, db, regs):
        while i < len(self.ops):
            op, *a = self.ops[i]
            i += 1
            value = lambda x: x[1] if x[0] == "num" else regs[0][x[1]]  # noqa: E731, B023

            if op == "move":
                regs = self.bind(regs, a[0], value(a[1]))
            elif op == "fetch":
                regs = self.bind(regs, a[0], db[0].get(a[1], f"(db {a[1]})"))
            elif op == "write":
                v = value(a[1])
                db = (db[0] | {a[0]: v}, f"(set {db[1]} {a[0]} {v})")
            elif op == "deny":
                if regs[0][a[0]]:
                    return "((λ ok. absurd (omega ok)), (λ bad. refl))"
            else:
                return self.calc(i, a[0], a[1], value(a[2]), value(a[3]), db, regs)
        return "((λ ok. refl), (λ bad. absurd (bad omega)))"

    @staticmethod
    def bind(regs, d, v):
        return (regs[0] | {d: v}, f"(set {regs[1]} {d} {v})")

    def calc(self, i, kind, d, x, y, db, regs):
        """The steps for one operator, whose result goes to register d."""
        f, g = self.fresh(), self.fresh()
        rest = f"{self.label}{i}"
        if kind == 23:
            motive = f"(λ z. {self.goal} ({self.eval} {rest} {db[1]} (set {regs[1]} {d} z)))"
            hit = self.go(i, db, self.bind(regs, d, 1))
            miss = self.go(i, db, self.bind(regs, d, 0))
            return f"splitLT {motive} {x} {y}\n (λ {f}. {hit})\n (λ {g}. {miss})"
        v = f"({x} {'+-*/'[kind]} {y})"
        next_ = self.bind(regs, d, v)
        then = f"({self.eval} {rest} {db[1]} {next_[1]})"
        goal = f"(λ z. {self.goal} z)"
        lets = "".join(f"let {self.fresh()} : {ty} = {pf} in " for ty, pf in self.hints.get(v, []))
        inner = f"({lets}{self.go(i, db, next_)})"
        if kind == 0:
            return f"fits {goal} (2 ^ 128) {v} {then} invalid omega\n {inner}"
        if kind == 2:
            small = f"(smallProduct {x} {y} omega omega)"
            return f"fits {goal} (2 ^ 128) {v} {then} invalid {small}\n {inner}"
        if kind == 1:
            return f"covers {goal} {y} {x} invalid {then} omega\n {inner}"
        return f"positive {goal} {y} invalid {then} omega\n {inner}"
