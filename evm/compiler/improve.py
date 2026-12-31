# SPDX-License-Identifier: Apache-2.0
"""Make the lowered code smaller and faster, without changing what it does.

`emit.py` is right for any code that `lower.py` gives, so all of this is optional.
"""

import copy
from bisect import bisect_right

from mir import require

ALL = (1 << 256) - 1
SHORT = (1 << 32) - 1
# These read what a statement can change.
READS = {"MLOAD", "SLOAD", "TLOAD", "KECCAK256", "BALANCE", "SELFBALANCE", "RETURNDATASIZE", "EXTCODESIZE", "EXTCODEHASH", "FREE"}
SLOW = {"SLOAD", "TLOAD", "BALANCE", "EXTCODESIZE", "EXTCODEHASH"}
# These do more than give a value, or give another one each time.
ACTS = {"CALL", "STATICCALL", "DELEGATECALL", "CREATE", "CREATE2", "GAS", "MSIZE"}


def signed(x):
    return x - (1 << 256) if x >> 255 else x


def divide(a, b):
    a, b = signed(a), signed(b)
    q = 0 if b == 0 else abs(a) // abs(b)
    return (-q if (a < 0) != (b < 0) else q) & ALL


def remainder(a, b):
    a, b = signed(a), signed(b)
    r = 0 if b == 0 else abs(a) % abs(b)
    return (-r if a < 0 else r) & ALL


def extend(k, x):
    width = 8 * k + 8
    if width >= 256:
        return x
    x &= (1 << width) - 1
    return x | (ALL - (1 << width) + 1) if x >> (width - 1) else x


COMPUTE = {
    "ADD": lambda a, b: a + b & ALL,
    "SUB": lambda a, b: a - b & ALL,
    "MUL": lambda a, b: a * b & ALL,
    "DIV": lambda a, b: a // b if b else 0,
    "MOD": lambda a, b: a % b if b else 0,
    "SDIV": divide,
    "SMOD": remainder,
    "ADDMOD": lambda a, b, m: (a + b) % m if m else 0,
    "MULMOD": lambda a, b, m: a * b % m if m else 0,
    "EXP": lambda a, b: pow(a, b, 1 << 256),
    "CLZ": lambda x: 256 - x.bit_length(),
    "SIGNEXTEND": extend,
    "LT": lambda a, b: int(a < b),
    "GT": lambda a, b: int(a > b),
    "SLT": lambda a, b: int(signed(a) < signed(b)),
    "SGT": lambda a, b: int(signed(a) > signed(b)),
    "EQ": lambda a, b: int(a == b),
    "ISZERO": lambda a: int(a == 0),
    "AND": lambda a, b: a & b,
    "OR": lambda a, b: a | b,
    "XOR": lambda a, b: a ^ b,
    "NOT": lambda a: a ^ ALL,
    "SHL": lambda n, x: x << n & ALL if n < 256 else 0,
    "SHR": lambda n, x: x >> n if n < 256 else 0,
    "SAR": lambda n, x: signed(x) >> min(n, 255) & ALL,
}
COMPARE = {"CMP": ("LT", "EQ", "GT"), "SCMP": ("SLT", "EQ", "SGT")}
TRUTHS = {"LT", "GT", "SLT", "SGT", "EQ", "ISZERO"}
SWAPS = {"ADD", "MUL", "AND", "OR", "XOR", "EQ"}
OPPOSITE = {"LT": "GT", "GT": "LT", "SLT": "SGT", "SGT": "SLT"}


def leaf(e):
    return isinstance(e, int) or e[0] in ("r", "frame", "data", "code")


def most(e, limits=None):
    """A bound on an expression's value, from bounds on registers."""
    if isinstance(e, int):
        return e
    if e[0] == "r":
        return limits.get(e[1], ALL) if limits else ALL
    if e[0] in TRUTHS:
        return 1
    if e[0] in COMPARE:
        return 2
    if e[0] == "LEN":
        return SHORT
    if e[0] == "CLZ":
        return 256
    if e[0] == "AND":
        return min(most(e[1], limits), most(e[2], limits))
    if e[0] in ("OR", "XOR"):
        return (1 << max(most(e[1], limits).bit_length(), most(e[2], limits).bit_length())) - 1
    if e[0] == "SHR" and isinstance(e[1], int):
        return most(e[2], limits) >> min(e[1], 256)
    if e[0] == "ADD":
        both = most(e[1], limits) + most(e[2], limits)
        return both if both <= ALL else ALL
    if e[0] == "MUL":
        return min(ALL, most(e[1], limits) * most(e[2], limits))
    if e[0] in ("DIV", "MOD"):
        return most(e[1], limits)
    return ALL


def simplify(e):
    if leaf(e):
        return e
    e = (e[0], *map(simplify, e[1:]))
    name, args = e[0], e[1:]
    if name in COMPUTE and all(isinstance(a, int) for a in args):
        return COMPUTE[name](*args)
    if len(args) == 2:
        a, b = args
        if name in SWAPS and isinstance(b, int):
            a, b = b, a
        e = (name, a, b)
        if name in ("ADD", "OR", "XOR", "SHL", "SHR", "SAR") and a == 0:
            return b
        if name == "ADD" and isinstance(a, int) and b[0] == "frame":
            return ("frame", b[1] + a)
        if name in ("SUB", "DIV") and b == (name == "DIV"):
            return a
        if name == "MUL" and a in (0, 1):
            return a and b
        if name == "AND" and isinstance(a, int):
            if a == 0:
                return 0
            if (a + 1) & a == 0 and most(b) <= a:
                return b
        if name == "EQ" and isinstance(a, int) and not leaf(b) and b[0] in COMPARE:
            return simplify((COMPARE[b[0]][a], *b[1:])) if a < 3 else 0
        if name == "OR":
            for x, y in ((a, b), (b, a)):
                if not leaf(x) and x[0] in OPPOSITE and not leaf(y) and y[0] == "EQ" and set(x[1:]) == set(y[1:]):
                    return ("ISZERO", (OPPOSITE[x[0]], *x[1:]))
        if name == "EQ" and a == 0:
            return simplify(("ISZERO", b))
        if name == "GT" and b == 0:
            return simplify(("ISZERO", ("ISZERO", a)))
        if name == "LT" and a == 0:
            return simplify(("ISZERO", ("ISZERO", b)))
        if name in ("ADD", "AND", "OR", "XOR") and isinstance(a, int) and b[0] == name and isinstance(b[1], int):
            return simplify((name, COMPUTE[name](a, b[1]), b[2]))
    if name == "ISZERO":
        inner = args[0]
        if inner[0] in COMPARE:
            return simplify((COMPARE[inner[0]][0], *inner[1:]))
        if inner[0] == "ISZERO" and inner[1][0] in TRUTHS:
            return inner[1]
        if inner[0] == "XOR" and inner[1] == 1 and most(inner[2]) <= 1:
            return inner[2] if inner[2][0] in TRUTHS else ("ISZERO", ("ISZERO", inner[2]))
    return e


def test(e):
    """An expression that is zero just when this one is."""
    e = simplify(e)
    while has_double(e):
        e = e[1][1]
    return e


def has_double(e):
    return not leaf(e) and e[0] == "ISZERO" and not leaf(e[1]) and e[1][0] == "ISZERO"


def uses(e, out):
    """Count the registers that an expression reads."""
    if isinstance(e, int):
        return out
    if e[0] == "r":
        out[e[1]] = out.get(e[1], 0) + 1
    elif not leaf(e):
        for x in e[1:]:
            uses(x, out)
    return out


def has(e, names):
    return not leaf(e) and (e[0] in names or any(has(x, names) for x in e[1:]))


def size(e):
    return 1 if leaf(e) else 1 + sum(map(size, e[1:]))


def replace(e, known):
    if isinstance(e, int):
        return e
    if e[0] == "r":
        return known.get(e[1], e)
    return e if leaf(e) else (e[0], *(replace(x, known) for x in e[1:]))


def parts(s):
    """A statement's own expressions."""
    kind = s[0]
    if kind == "set":
        return [s[2]]
    if kind in ("do", "stop"):
        return list(s[2:])
    if kind == "call":
        return list(s[2])
    if kind in ("if", "panic"):
        return [s[1]]
    return list(s[1]) if kind == "return" else []


def rebuilt(s, es):
    kind = s[0]
    if kind == "set":
        return ("set", s[1], es[0])
    if kind in ("do", "stop"):
        return (kind, s[1], *es)
    if kind == "call":
        return ("call", s[1], es, s[3])
    if kind == "if":
        return ("if", es[0], s[2], s[3])
    if kind == "panic":
        return ("panic", es[0])
    return ("return", es) if kind == "return" else s


def bodies(s):
    return {"if": s[2:], "block": s[1:], "loop": s[1:]}.get(s[0], ())


def writes(s):
    """The registers that a statement sets, also inside."""
    if s[0] == "set":
        return {s[1]}
    if s[0] == "call":
        return set(s[3])
    return {r for b in bodies(s) for x in b for r in writes(x)}


def walk(body):
    for s in body:
        yield s
        for b in bodies(s):
            yield from walk(b)


def ends(body):
    """Whether nothing gets to the end of this code. A loop repeats until something leaves it."""
    if not body:
        return False
    s = body[-1]
    if s[0] == "if":
        return ends(s[2]) and ends(s[3])
    if s[0] == "block":
        return ends(s[1]) and not exits(s[1])
    return s[0] in ("stop", "panic", "return", "exit", "loop")


def exits(body, depth=0):
    """Whether some statement leaves the block or loop that is `depth` around this body."""
    for s in body:
        if s[0] == "exit" and s[1] == depth:
            return True
        inner = depth + (s[0] in ("block", "loop"))
        if any(exits(b, inner) for b in bodies(s)):
            return True
    return False


def lift(body, by, depth=0):
    """Change the exits that leave this body, for one that is moved."""
    out = []
    for s in body:
        if s[0] == "exit" and s[1] >= depth:
            s = ("exit", s[1] + by)
        elif s[0] == "if":
            s = ("if", s[1], lift(s[2], by, depth), lift(s[3], by, depth))
        elif s[0] in ("block", "loop"):
            s = (s[0], lift(s[1], by, depth + 1))
        out.append(s)
    return out


def tidy(body):
    """Drop blocks that nothing leaves, exits to where the code goes anyway, and dead ends."""
    out = []
    for s in body:
        if s[0] == "if":
            c, then, other = test(s[1]), tidy(s[2]), tidy(s[3])
            before = out[-1] if out else None
            if before and before[0] == "if" and before[2] == then and ends(then) and before[3] == other == []:
                if not has(c, SLOW):
                    # Two reasons for the same end.
                    out[-1] = ("if", simplify(("OR", before[1], c)), then, [])
                    continue
            if isinstance(c, int):
                out += then if c else other
            elif then == other == []:
                continue
            elif not then:
                out.append(("if", simplify(("ISZERO", c)), other, []))
            elif ends(then) and other:
                # The rest of the list isn't nested, so more is known there.
                out.append(("if", c, then, []))
                out += other
            elif ends(other) and then:
                out.append(("if", simplify(("ISZERO", c)), other, []))
                out += then
            else:
                out.append(("if", c, then, other))
        elif s[0] == "block":
            inner = tidy(last_exit(tidy(s[1])))
            if truth(inner):
                out.append(truth(inner))
            elif exits(inner):
                out.append(("block", inner))
            else:
                out += lift(inner, -1)
        elif s[0] == "loop":
            out.append(("loop", tidy(last_exit(tidy(s[1])))))
        else:
            out.append(s)
        if ends(out):
            break
    return out


def arrive(body, known, depth, at, last=True):
    """Put `at(known, depth)` wherever this code gets to the end of the block that is `depth` around it.

    `known` has the registers that hold a number there. `last` says whether the block ends after this code.
    """
    out, known = [], dict(known)
    for i, s in enumerate(body):
        if s == ("exit", depth):
            return out + at(known, depth)
        tail = last and i + 1 == len(body)
        changed = writes(s)
        if s[0] == "if":
            out.append(("if", s[1], *(arrive(b, known, depth, at, tail) for b in s[2:])))
            if tail:
                return out
        elif s[0] in ("block", "loop"):
            inside = {r: n for r, n in known.items() if s[0] == "block" or r not in changed}
            out.append((s[0], arrive(s[1], inside, depth + 1, at, False)))
        else:
            out.append(s)
        if ends([s]):
            return out
        known = {r: n for r, n in known.items() if r not in changed}
        if s[0] == "set" and isinstance(s[2], int):
            known[s[1]] = s[2]
    return out + at(known, depth) if last else out


def sink(body):
    """Put a short end of the code after a block or a branch into each way to it."""
    for i, s in enumerate(body[:-1]):
        rest = body[i + 1 :]
        if s[0] in ("if", "block") and ends(rest) and cost(rest) <= 16 and not ends([s]):
            if s[0] == "block":
                return body[:i] + [("block", arrive(s[1], {}, 0, lambda known, depth: lift(rest, depth + 1)))]
            return body[:i] + [("if", s[1], *(b if ends(b) else b + rest for b in s[2:]))]
    return body


def thread(body):
    """Where a block's end tests a number that the way to it has just set, go on without the test."""
    out, i = [], 0
    body = sink(body)
    while i < len(body):
        s = body[i]
        after = body[i + 1] if i + 1 < len(body) else None
        i += 1
        if s[0] == "block" and after and after[0] == "if" and ends(after[2]) and not after[3]:
            verdicts = []

            def verdict(known):
                c = simplify(replace(after[1], known))
                return bool(c) if isinstance(c, int) else None

            def see(known, depth):
                verdicts.append(verdict(known))
                return []

            def go(known, depth):
                return lift(after[2], depth + 1) if verdict(known) else [("exit", depth)]

            arrive(s[1], {}, 0, see)
            if verdicts.count(True) == 1 and None not in verdicts or True in verdicts and cost(after[2]) <= 12:
                s = ("block", arrive(s[1], {}, 0, go))
                # When every way knows, the test itself goes.
                i += None not in verdicts
        if s[0] == "if":
            s = ("if", s[1], thread(s[2]), thread(s[3]))
        elif s[0] in ("block", "loop"):
            s = (s[0], thread(s[1]))
        out.append(s)
    return out


def truth(body):
    """An assignment that does the same as a block that sets a register to whether something holds."""
    if len(body) != 2 or body[0][0] != "if" or body[1][0] != "set" or body[0][3]:
        return None
    (_, c, then, _), (_, r, no) = body
    if len(then) != 2 or then[0][:2] != ("set", r) or then[1] != ("exit", 0) or {then[0][2], no} != {0, 1}:
        return None
    once = simplify(("ISZERO", c))
    return ("set", r, once if no else simplify(("ISZERO", once)))


def last_exit(body, depth=0):
    """Drop an exit at the end of a block or a loop, which goes there without it."""
    if not body:
        return body
    s = body[-1]
    if s == ("exit", depth):
        return last_exit(body[:-1], depth)
    if s[0] == "if":
        return [*body[:-1], ("if", s[1], last_exit(s[2], depth), last_exit(s[3], depth))]
    return body


def propagate(body, known):
    """Replace registers that hold a number, an address or a copy of another register."""
    out = []

    def forget(gone):
        for r, e in list(known.items()):
            if r in gone or uses(e, {}).keys() & gone:
                del known[r]

    for s in body:
        s = rebuilt(s, [simplify(replace(e, known)) for e in parts(s)])
        kind = s[0]
        if kind == "if":
            left, right = dict(known), dict(known)
            s = ("if", s[1], propagate(s[2], left), propagate(s[3], right))
            forget(writes(s))
            if ends(s[2]) or ends(s[3]):
                known.update({} if ends(s[2]) and ends(s[3]) else right if ends(s[2]) else left)
            else:
                known.update({r: e for r, e in left.items() if right.get(r) == e})
        elif kind in ("block", "loop"):
            if kind == "loop":
                forget(writes(s))
            s = (kind, propagate(s[1], dict(known)))
            forget(writes(s))
        else:
            forget(writes(s))
            simple = kind == "set" and (leaf(s[2]) or s[2][0] in COMPARE and all(map(leaf, s[2][1:])))
            if simple and s[1] not in uses(s[2], {}):
                known[s[1]] = s[2]
        if s[0] == "set" and s[2] == ("r", s[1]):
            continue
        out.append(s)
    return out


def forward(body, single):
    """Move an expression to its register's only use, if nothing between them changes its value."""
    out, waiting = [], {}

    def flush(bad):
        for r in list(waiting):
            if bad(r, waiting[r]):
                out.append(("set", r, waiting.pop(r)))

    for s in body:
        es = parts(s)
        read = {}
        for e in es:
            uses(e, read)
        ready = {r: waiting.pop(r) for r in read if r in waiting}
        if ready:
            s = rebuilt(s, [replace(e, ready) for e in es])
        changed = writes(s)
        acts = s[0] in ("do", "call", "stop", "panic") or any(has(e, ACTS) for e in parts(s))
        nested = bool(bodies(s))
        flush(lambda r, e: nested or r in changed or (acts and has(e, READS)) or any(x in changed for x in uses(e, {})))
        if nested:
            s = (
                ("if", s[1], forward(s[2], single), forward(s[3], single))
                if s[0] == "if"
                else (s[0], forward(s[1], single))
            )
        if s[0] == "set" and s[1] in single and not has(s[2], ACTS):
            waiting[s[1]] = s[2]
        else:
            if ends([s]):
                flush(lambda r, e: True)
            out.append(s)
    flush(lambda r, e: True)
    return out


def sweep(body, live, targets):
    """Drop assignments that nothing reads. `live` is what the code after this body reads."""
    out = []
    live = set(live)
    for s in reversed(body):
        kind = s[0]
        if kind == "exit":
            live = set(targets[-1 - s[1]])
        elif kind in ("stop", "panic", "return"):
            live = set()
        elif kind == "set" and s[1] not in live and not has(s[2], ACTS):
            continue
        if kind == "if":
            then, a = sweep(s[2], live, targets)
            other, b = sweep(s[3], live, targets)
            s, live = ("if", s[1], then, other), a | b
        elif kind == "block":
            inner, live = sweep(s[1], live, [*targets, live])
            s = ("block", inner)
        elif kind == "loop":
            top = set()
            while True:
                inner, more = sweep(s[1], top, [*targets, top])
                if more <= top:
                    break
                top = top | more
            s, live = ("loop", inner), top
        else:
            live -= writes(s) if kind in ("set", "call") else set()
        for e in parts(s):
            live |= uses(e, {}).keys()
        out.append(s)
    return out[::-1], live


def bounds(f):
    """A bound on each register, over everything that the function puts there."""
    found = {}
    for s in walk(f.body):
        if s[0] == "set":
            found.setdefault(s[1], []).append(s[2])
        elif s[0] == "call":
            for r in s[3]:
                found.setdefault(r, []).append(None)
    for r in f.params:
        found.setdefault(r, []).append(None)
    limits, open_ = {}, set()

    def limit(r):
        if r not in limits:
            if r in open_ or None in found.get(r, [None]):
                return ALL
            open_.add(r)
            for e in found[r]:
                for x in uses(e, {}):
                    limit(x)
            open_.remove(r)
            limits[r] = max(most(e, limits) for e in found[r])
        return limits[r]

    for r in found:
        limit(r)
    return limits


def narrow(f):
    """Drop masks and tests that a bound makes needless."""
    limits = bounds(f)

    def fix(e):
        if leaf(e):
            return e
        e = (e[0], *map(fix, e[1:]))
        if e[0] == "GT" and isinstance(e[2], int) and most(e[1], limits) <= e[2]:
            return 0
        if e[0] == "LT" and isinstance(e[2], int) and most(e[1], limits) < e[2]:
            return 1
        if e[0] == "AND" and isinstance(e[1], int) and (e[1] + 1) & e[1] == 0 and most(e[2], limits) <= e[1]:
            return e[2]
        return e

    f.body = mapped(f.body, fix)


def measured(f):
    """Give the length of each string that is made with a fixed one."""
    known, sets = {}, {}
    for s in walk(f.body):
        for r in writes(s) if s[0] in ("set", "call") else ():
            sets[r] = sets.get(r, 0) + 1
        if s[0] == "set" and s[2] == ("FREE",):
            known[s[1]] = None
        elif s[0] == "do" and s[1] == "MSTORE" and isinstance(s[2], tuple) and s[2][0] == "r" and s[2][1] in known:
            known[s[2][1]] = s[3]
    known = {r: n for r, n in known.items() if isinstance(n, int) and sets[r] == 1}

    def fix(e):
        if leaf(e):
            return e
        if e[0] == "LEN" and not isinstance(e[1], int) and e[1][0] == "r" and e[1][1] in known:
            return known[e[1][1]]
        return (e[0], *map(fix, e[1:]))

    if known:
        f.body = mapped(f.body, fix)


def promote(f):
    """Turn memory of the function's own into registers, where only loads and stores name its address."""
    f.body = mapped(f.body, simplify)
    rooms = sorted(r for r in f.rooms if r[1])
    starts = [at for at, _ in rooms]

    def room(n):
        at, size = rooms[bisect_right(starts, n) - 1]
        require(at <= n < at + size, f"{f.name}: an address outside of its memory")
        return at

    kept = set()

    def look(e):
        if isinstance(e, int) or e[0] == "r":
            return
        if e[0] == "frame":
            kept.add(room(e[1]))
        elif not (e[0] == "MLOAD" and not isinstance(e[1], int) and e[1][0] == "frame") and not leaf(e):
            for x in e[1:]:
                look(x)

    for s in walk(f.body):
        es = parts(s)
        for e in es[1:] if own_store(s) else es:
            look(e)
    words = {}

    def register(n):
        if n not in words:
            (words[n],) = f.fresh()
        return words[n]

    def fix(e):
        if leaf(e):
            return e
        if e[0] == "MLOAD" and not isinstance(e[1], int) and e[1][0] == "frame" and room(e[1][1]) not in kept:
            return ("r", register(e[1][1]))
        return (e[0], *map(fix, e[1:]))

    f.body = mapped(f.body, fix, lambda s: own_store(s) and room(s[2][1]) not in kept and register)
    f.rooms = [r for r in rooms if r[0] in kept]


def own_store(s):
    return s[0] == "do" and s[1] == "MSTORE" and not isinstance(s[2], int) and s[2][0] == "frame"


def pack(f):
    """Close the gaps in the function's memory."""
    places, at = {}, 0
    for start, size in f.rooms:
        places[start] = at
        at += size
    starts = [start for start, _ in f.rooms]

    def fix(e):
        if isinstance(e, int) or e[0] != "frame":
            return e if leaf(e) else (e[0], *map(fix, e[1:]))
        start = starts[bisect_right(starts, e[1]) - 1]
        return ("frame", e[1] - start + places[start])

    f.body = mapped(f.body, fix)
    f.rooms = [(places[start], size) for start, size in f.rooms]
    f.words = at // 32


def polish(f):
    for _ in range(12):
        before = f.body
        promote(f)
        measured(f)
        narrow(f)
        f.body = propagate(tidy(thread(tidy(f.body))), {})
        f.body, _ = sweep(tidy(f.body), set(), [])
        counts, sets = {}, {}
        for s in walk(f.body):
            for e in parts(s):
                uses(e, counts)
            for r in {s[1]} if s[0] == "set" else set(s[3]) if s[0] == "call" else ():
                sets[r] = sets.get(r, 0) + 1
        f.body = forward(f.body, {r for r, n in counts.items() if n == 1 and sets.get(r) == 1 and r not in f.params})
        if f.body == before:
            break
    return f


def mapped(body, fix, store=lambda s: None):
    """Change every expression. `store` may give the function that finds a register for a store's address."""
    out = []
    for s in body:
        s = rebuilt(s, [fix(e) for e in parts(s)])
        register = store(s)
        if register:
            s = ("set", register(s[2][1]), s[3])
        elif s[0] == "if":
            s = ("if", s[1], mapped(s[2], fix, store), mapped(s[3], fix, store))
        elif s[0] in ("block", "loop"):
            s = (s[0], mapped(s[1], fix, store))
        out.append(s)
    return out


def cost(body):
    return sum(1 + sum(map(size, parts(s))) for s in walk(body))


def renamed(body, move, shift):
    def fix(e):
        if isinstance(e, int):
            return e
        if e[0] == "r":
            return ("r", move + e[1])
        if e[0] == "frame":
            return ("frame", e[1] + shift)
        return e if leaf(e) else (e[0], *map(fix, e[1:]))

    out = []
    for s in body:
        s = rebuilt(s, [fix(e) for e in parts(s)])
        if s[0] == "set":
            s = ("set", move + s[1], s[2])
        elif s[0] == "call":
            s = (*s[:3], [move + r for r in s[3]])
        elif s[0] == "if":
            s = ("if", s[1], renamed(s[2], move, shift), renamed(s[3], move, shift))
        elif s[0] in ("block", "loop"):
            s = (s[0], renamed(s[1], move, shift))
        out.append(s)
    return out


def returned(body, targets, depth=0):
    """Turn returns into assignments and exits from the block around the body."""
    out = []
    for s in body:
        if s[0] == "return":
            out += [("set", r, e) for r, e in zip(targets, s[1])]
            s = ("exit", depth)
        elif s[0] == "if":
            s = ("if", s[1], returned(s[2], targets, depth), returned(s[3], targets, depth))
        elif s[0] in ("block", "loop"):
            s = (s[0], returned(s[1], targets, depth + 1))
        out.append(s)
    return out


def inline(f, chosen):
    """Put the bodies of the chosen functions where `f` calls them."""

    def go(body):
        out = []
        for s in body:
            if s[0] == "call" and s[1] in chosen:
                g = chosen[s[1]]
                move, shift = f.registers, 32 * f.words
                f.registers += g.registers
                f.words += g.words
                f.rooms += [(at + shift, size) for at, size in g.rooms]
                out += [("set", move + r, e) for r, e in zip(g.params, s[2])]
                results = f.fresh(g.results)
                inner = returned(renamed(g.body, move, shift), results)
                out.append(("block", inner))
                out += [("set", r, ("r", x)) for r, x in zip(s[3], results)]
            elif s[0] == "if":
                out.append(("if", s[1], go(s[2]), go(s[3])))
            elif s[0] in ("block", "loop"):
                out.append((s[0], go(s[1])))
            else:
                out.append(s)
        return out

    f.body = go(f.body)


def calls(f):
    found = {}
    for s in walk(f.body):
        if s[0] == "call":
            found[s[1]] = found.get(s[1], 0) + 1
    return found


def order(functions, entry):
    """What the entry reaches, each function after those that it calls."""
    out, seen = [], set()

    def visit(name):
        if name not in seen:
            seen.add(name)
            for g in calls(functions[name]):
                visit(g)
            out.append(name)

    visit(entry)
    return out


def through_memory(functions, most=9):
    """Pass many arguments or results at once in the caller's memory, since the stack's instructions don't reach far."""
    wide = {name for name, f in functions.items() if f.results > most}
    long = {name for name, f in functions.items() if len(f.params) > most + 3}

    def at(pointer, i):
        return ("frame", pointer[1] + 32 * i) if pointer[0] == "frame" else ("ADD", 32 * i, pointer) if i else pointer

    def store(pointer, words):
        return [("do", "MSTORE", at(pointer, i), w) for i, w in enumerate(words)]

    def fix(f, body, target):
        out = []
        for s in body:
            if s[0] == "return" and target:
                out += [*store(target, s[1]), ("return", [])]
            elif s[0] == "call" and s[1] in wide | long:
                _, name, arguments, results = s
                before, after = [], []
                if name in long:
                    room = f.room(len(arguments))
                    before, arguments = store(room, arguments), [room]
                if name in wide:
                    room = f.room(len(results))
                    after, results = [("set", r, ("MLOAD", at(room, i))) for i, r in enumerate(results)], []
                    arguments = [*arguments, room]
                out += [*before, ("call", name, arguments, results), *after]
            elif s[0] == "if":
                out.append(("if", s[1], fix(f, s[2], target), fix(f, s[3], target)))
            elif s[0] in ("block", "loop"):
                out.append((s[0], fix(f, s[1], target)))
            else:
                out.append(s)
        return out

    for name, f in functions.items():
        first, target, params = [], None, f.params
        if name in long:
            (given,) = f.fresh()
            first, params = [("set", r, ("MLOAD", at(("r", given), i))) for i, r in enumerate(params)], [given]
        if name in wide:
            (to,) = f.fresh()
            target, params, f.results = ("r", to), [*params, to], 0
        f.body = first + fix(f, f.body, target)
        f.params = params


def improve(functions, entry, small=14):
    """Inline what is small or is called once, and polish every function."""
    functions = {name: copy.deepcopy(f) for name, f in functions.items()}
    for name in order(functions, entry):
        f = functions[name]
        for _ in range(8):
            inline(f, {g: functions[g] for g in calls(f) if cost(functions[g].body) <= small})
            polish(f)
            if not any(cost(functions[g].body) <= small for g in calls(f)):
                break
    while True:
        names = order(functions, entry)
        counts = {}
        for name in names:
            for g, n in calls(functions[name]).items():
                counts[g] = counts.get(g, 0) + n
        once = {g for g, n in counts.items() if n == 1}
        if not once:
            functions = {name: functions[name] for name in names}
            through_memory(functions)
            for f in functions.values():
                polish(f)
                pack(f)
            return functions
        for name in names:
            f = functions[name]
            inline(f, {g: functions[g] for g in calls(f) if g in once})
            polish(f)
