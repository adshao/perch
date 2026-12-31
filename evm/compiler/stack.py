# SPDX-License-Identifier: Apache-2.0
"""Turn lowered code into smaller and faster bytecode than `emit.py` does, with registers on the stack.

At each point of a function, the position of every register on the stack is known.
Where two ways through the code meet, both leave the registers at the same
positions. A register that would be out of the reach of DUP and SWAP is kept in
memory instead, as `emit.py` does with all of them.

A function finds the address to return to, and above it its arguments, the first
on top. It leaves its results, the first on top.
"""

from emit import CODES, Emitter, push
from improve import SWAPS, bodies, calls, ends, parts, simplify, uses, writes
from mir import require

REACH = 16
# Above this many words, a new value takes the place of an unused one.
HIGH = 9


def refusal(s):
    """The register with the string that this statement reverts with, if it is of that kind."""
    if s[:2] == ("stop", "REVERT") and isinstance(s[3], tuple) and s[3][0] == "MLOAD":
        string = s[3][1]
        if s[2] == ("ADD", 32, string) and isinstance(string, tuple) and string[0] == "r":
            return string[1]
    return None


class Deep(Exception):
    pass


def annotate(body, live, targets):
    """Pair each statement with the registers that are read after it, and its inner bodies treated alike."""
    out = []
    for s in reversed(body):
        kind = s[0]
        if kind == "exit":
            live = targets[-1 - s[1]]
        elif kind in ("stop", "panic", "return"):
            live = frozenset()
        after, inner = live, []
        if kind == "if":
            then, a = annotate(s[2], live, targets)
            other, b = annotate(s[3], live, targets)
            inner, live = [then, other, a, b], a | b
        elif kind == "block":
            body, live = annotate(s[1], live, [*targets, live])
            inner = [body]
        elif kind == "loop":
            top = frozenset()
            while True:
                body, more = annotate(s[1], top, [*targets, top])
                if more <= top:
                    break
                top |= more
            inner, live = [body], top
            after = top
        elif kind in ("set", "call"):
            live = live - writes(s)
        for e in parts(s):
            live |= uses(e, {}).keys()
        out.append((s, after, inner))
    return out[::-1], live


def compact(n):
    """The best code that puts a number on the stack. An instruction more has to save three bytes."""
    ways = [(push(n), 0)]
    both = (1 << 256) - 1
    if n:
        zeros = (n & -n).bit_length() - 1
        ways.append((push(n >> zeros) + push(zeros) + bytes([CODES["SHL"]]), 2))
        ways.append((push(n ^ both) + bytes([CODES["NOT"]]), 1))
        if n & (n + 1) == 0:
            ways.append((push(0) + bytes([CODES["NOT"]]) + push(256 - n.bit_length()) + bytes([CODES["SHR"]]), 3))
        high = n ^ both
        if high & (high + 1) == 0:
            ways.append((push(0) + bytes([CODES["NOT"]]) + push(high.bit_length()) + bytes([CODES["SHL"]]), 3))
    return min(ways, key=lambda w: len(w[0]) + 3 * w[1])[0]


class StackEmitter(Emitter):
    def __init__(self, functions, entry, attached=b""):
        self.kept = {name: set() for name in functions}
        super().__init__(functions, entry, attached)

    def extent(self, name):
        return 32 * self.functions[name].words

    def place(self):
        """Give each function its memory. The registers come first, as short addresses save code."""
        places = {}
        for name in self.names:
            places.setdefault(name, 96)
            end = places[name] + 32 * len(self.kept[name])
            for g in calls(self.functions[name]):
                places[g] = max(places.get(g, 96), end)
        first = max(places[n] + 32 * len(self.kept[n]) for n in self.names)
        super().place()
        self.bases = {n: b - 96 + first for n, b in self.bases.items()}
        self.homes, self.end = places, self.end - 96 + first

    def home(self, r):
        return self.homes[self.name] + 32 * sorted(self.kept[self.name]).index(r)

    def memory(self, name):
        return self.bases[name]

    def height(self):
        return len([i for i in self.stack if i != "return"])

    # The stack. An item is a register, "return", ("result", i) or None for one that isn't needed.

    def dup(self, i):
        depth = len(self.stack) - i
        if depth > REACH:
            raise Deep(i)
        self.code.append(bytes([0x7F + depth]))
        self.stack.append(None)

    def swap(self, i):
        depth = len(self.stack) - 1 - i
        if depth > REACH:
            raise Deep(i)
        if depth:
            self.code.append(bytes([0x8F + depth]))
            self.stack[i], self.stack[-1] = self.stack[-1], self.stack[i]

    def pop(self):
        self.op("POP")
        self.stack.pop()

    def push(self, n):
        self.code.append(compact(n) if isinstance(n, int) else n)
        self.stack.append(None)

    def find(self, r):
        for i in reversed(range(len(self.stack))):
            if self.stack[i] == r and self.stack[i] is not None:
                return i
        return None

    def expression(self, e, dying=frozenset()):
        if isinstance(e, int):
            self.push(e)
        elif e[0] == "r":
            self.read(e[1], dying)
        elif e[0] == "frame":
            self.push(self.memory(self.name) + e[1])
        elif e[0] == "code":
            self.push(len(self.attached) if e[1] == "size" else self.attachment(e[1]))
        elif e[0] == "FREE":
            self.push(64)
            self.op("MLOAD")
        else:
            args = list(e[1:])
            if e[0] in SWAPS and self.better(args[::-1], args, dying):
                args = args[::-1]
            self.operands(args, dying)
            self.op(e[0])
            self.drop(len(args))
            self.stack.append(None)

    def drop(self, count):
        if count:
            del self.stack[-count:]

    def better(self, args, other, dying):
        """Whether these operands are better to compute in this order."""
        return self.ready(args, dying) > self.ready(other, dying)

    def ready(self, args, dying):
        """How many of the operands, from the last on, are on top of the stack and not needed again."""
        for count in range(len(args), 0, -1):
            wanted = [a[1] if isinstance(a, tuple) and a[0] == "r" else None for a in reversed(args[-count:])]
            top = len(self.stack) - count
            if (
                top >= self.floor
                and None not in wanted
                and self.stack[top:] == wanted
                and all(r in dying for r in wanted)
                and self.temps == 0
            ):
                return count
        return 0

    def operands(self, args, dying):
        count = self.ready(args, dying)
        if count:
            self.stack[-count:] = [None] * count
            self.temps += count
        for a in reversed(args[: len(args) - count]):
            self.expression(a, dying)
            self.temps += 1
        self.temps -= len(args)

    def read(self, r, dying):
        if r in self.kept[self.name]:
            self.push(self.home(r))
            self.op("MLOAD")
            return
        i = self.find(r)
        if i is None:
            # Nothing has set it on this way through the code, so its value doesn't matter.
            self.push(0)
            return
        if r in dying and i >= self.floor and self.temps <= 1 and i >= len(self.stack) - 1 - (self.temps or 99):
            self.swap(i)
            self.stack[-1] = None
            return
        self.dup(i)

    def clean(self, live):
        """Drop what nothing needs from the top."""
        while len(self.stack) > self.floor and self.stack[-1] != "return" and self.stack[-1] not in live:
            self.pop()

    def shrink(self, height):
        while len(self.stack) > height:
            self.pop()

    def put(self, r, live):
        """Give the value on top of the stack to a register."""
        if r in self.kept[self.name]:
            self.push(self.home(r))
            self.op("MSTORE")
            self.drop(2)
            return
        i = self.find(r)
        if i is not None and (i < self.floor or len(self.stack) - self.base > HIGH):
            self.swap(i)
            self.stack[i] = r
            self.pop()
            return
        if i is not None:
            self.stack[i] = None
        if i is None and len(self.stack) - self.base > HIGH:
            low = max(self.floor, len(self.stack) - 1 - REACH)
            for j in range(low, len(self.stack) - 1):
                if self.stack[j] != "return" and self.stack[j] not in live:
                    self.swap(j)
                    self.stack[j] = r
                    self.pop()
                    return
        self.stack[-1] = r

    # Statements.

    def body(self, body, targets):
        for i, (s, after, inner) in enumerate(body):
            self.statement(s, after, inner, targets)
            if ends([s]):
                break
            if i + 1 == len(body) or body[i + 1][0][0] not in ("stop", "panic", "return", "exit"):
                self.clean(after)

    def dying(self, s, after):
        counts = {}
        for e in parts(s):
            uses(e, counts)
        gone = after - writes(s) if s[0] in ("set", "call") else after
        return {r for r, n in counts.items() if n == 1 and r not in gone}

    def reserve(self, registers):
        """Put these on the stack, for code that sets them on several ways."""
        for r in sorted(registers):
            if r not in self.kept[self.name] and self.find(r) is None:
                self.push(0)
                self.stack[-1] = r

    def statement(self, s, after, inner, targets):
        kind = s[0]
        self.temps = 0
        dying = self.dying(s, after)
        if kind == "set":
            self.expression(s[2], dying)
            self.put(s[1], after)
        elif refusal(s) is not None:
            r = refusal(s)
            self.floor = 0
            self.read(r, {r})
            self.jump(self.refuse)
        elif kind in ("do", "stop"):
            args = list(s[2:])
            if s[1] == "FREE":
                self.expression(args[0], dying)
                self.push(64)
                self.op("MSTORE")
                self.drop(2)
                return
            self.operands(args, dying)
            self.op(s[1])
            self.drop(len(args))
        elif kind == "panic":
            self.expression(s[1], dying)
            self.jump(self.panic)
        elif kind == "exit":
            label, height = targets[-1 - s[1]]
            self.shrink(height)
            self.jump(label)
        elif kind == "if":
            self.branch(s, after, inner, targets)
        elif kind == "block":
            self.reserve(writes(s) & after)
            end, height, floor = self.label(), len(self.stack), self.floor
            self.floor = height
            before = list(self.stack)
            self.body(inner[0], [*targets, (end, height)])
            if not ends(s[1]):
                self.shrink(height)
            self.stack, self.floor = before, floor
            self.mark(end)
        elif kind == "loop":
            self.reserve(writes(s) & after)
            top, height, floor = self.label(), len(self.stack), self.floor
            self.floor = height
            self.mark(top)
            before = list(self.stack)
            self.body(inner[0], [*targets, (top, height)])
            if not ends(s[1]):
                self.shrink(height)
                self.jump(top)
            self.stack, self.floor = before, floor
        elif kind == "return":
            self.leave(s[1], dying)
        else:
            self.call(s, after, dying)

    def later(self, body, targets, end=None):
        """Emit this body after the rest of the function, and give its label."""
        label = self.label()
        self.waiting.append((label, body, targets, list(self.stack), self.floor, end))
        return label

    def branch(self, s, after, inner, targets):
        _, c, then, other = s
        ann_then, ann_other, live_then, live_other = inner
        falls = [not ends(then), not ends(other)]
        if all(falls):
            self.reserve(writes(s) & after)
        dying = self.dying(s, live_then | live_other)
        self.temps = 0
        if not then:
            c, then, other, ann_then, ann_other = simplify(("ISZERO", c)), other, then, ann_other, ann_then
            falls.reverse()
        if falls == [True, False]:
            # What ends goes out of the way.
            c, then, other, ann_then, ann_other = simplify(("ISZERO", c)), other, then, ann_other, ann_then
            falls.reverse()
        self.expression(c, dying)
        self.stack.pop()
        if len(then) == 1 and then[0][0] == "exit" and targets[-1 - then[0][1]][1] == len(self.stack):
            self.jump(targets[-1 - then[0][1]][0], "JUMPI")
            self.body(ann_other, targets)
            return
        if len(then) == 1 and self.stack and refusal(then[0]) == self.stack[-1] is not None:
            # The code for this only reads the top of the stack.
            self.jump(self.refuse, "JUMPI")
            self.body(ann_other, targets)
            return
        if not falls[0]:
            self.jump(self.later(ann_then, targets), "JUMPI")
            self.body(ann_other, targets)
            return
        height, floor = len(self.stack), self.floor
        self.floor = height
        end = self.label()
        self.jump(self.later(ann_then, targets, (end, height)), "JUMPI")
        self.body(ann_other, targets)
        self.shrink(height)
        self.mark(end)
        self.floor = floor

    def leave(self, results, dying):
        require(self.name != self.entry, "the entry returns")
        self.floor = self.base
        self.operands(results, dying)
        count = len(results)
        for i in range(count):
            self.stack[-1 - i] = ("result", i)
        places = {"return": count} | {("result", i): count - 1 - i for i in range(count)}
        first = self.stack.index("return")
        while True:
            top = len(self.stack) - 1 - first
            to = places.get(self.stack[-1]) if self.stack[-1] is not None else None
            if to is None:
                self.pop()
            elif to != top:
                self.swap(first + to)
            else:
                wrong = [i for i in range(top) if places.get(self.stack[first + i]) != i]
                if not wrong:
                    break
                self.swap(first + wrong[-1])
        self.op("JUMP")

    def call(self, s, after, dying):
        _, name, arguments, results = s
        back = self.label()
        self.push(("push", back))
        self.temps = 1
        self.operands(arguments, dying)
        self.jump(self.starts[name])
        self.mark(back, self.height() - 1 - len(arguments) + len(results))
        self.drop(1 + len(arguments))
        self.stack += [None] * len(results)
        top = len(self.stack) - 1
        stored = []
        for i, r in enumerate(results):
            if r not in after:
                continue
            old = self.find(r)
            if r in self.kept[self.name] or (old is not None and old < self.floor):
                stored.append((top - i, r))
                continue
            if old is not None:
                self.stack[old] = None
            self.stack[top - i] = r
        for i, r in stored:
            if i != len(self.stack) - 1:
                self.dup(i)
            if r in self.kept[self.name]:
                self.push(self.home(r))
                self.op("MSTORE")
                self.drop(2)
            else:
                old = next(j for j in range(self.floor) if self.stack[j] == r)
                self.swap(old)
                self.stack[old] = r
                self.pop()

    # Functions.

    def function(self, name):
        f = self.functions[name]
        self.name, self.waiting = name, []
        body, live = annotate(f.body, frozenset(), [])
        self.stack = ["return"] if name != self.entry else []
        self.base = self.floor = 0
        for r in reversed(f.params):
            self.stack.append(r if r in live else None)
        kept = self.kept[name]
        for r in f.params:
            if r in kept and r in live:
                i = self.find(r)
                if i != len(self.stack) - 1:
                    self.dup(i)
                self.stack[i] = None
                self.push(self.home(r))
                self.op("MSTORE")
                self.drop(2)
        self.clean(live)
        self.body(body, [])
        while self.waiting:
            label, body, targets, self.stack, self.floor, end = self.waiting.pop(0)
            self.mark(label)
            self.body(body, targets)
            if end:
                self.shrink(end[1])
                self.jump(end[0])

    def spill(self, i):
        """Keep the register in memory that costs least, of those that are on top of what was needed."""
        weights = {}

        def weigh(body, by):
            for s in body:
                for e in parts(s):
                    for r, n in uses(e, {}).items():
                        weights[r] = weights.get(r, 0) + n * by
                if s[0] in ("set", "call"):
                    for r in writes(s):
                        weights[r] = weights.get(r, 0) + by
                for b in bodies(s):
                    weigh(b, by * (8 if s[0] == "loop" else 1))

        weigh(self.functions[self.name].body, 1)
        choice = [r for r in self.stack[i:] if isinstance(r, int)]
        require(choice, f"{self.name} needs too much of the stack at once")
        self.kept[self.name].add(min(choice, key=lambda r: (weights.get(r, 0), r)))

    def run(self):
        self.starts = {name: self.label() for name in self.names}
        self.panic, self.rest, self.last, self.refuse = self.label(), self.label(), self.label(), self.label()
        self.stack = []
        # Where memory is doesn't change what is on the stack, so first find what must be there.
        self.place()
        for name in self.names:
            while True:
                self.code = []
                try:
                    self.function(name)
                    break
                except Deep as deep:
                    self.spill(deep.args[0])
                    self.place()
        self.place()
        self.code = [push(self.end)]
        self.store(64)
        for name in self.names:
            if name != self.entry:
                self.mark(self.starts[name], len(self.functions[name].params), "function")
            self.function(name)
        self.mark(self.refuse, 1, "ending")
        for op in ("DUP1", "MLOAD", "SWAP1"):
            self.op(op)
        self.code.append(push(32))
        self.op("ADD")
        self.op("REVERT")
        return self.finish()


def emit(functions, entry, attached=b""):
    return StackEmitter(functions, entry, attached).run()
