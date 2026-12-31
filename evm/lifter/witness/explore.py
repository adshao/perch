# SPDX-License-Identifier: Apache-2.0
"""Follow a contract's bytecode from the start of a call, with inputs that aren't known yet, and look at the end of each call
whether a rule can be broken there.

All other contracts, and whoever calls, are played by actors. An actor may give any answer, and while it is called it may call the
contract again, so a debt can be made in a callback. What each actor does is written down, for `replay.py` to do the same on an
EVM. What isn't followed here is counted in `Explorer.left`, so that "none found" can say how far that goes.
"""

import collections
import re
import time

import terms
from terms import MASK, Model, add, and_, bit, bytes_in, eq, given, hashed, inverse, ite, le, lt, not_, sel, sub, three, truth, two, var, word_of

# How large the code of an actor is, which the contract may ask.
ACTOR_SIZE = 8192
CLOCK = 0xC10CC10CC10CC10CC10CC10CC10CC10CC10CC10C
ORIGIN = 0x0121610121610121610121610121610121610121
LOW = 1 << 20
FUNDS = 100
CHAIN = 1


class Stop(Exception):
    """This way isn't followed further."""


class Dead(Exception):
    """No inputs go this way."""


def part_types(text):
    """The types in a list of them."""
    out, depth, now = [], 0, ""
    for c in text:
        if c == "," and not depth:
            out.append(now)
            now = ""
            continue
        depth += (c == "(") - (c == ")")
        now += c
    return [*out, now] if now else out


def dynamic(t):
    if t.endswith("[]") or t in ("bytes", "string"):
        return True
    if m := re.fullmatch(r"(.*)\[(\d+)\]", t):
        return dynamic(m[1])
    return t.startswith("(") and any(map(dynamic, part_types(t[1:-1])))


def encoded(types, fresh, many):
    """Arguments of these types as words. Each list and each string has `many` items or words."""
    heads, tails = [], []
    for t in types:
        if dynamic(t):
            if t in ("bytes", "string"):
                tail = [32 * many, *(fresh() for _ in range(many))]
            elif t.endswith("[]"):
                tail = [many, *encoded([t[:-2]] * many, fresh, many)]
            elif t.startswith("("):
                tail = encoded(part_types(t[1:-1]), fresh, many)
            else:
                base, n = re.fullmatch(r"(.*)\[(\d+)\]", t).groups()
                tail = encoded([base] * int(n), fresh, many)
            heads.append(None)
            tails.append(tail)
        elif t.startswith("("):
            heads += encoded(part_types(t[1:-1]), fresh, many)
        elif m := re.fullmatch(r"(.*)\[(\d+)\]", t):
            heads += encoded([m[1]] * int(m[2]), fresh, many)
        else:
            heads.append(fresh())
    at, out = 32 * len(heads), []
    left = iter(tails)
    for h in heads:
        if h is None:
            out.append(at)
            at += 32 * len(next(left))
        else:
            out.append(h)
    return out + [w for tail in tails for w in tail]


class View:
    """What the contract keeps at some moment, for a rule to ask about. `keys` are all that may matter."""

    def __init__(self, base, writes, keys):
        self.base, self.writes, self.keys = base, writes, keys

    def word(self, space, key):
        return load(self.base, space, self.writes[space], key)

    def storage(self, key):
        return self.word("storage", key)

    def transient(self, key):
        return self.word("transient", key)

    def same(self, other, space, but=()):
        """Whether each word is as it was at another moment, apart from those at these keys."""
        return and_(*(terms.or_(eq(self.word(space, k), other.word(space, k)), *(eq(k, b) for b in but)) for k in self.keys[space]))

    def count(self, space, but=()):
        """How many words aren't 0, apart from those at these keys."""
        total, before = self.base.others(space), []
        for k in self.keys[space]:
            new = and_(*(not_(eq(k, b)) for b in (*but, *before)))
            before.append(k)
            total = add(total, bit(and_(new, truth(self.word(space, k)))))
        return total


class Base:
    """The state in which it all begins. A part is empty but for some known words, or any."""

    def __init__(self, any_=(), known=None):
        self.any, self.known = set(any_), known or {}

    def at(self, space, key):
        if space in self.any:
            return sel(space, key)
        out = 0
        for k, v in self.known.get(space, {}).items():
            out = ite(eq(k, key), v, out)
        return out

    def others(self, space):
        """How many other words aren't 0, of which nothing else is known."""
        return var(f"others_{space}", 2) if space in self.any else 0


def load(base, space, writes, key):
    tests = []
    for k, v in reversed(writes):
        same = eq(k, key)
        if same is True:
            out = v
            break
        if same is not False:
            tests.append((same, v))
    else:
        out = base.at(space, key)
    for same, v in reversed(tests):
        out = ite(same, v, out)
    return out


# A call of the contract: by whom, in which entry of an actor (None if it begins a transaction), and in which phase.
# `undone` says that it fails.
Made = collections.namedtuple("Made", "name data caller value entry phase undone")
# A call of an actor: what it is asked, in which phase, and what it answers. Its calls of the contract are those in `made`.
Entry = collections.namedtuple("Entry", "who data value static phase ok reply during")


class Asked:
    """A call of the contract, for a rule to ask about: its function's signature, its arguments as words, and by whom it is."""

    def __init__(self, name, data, caller, value, this, time_):
        self.name, self.caller, self.value, self.this, self.time = name.split("(")[0], caller, value, this, time_
        self.args = [word_of(data[i : i + 32]) for i in range(4, len(data), 32)]


class Frame:
    __slots__ = ("pc", "stack", "memory", "size", "data", "value", "caller", "reply", "before", "visits", "made", "room", "entry")

    def copy(self):
        f = Frame()
        for x in Frame.__slots__:
            setattr(f, x, getattr(self, x, None))
        f.stack, f.memory, f.visits = list(self.stack), dict(self.memory), dict(self.visits)
        return f


class Way:
    """How far one way of running got."""

    __slots__ = ("frames", "conditions", "model", "sure", "writes", "reads", "made", "entries", "phase", "balance", "actors", "loose", "broken", "tries")

    def copy(self):
        w = Way()
        for x in Way.__slots__:
            setattr(w, x, getattr(self, x))
        w.frames = [f.copy() for f in self.frames]
        return w

    def suppose(self, c):
        """Add a condition. False if it can't hold."""
        if c is True or c in self.conditions:
            return True
        if c is False or not_(c) in self.conditions:
            return False
        self.conditions = {**self.conditions, c: None}
        if self.sure and not self.model(c):
            self.sure = False
        self.loose += not self.sure
        return True


class Found:
    """A way at whose end the rule is broken, with inputs for which it goes that way."""

    def __init__(self, way, made):
        """`way` is how all goes on after that call, whose number is `made`."""
        self.way, self.made = way, made
        self.whole = way.made[made].entry is None


class Explorer:
    def __init__(self, code, functions, rule, solver, base, this, visits=24, depth=3, many=0, needed=None, known=None):
        """`functions` are the signatures to call, by selector. `rule` has `before(state, call)` and `after(state, state, call)`, and may
        have `refused(state, call)`, which says when a call may fail. `known` keeps what the solver said, for another search."""
        self.code, self.functions, self.rule, self.solver, self.base, self.this = code, functions, rule, solver, base, this
        self.visits, self.depth, self.many, self.needed = visits, depth, many, needed
        self.left, self.ends, self.steps, self.known = collections.Counter(), collections.Counter(), 0, {} if known is None else known
        self.lands, self.parsed, i = set(), [None] * len(code), 0
        while i < len(code):
            o = code[i]
            n = o - 0x5F if 0x5F <= o <= 0x7F else 0
            self.parsed[i] = o, int.from_bytes(code[i + 1 : i + 1 + n].ljust(n, b"\0"), "big") if n else 0, i + 1 + n
            if o == 0x5B:
                self.lands.add(i)
            i += 1 + n

    # Ways.

    def start(self):
        w = Way()
        w.frames, w.conditions, w.model, w.sure = [], {}, Model(), True
        w.writes, w.reads = {"storage": (), "transient": ()}, {"storage": (), "transient": ()}
        w.made, w.entries, w.phase, w.balance, w.actors, w.loose, w.broken, w.tries = (), (), 0, var("funds", FUNDS), (), 0, None, 0
        return w

    def check(self, w):
        """Whether some inputs go this way, for sure."""
        if w.sure:
            return True
        found = self.solve(w.conditions)
        if not found:
            if found is None:
                self.left["the solver gave up"] += 1
            return False
        w.model, w.sure, w.loose = found, True, 0
        return True

    def solve(self, conditions):
        key = frozenset(conditions)
        if key not in self.known:
            self.known[key] = self.solver.solve(list(conditions))
        return self.known[key]

    def view(self, w, writes):
        keys = {space: list(dict.fromkeys([k for k, _ in w.writes[space]] + list(w.reads[space]) + (list(self.base.known.get(space, {})) if space not in self.base.any else []))) for space in writes}
        return View(self.base, writes, keys)

    def actor(self, w, who):
        """This address is played by an actor."""
        if isinstance(who, int):
            return who >= LOW and who not in (self.this, CLOCK)
        fine = w.suppose(le(LOW, who)) and w.suppose(not_(eq(who, self.this))) and w.suppose(not_(eq(who, CLOCK)))
        if fine and who not in w.actors:
            w.actors = (*w.actors, who)
        return fine

    def call(self, w, selector, caller, entry):
        """Have an actor call this function, with any arguments."""
        i = len(w.made)
        count = iter(range(1000))
        name = self.functions[selector]
        words = encoded(part_types(name[name.index("(") + 1 : -1]), lambda: var(f"call{i}_{next(count)}"), self.many)
        data = [*selector.to_bytes(4, "big"), *(b for x in words for b in bytes_in(x))]
        w.phase += 1
        value = var(f"value{i}", FUNDS)
        f = Frame()
        f.pc, f.stack, f.memory, f.size, f.data, f.value, f.caller, f.reply = 0, [], {}, 0, data, value, caller, []
        f.visits, f.made, f.room, f.entry = {}, i, None, entry
        f.before = w.writes, w.balance
        w.balance = add(w.balance, value)
        w.made = (*w.made, Made(name, data, caller, value, entry, w.phase, False))
        w.frames.append(f)
        return w

    # The search.

    def search(self, calls, seconds, tops=1, first=None, starts=None, only=None, stop=lambda found: False):
        """All ways in which the rule can be broken, with at most so many calls of the contract. The first is to one of `first`.
        With `starts`, go on from these ways. `only` may leave out what is found, before a solver is asked."""
        until = time.monotonic() + seconds
        todo = list(starts or [])
        if starts is None:
            self.calls = calls
            for s in reversed(first or self.choices(self.start())):
                w = self.start()
                caller = var("caller0", 160)
                if self.actor(w, caller):
                    todo.append(self.call(w, s, caller, None))
        self.calls, self.tops, self.only = calls, tops, only
        while todo:
            if time.monotonic() > until:
                self.left["there was no time for all ways"] += 1
                return
            w = todo.pop()
            try:
                after = self.run(w)
            except Dead:
                continue
            except (Stop, terms.Unknown) as e:
                self.left[str(e)] += 1
                continue
            for x in after:
                if isinstance(x, Found):
                    yield x
                    if stop(x):
                        return
                else:
                    todo.append(x)

    def choices(self, w):
        """Which functions an actor may call now. The last call has to be to the one that is asked about, if none was yet."""
        if self.needed is None or len(w.made) < self.calls - 1 or any(m.name == self.functions[self.needed] for m in w.made):
            return list(self.functions)
        return [self.needed]

    def resume(self, w, calls, tops=1):
        """What can come after a found way, with so many calls in all."""
        self.calls, self.tops = calls, tops
        return self.options(w) if w.frames else []

    def options(self, w):
        """What comes after a call of the contract by an actor, or when one is asked: more calls, or its answer."""
        out = []
        if not w.frames:
            if len(w.made) < self.calls and sum(m.entry is None for m in w.made) < self.tops:
                for s in self.choices(w):
                    n = w.copy()
                    # A new transaction. What is only kept for one is gone.
                    n.writes = {**n.writes, "transient": ()}
                    caller = var(f"caller{len(w.made)}", 160)
                    if self.actor(n, caller):
                        out.append(self.call(n, s, caller, None))
            return out
        f = w.frames[-1]
        _, _, entry = f.room
        e = w.entries[entry]
        if not e.static and len(w.made) < self.calls and len(w.frames) < self.depth:
            for s in self.choices(w):
                out.append(self.call(w.copy(), s, e.who, entry))
        return [*out, *self.answers(w)]

    def answers(self, w):
        """The answers of the actor that is being asked: one of these sizes, with any words."""
        b, k, entry = w.frames[-1].room
        called = any(m.entry == entry for m in w.made)
        sizes = [32, 0] if k == 32 else [0, 64, 32] if k == 0 else [k, 0]
        out = []
        for ok, n in [(0, 0)] * (not called) + [(1, n) for n in reversed(sizes)]:
            x = w.copy()
            f = x.frames[-1]
            reply = [b_ for i in range((n + 31) // 32) for b_ in bytes_in(var(f"answer{entry}_{i}"))][:n]
            old = x.entries[entry]
            x.entries = (*x.entries[:entry], old._replace(ok=ok, reply=reply), *x.entries[entry + 1 :])
            if not ok and not old.static:
                # What a call changed is undone if it fails, also how often the actors were called.
                x.phase = old.phase
            if ok:
                if x.frames[-1] is f and not old.static:
                    x.balance = sub(x.balance, old.value)
            fine = True
            if old.static or not ok:
                for i, e in enumerate(x.entries[:entry]):
                    if e.phase == old.phase and e.reply is not None and len(e.data) == len(old.data):
                        # Asked the same again, with nothing in between, an actor says the same.
                        same = and_(eq(e.who, old.who), *(eq(word_of(e.data[j : j + 32]), word_of(old.data[j : j + 32])) for j in range(0, len(e.data), 32)))
                        if len(e.reply) != n or e.ok != ok:
                            fine = fine and x.suppose(not_(same))
                        else:
                            for j in range(0, n, 32):
                                fine = fine and x.suppose(terms.implies(same, eq(word_of(e.reply[j : j + 32]), word_of(reply[j : j + 32]))))
            if fine:
                self.answered(f, ok, reply)
                out.append(x)
        return out

    def answered(self, f, ok, reply):
        b, k, _ = f.room
        f.reply, f.room = reply, None
        self.put(f, b, reply[: min(k, len(reply))])
        f.stack.append(ok)

    def ended(self, w, reply):
        """A call of the contract ends, and what it changed stays."""
        if not self.check(w):
            return []
        f = w.frames[-1]
        made = w.made[f.made]
        self.ends[made.name] += 1
        out = self.judged(w, f, False) if w.broken is None or made.entry is None else []
        w.frames.pop()
        w.phase += 1
        return [*self.options(w), *out] if w.frames or self.tops > 1 else out

    def judged(self, w, f, undone):
        """Whether the rule can be broken by this call, which ends now or fails."""
        made = w.made[f.made]
        if self.only is not None and not self.only(w, made):
            return []
        s, call = self.view(w, f.before[0]), Asked(made.name, f.data, f.caller, f.value, self.this, var("time", 40))
        holds = self.rule.refused(s, call) if undone else self.rule.after(s, self.view(w, w.writes), call)
        conditions = {**w.conditions, **dict.fromkeys(c for c in (self.rule.before(s, call), not_(holds)) if c is not True)}
        if False in conditions:
            return []
        model = w.model if w.sure and all(map(w.model, conditions)) else self.solve(conditions)
        if not model:
            if model is None:
                self.left["the solver gave up"] += 1
            return []
        n = w.copy()
        n.conditions, n.model, n.sure, n.loose, n.broken = conditions, model, True, 0, f.made
        n.frames.pop()
        if undone:
            n.made = (*n.made[: f.made], made._replace(undone=True))
            n.writes, n.balance, n.phase = *f.before, made.phase
        n.phase += 1
        return [Found(n, f.made)]

    def fails(self, w):
        """A call of the contract ends, and what it changed is undone. Only some rules ask about that."""
        f = w.frames[-1]
        if not hasattr(self.rule, "refused") or w.broken is not None:
            return []
        self.ends[w.made[f.made].name + " fails"] += 1
        return self.judged(w, f, True)

    # Instructions.

    def put(self, f, at, some):
        if some:
            for i, x in enumerate(some):
                f.memory[at + i] = x
            f.size = max(f.size, (at + len(some) + 31) // 32 * 32)

    def get(self, f, at, n):
        if n:
            f.size = max(f.size, (at + n + 31) // 32 * 32)
        return [f.memory.get(i, 0) for i in range(at, at + n)]

    def known_number(self, w, x, others, most=1 << 16):
        """A number for this word. Ways with other numbers are put in `others`, a few of them."""
        if not isinstance(x, int):
            if not self.check(w):
                raise Dead
            n = w.model(x)
            if w.tries < 2:
                o = w.copy()
                o.tries += 1
                if o.suppose(not_(eq(x, n))):
                    others.append(o)
            else:
                self.left["a place or size that may be many numbers"] += 1
            w.suppose(eq(x, n))
            x = n
        if x > most:
            raise Stop("a place or size too large to follow")
        return x

    def run(self, w):
        """Go on until there are several ways. Gives them, and what was found."""
        f = w.frames[-1]
        st, code = f.stack, self.parsed
        size = len(code)
        while True:
            self.steps += 1
            o, pushed, after = code[f.pc] if f.pc < size and code[f.pc] else (0, 0, 0)
            if 0x5F <= o <= 0x7F:
                st.append(pushed)
            elif 0x80 <= o < 0x90:
                st.append(st[0x7F - o])
            elif 0x90 <= o < 0xA0:
                n = 0x8E - o
                st[-1], st[n] = st[n], st[-1]
            elif o in terms.reference.TWO or o == 0x0A:
                a = st.pop()
                st[-1] = two(o, a, st[-1])
            elif o == 0x50:
                st.pop()
            elif o == 0x5B:
                n = f.visits[f.pc] = f.visits.get(f.pc, 0) + 1
                if n > self.visits:
                    raise Stop("a loop was cut")
            elif o == 0x15:
                st[-1] = bit(eq(st[-1], 0))
            elif o == 0x19:
                st[-1] = inverse(st[-1])
            elif o in (0x08, 0x09):
                a, b, m = st.pop(), st.pop(), st.pop()
                st.append(three(o, a, b, m))
            elif o == 0x56:
                to = st.pop()
                if not isinstance(to, int):
                    raise Stop("a jump to an unknown place")
                if to not in self.lands:
                    return self.fails(w)
                f.pc = to
                continue
            elif o == 0x57:
                to, c = st.pop(), truth(st.pop())
                if c is True:
                    if to not in self.lands:
                        return self.fails(w)
                    f.pc = to
                    continue
                if c is not False:
                    if w.loose > 12 and not self.check(w):
                        return []
                    likely = w.sure and w.model(c)
                    n = w.copy()
                    out = []
                    if n.suppose(not_(c)):
                        n.frames[-1].pc = after
                        out.append(n)
                    if to in self.lands and w.suppose(c):
                        f.pc = to
                        out.append(w)
                    # What the inputs at hand do comes last, and is followed first.
                    return out if likely else out[::-1]
            elif o in (0x51, 0x52, 0x53, 0x35, 0x20, 0x37, 0x39, 0x3E, 0x5E, 0xF3, 0xFD, 0x3C) or 0xA0 <= o < 0xA5:
                # First all places and sizes have to be known.
                n = terms.reference.TAKES[o]
                args = st[len(st) - n :][::-1]
                needs = {0x51: [0], 0x52: [0], 0x53: [0], 0x35: [0], 0x20: [0, 1], 0xF3: [0, 1], 0xFD: [], 0x3C: [1, 2, 3]}.get(o, [0, 1, 2] if n == 3 and o < 0xA0 else [0, 1])
                if o == 0x35 and not isinstance(args[0], int) or any(not isinstance(args[i], int) for i in needs):
                    others = []
                    for i in needs:
                        args[i] = self.known_number(w, args[i], others, 1 << 256)
                    st[len(st) - n :] = args[::-1]
                    return [*others, w]
                del st[len(st) - n :]
                if any(args[i] > 1 << 20 for i in needs if o not in (0x35, 0x37, 0x39, 0x3E) or i != 1) and not (o == 0x35):
                    return []
                if o == 0x51:
                    st.append(word_of(self.get(f, args[0], 32)))
                elif o == 0x52:
                    self.put(f, args[0], bytes_in(args[1]))
                elif o == 0x53:
                    self.put(f, args[0], bytes_in(args[1])[31:])
                elif o == 0x35:
                    a = args[0]
                    st.append(word_of((f.data[a : a + 32] if a < len(f.data) else []) + [0] * (32 - max(0, min(32, len(f.data) - a)))))
                elif o == 0x20:
                    st.append(hashed(self.get(f, *args)))
                elif o in (0x37, 0x39, 0x3E, 0x5E):
                    a, b, n = args
                    if o == 0x3E and b + n > len(f.reply):
                        return self.fails(w)
                    source = self.get(f, b, n) if o == 0x5E else {0x37: f.data, 0x39: self.code, 0x3E: f.reply}[o][b : b + n]
                    self.put(f, a, [*source, *[0] * (n - len(source))])
                elif o == 0xF3:
                    return self.ended(w, self.get(f, *args))
                elif o == 0xFD:
                    return self.fails(w)
                elif o == 0x3C:
                    raise Stop("code of another contract is read")
            elif o == 0x54 or o == 0x5C:
                space, key = "storage" if o == 0x54 else "transient", st.pop()
                if key not in w.reads[space]:
                    w.reads = {**w.reads, space: (*w.reads[space], key)}
                st.append(load(self.base, space, w.writes[space], key))
            elif o == 0x55 or o == 0x5D:
                space, key, x = "storage" if o == 0x55 else "transient", st.pop(), st.pop()
                w.writes = {**w.writes, space: (*w.writes[space], (key, x))}
            elif o == 0:
                return self.ended(w, [])
            elif o in (0x30, 0x32, 0x33, 0x34, 0x36, 0x38, 0x3D, 0x41, 0x42, 0x43, 0x45, 0x46, 0x47, 0x48, 0x58, 0x59, 0x5A, 0x3A):
                st.append(
                    {
                        0x30: lambda: self.this, 0x32: lambda: ORIGIN, 0x33: lambda: f.caller, 0x34: lambda: f.value, 0x36: lambda: len(f.data),
                        0x38: lambda: len(self.code), 0x3D: lambda: len(f.reply), 0x41: lambda: 0, 0x42: lambda: var("time", 40), 0x43: lambda: var("block", 32),
                        0x45: lambda: 30_000_000, 0x46: lambda: CHAIN, 0x47: lambda: w.balance, 0x48: lambda: 0, 0x58: lambda: f.pc, 0x59: lambda: f.size,
                        0x5A: lambda: 20_000_000, 0x3A: lambda: 0,
                    }[o]()
                )  # fmt: skip
            elif o == 0x3B:
                who = two(0x16, (1 << 160) - 1, st.pop())
                if isinstance(who, int) and who < LOW:
                    st.append(0)
                elif who == self.this:
                    st.append(len(self.code))
                elif not self.actor(w, who):
                    return []
                else:
                    st.append(ACTOR_SIZE)
            elif o in (0xF1, 0xFA):
                n = 7 if o == 0xF1 else 6
                args = st[len(st) - n :][::-1]
                if any(not isinstance(x, int) for x in args[-4:]):
                    others = []
                    for i in range(n - 4, n):
                        args[i] = self.known_number(w, args[i], others)
                    st[len(st) - n :] = args[::-1]
                    return [*others, w]
                del st[len(st) - n :]
                f.pc = after
                return self.outside(w, two(0x16, (1 << 160) - 1, args[1]), args[2] if o == 0xF1 else 0, *args[-4:], o == 0xFA)
            elif o == 0xFE or terms.reference.TAKES[o] is None:
                return self.fails(w)
            else:
                raise Stop(f"the instruction {o:#04x} isn't followed")
            f.pc = after

    def outside(self, w, who, value, a, n, b, k, static):
        """The contract calls another."""
        f = w.frames[-1]
        data = self.get(f, a, n)
        self.get(f, b, k)
        if isinstance(who, int) and who < LOW:
            return self.part_of_evm(w, who, data, b, k)
        if who == self.this:
            raise Stop("the contract calls itself")
        if not self.actor(w, who) or not w.suppose(le(value, w.balance)) or not self.check(w):
            return []
        f.room = b, k, len(w.entries)
        w.entries = (*w.entries, Entry(who, data, value, static, w.phase, None, None, f.made))
        if not static:
            w.phase += 1
        return self.options(w)

    def part_of_evm(self, w, who, data, b, k):
        f = w.frames[-1]
        f.room = b, k, None
        if who == 4:
            self.answered(f, 1, data)
            return [w]
        if who == 2:
            self.answered(f, 1, bytes_in(given("sha256", len(data), [word_of(data[i : i + 32]) for i in range(0, len(data), 32)])))
            return [w]
        if who == 1:
            data = (data + [0] * 128)[:128]
            found = given("recover", 128, [word_of(data[i : i + 32]) for i in range(0, 128, 32)], 160)
            none = w.copy()
            out = []
            if none.suppose(eq(found, 0)):
                self.answered(none.frames[-1], 1, [])
                out.append(none)
            if w.suppose(truth(found)):
                self.answered(f, 1, bytes_in(found))
                out.append(w)
            return out
        raise Stop(f"the contract at address {who} isn't followed")


assert MASK
