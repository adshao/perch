# SPDX-License-Identifier: Apache-2.0
"""Find where to cut the runs of a contract, so that each leg between two cuts is a small tree.

`src/Legs.antt` proves of every run what is checked of each leg, wherever the cuts are. So nothing here has to be right:
with a wrong post a leg doesn't fit it, and the check says so.

Each function has cuts of its own. Where one is cut, another that shares this code may hold what it must not forget.
"""

import collections
import itertools
import os
import subprocess
import sys
from pathlib import Path

import explain
from certify import project, spans

M = 2**256
# So many ways through a leg, at most, as far as this file can count them. Past that one more cut is made.
WAYS = 48
# So many blocks a leg has at most.
FUEL = 400
# So many legs are followed by one run of AnTT.
TOGETHER = 16
# So many places with different words, at most. A function that calls itself goes past it.
PLACES = 20_000
# What else a post may say, if it is so whenever a run comes there: where the free memory of Solidity begins.
CLAIMS = [
    ("duo 16 (reply 0 64) (num 128)", 0),
    (f"duo 17 (reply 0 64) (num {2**64 - 1})", 0),
    explain.LONG_ENOUGH,
    ("uno 21 (atom 3)", 0),
]
# Calls that are to no function, and those too short to say to which, or without any bytes.
OTHERS, SHORT = "others", "short"
SELECTOR = "duo 28 (num 224) (input (num 0))"
SOURCE = """from contract use table
from lifter.Kept use any_to, calls_to, facts_of, no_bytes, to_others, too_short
from lifter.Legs use Kept, Post
from lifter.Places use Facts
from lifter.Scout use Found, scout_first, scout_from
from lifter.Terms use atom, duo, got, input, num, recalled, reply, uno
from Prim.Native.Nat use ℕ
from std.List use List, [], ◌∷◌
from std.Option use none, some

{cuts}
found : List (List Found)
found = {legs}[]
"""

# How many words an instruction takes, and how many it gives.
TAKES = {n: (2, 1) for n in (*range(1, 8), 10, 11, *range(16, 30), 32)} | {n: (1, 1) for n in (21, 25, 30, 49, 53, 59, 63, 64, 73, 81, 84, 92)}
TAKES |= {n: (0, 1) for n in (48, 50, 51, 52, 54, 56, 58, 61, *range(65, 73), 74, 89, 90)} | {8: (3, 1), 9: (3, 1)}
TAKES |= {82: (2, 0), 83: (2, 0), 85: (2, 0), 93: (2, 0), 55: (3, 0), 57: (3, 0), 62: (3, 0), 94: (3, 0), 60: (4, 0)}
TAKES |= {160 + n: (2 + n, 0) for n in range(5)} | {240: (3, 1), 241: (7, 1), 242: (7, 1), 244: (6, 1), 245: (4, 1), 250: (6, 1)}
FINAL = {0, 243, 253, 254, 255}
SUMS = {
    1: lambda a, b: a + b, 10: lambda a, b: pow(a, b, M), 2: lambda a, b: a * b, 3: lambda a, b: a - b, 4: lambda a, b: a // b if b else 0,
    16: lambda a, b: a < b, 17: lambda a, b: a > b, 20: lambda a, b: a == b, 22: lambda a, b: a & b, 23: lambda a, b: a | b,
    27: lambda a, b: b << a if a < 256 else 0, 28: lambda a, b: b >> a if a < 256 else 0,
}  # fmt: skip
FIRST_WORD, SIZE = "first word", "size"


class Deep(Exception):
    """There are too many places."""


class Graph:
    """Where calls to one function may go, or those in OTHERS or SHORT: from each place to others. A place is a block with the
    words on the stack that may be places to come back to."""

    def __init__(self, table, lands, calls, old=False):
        self.table, self.lands, self.short, self.old = table, lands, calls == SHORT, old
        # No function has this number.
        self.selector = calls if isinstance(calls, int) else 2**32
        self.after = {}
        # Instructions that the model doesn't have, each with its place in the code.
        self.strange = set()
        self.root = (0, ())

    def fill(self):
        todo = [self.root]
        while todo:
            at = todo.pop()
            if at not in self.after:
                # Two ways to the same place stay two, since a tree has both.
                self.after[at] = list(self.block(*at))
                todo += self.after[at]
                if len(self.after) > PLACES:
                    raise Deep
        return self

    def place(self, label, stack):
        return label, tuple(x if x is not None and (x in self.lands or x == self.selector) else None for x in stack)

    def value(self, op, args):
        if op == 53:
            return FIRST_WORD if args[0] == 0 else None
        if op == 54:
            return SIZE
        if self.old and SIZE in args:
            return int(self.short) if op == 21 else int(args[1] > 0) if op == 16 and self.short and isinstance(args[1], int) else None
        if op == 16 and args[0] == SIZE and isinstance(args[1], int) and (args[1] >= 4 if self.short else args[1] <= 4):
            return int(self.short)
        if args and FIRST_WORD in args:
            return self.selector if (op, *args) in ((28, 224, FIRST_WORD), (4, FIRST_WORD, 2**224)) else None
        if any(not isinstance(x, int) for x in args):
            return None
        if op == 21:
            return int(args[0] == 0)
        return int(SUMS[op](*args)) % M if op in SUMS else None

    def block(self, label, stack):
        b, at, stack = self.table.get(label), label, list(stack[::-1])
        for i in b.code if b else ():
            kind = i[0]
            if kind == "push":
                stack.append(i[2])
            elif kind == "dup":
                if len(stack) <= i[1]:
                    return
                stack.append(stack[-1 - i[1]])
            elif kind == "swap":
                if len(stack) < i[1] + 2:
                    return
                stack[-1], stack[-2 - i[1]] = stack[-2 - i[1]], stack[-1]
            elif kind == "pop":
                if not stack:
                    return
                stack.pop()
            elif kind == "counter":
                stack.append(at)
            elif kind in ("jump", "jumpi"):
                if len(stack) < 1 + (kind == "jumpi"):
                    return
                to, test = stack.pop(), stack.pop() if kind == "jumpi" else 1
                # Old contracts give up by a jump to 0, where nothing may land.
                if test != 0 and to in self.lands:
                    yield self.place(to, stack[::-1])
                if isinstance(test, int) and test:
                    return
            elif kind == "op":
                if i[1] not in FINAL and i[1] not in TAKES:
                    self.strange.add((at, i[1]))
                if i[1] in FINAL or i[1] not in TAKES:
                    return
                takes, gives = TAKES[i[1]]
                if len(stack) < takes:
                    return
                args = [stack.pop() for _ in range(takes)]
                stack += [self.value(i[1], args)] * gives
            at += 1 + (i[1] if kind == "push" else 0)
        if at in self.table:
            yield self.place(at, stack[::-1])

    def turns(self):
        """The blocks where a loop begins, and all places so that each comes before those it goes to, but for loops."""
        cuts, state, order = set(), {}, []
        todo = [(self.root, iter(self.after[self.root]))]
        state[self.root] = 1
        while todo:
            at, rest = todo[-1]
            for to in rest:
                if to not in state:
                    state[to] = 1
                    todo.append((to, iter(self.after[to])))
                    break
                if state[to] == 1:
                    cuts.add(to[0])
            else:
                state[at] = 2
                order.append(at)
                todo.pop()
        return cuts, order[::-1]


def sizes(graph, cuts, order, block=0):
    """How many ways the tree from each place has up to the next cuts, or how many blocks with block=1."""
    size = {}
    for at in reversed(order):
        size[at] = max(1, block + sum(1 if to[0] in cuts else size[to] for to in graph.after[at]))
    return size


def alone(order):
    """The blocks that a run comes to in one way only, as far as the addresses to come back to say. A post elsewhere, such as
    in what is called to add two numbers, has to forget what is in hand there."""
    count = collections.Counter(label for label, _ in order)
    return {label for label, n in count.items() if n == 1}


def best_cut(graph, cuts, order, size, start, single, avoid=()):
    """Where to cut the leg from `start`, so that the larger of the two that it gives is small. None if no cut helps. It is
    one of the blocks in `single`, if that isn't much worse, and none of those in `avoid`."""
    coming = dict.fromkeys(order, 0)
    coming[start] = 1
    for at in order[order.index(start) :]:
        if coming[at] and (at == start or at[0] not in cuts):
            for to in graph.after[at]:
                coming[to] += coming[at]
    meets = {}
    for at in order:
        if coming[at] and at != start and at[0] not in cuts and at[0] not in avoid:
            a, b, c = meets.get(at[0], (0, 0, 0))
            meets[at[0]] = a + coming[at], b + coming[at] * size[at], max(c, size[at])
    # With one more cut: what is left of this leg, and the new one.
    left = {label: max(size[start] - b + a, c) for label, (a, b, c) in meets.items()}
    best = min(left, key=lambda label: (left[label], label), default=None)
    if best is None or left[best] >= size[start]:
        return None
    good = min(single & left.keys(), key=lambda label: (left[label], label), default=best)
    return good if left[good] <= max(WAYS, 4 * left[best]) and left[good] < size[start] else best


def more_cuts(graph, cuts, order, avoid=()):
    """Cut where many ways meet and part again, until each leg has few or no cut makes it smaller."""
    stuck, single = set(), alone(order)
    while True:
        ways = sizes(graph, cuts, order)
        wide = [at for at in order if (at == graph.root or at[0] in cuts) and ways[at] > WAYS and at not in stuck]
        if not wide:
            return
        most = max(wide, key=ways.__getitem__)
        best = best_cut(graph, cuts, order, ways, most, single, avoid)
        if best is None:
            stuck.add(most)
        else:
            cuts.add(best)


def looks_for_any(code):
    """Whether the contract only looks whether a call has any bytes, before it looks which function that is to."""
    first = spans(code)[0].code
    return any(a[:2] == ("op", 54) and b[:2] == ("op", 21) for a, b in zip(first, first[1:]))


def cuts_of(code, calls, old=False):
    """For each of these calls where to cut their runs, those that go to too many places, and the graph and order of the others."""
    table = {b.at: b for b in spans(code)}
    lands = {at for at in table if at}
    cuts, graphs, deep = {}, {}, []
    for name in calls:
        try:
            g = Graph(table, lands, name, old).fill()
        except Deep:
            deep.append(name)
            continue
        cuts[name], order = g.turns()
        graphs[name] = g, order
        more_cuts(g, cuts[name], order)
    return cuts, deep, graphs


def written(items):
    return "".join(f"{x} ∷ " for x in items)


def facts(known):
    return f"({written(f'({e}, {n})' for e, n in known)}[])"


def term(x):
    """A short term of `Terms.antt`, as `explain.Reader` gives it, or a number."""
    if isinstance(x, int):
        return f"num {x}"
    return " ".join(str(a) if isinstance(a, int) else a if i == 0 else f"({term(a)})" for i, a in enumerate(x))


def post(label, stack, claims, kept=()):
    words = written("none" if x is None else f"(some ({term(x)}))" for x in stack)
    return f"(record {{ label = {label}; stack = {words}[]; claims = {facts(claims)}; kept = {keeps(kept)} }})"


def keeps(kept):
    """What memory has at some places: how many bytes, from what word and number on, and the word that they are."""
    return f"({written(f'(record {{ size = {size}; base = {base}; off = {off}; word = {term(x)} }})' for (size, base, off), x in kept)}[])"


def compute(certificate, folder, source, name, **mounts):
    """A normal form, or None if that takes too many steps.

    AnTT keeps what it has read of the contract in a folder next to the certificate, for the next leg. That is only for
    this search: what is proved in the end is checked with `--no-cache`."""
    (folder / "src").mkdir(parents=True, exist_ok=True)
    (folder / "src/Lib.antt").write_text(source)
    project(folder, "leg", contract=certificate, **mounts)
    command = [explain.TOOLS / "antt", "nf", "--whole", "--step-limit", str(explain.STEPS), "src/Lib.antt", name]
    kept = os.environ | {"ANTT_CACHE_DIR": str(Path(certificate).resolve() / "cache")}
    try:
        p = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=explain.SECONDS, env=kept)
    except subprocess.TimeoutExpired:
        # Only the number of steps should decide, as that is the same on every machine.
        print(f"A step took more than {explain.SECONDS} seconds and was given up. On a less busy machine this may say more.", file=sys.stderr)
        return None
    if p.returncode:
        if "ResourceLimit" in p.stdout + p.stderr:
            return None
        raise ValueError((p.stdout + p.stderr)[-3000:])
    return explain.Reader(p.stdout).whole()


def together(pool, legs, run):
    """What `run` gives for each leg, or None. AnTT reads the whole contract each time, so it is given some legs at once. If
    that is too much, each goes by itself."""
    parts = [legs[i : i + TOGETHER] for i in range(0, len(legs), TOGETHER)]
    said = {}
    for part, found in zip(parts, pool.map(run, parts)):
        said |= dict(zip(part, found or [None] * len(part)))
    alone = [leg for part in parts if len(part) > 1 for leg in part if said[leg] is None]
    return said | {leg: found and found[0] for leg, found in zip(alone, pool.map(lambda leg: run([leg]), alone))}


class Legs:
    """The legs of a contract, from the first ones and from each post that they come to. A first one is ("call", name), where
    the name is the selector of one of these functions, or with `rest` also OTHERS or SHORT. If there are no functions, all
    calls are OTHERS then. The others are the label of the post, the numbers on its stack that may be places, and the name.
    `known` has more facts about the calls to some of the functions, such as what a word of the input is. The posts say these
    too. Calls to those in `but` aren't followed. `more` has what else is worth asking whether a post may say it, and `memory`
    places in memory of which it may say what is there, each as how many bytes and from what word and number on. In the posts
    of these functions words also say how far they are behind where free memory begins."""

    def __init__(self, certificate, folder, code, functions, pool, fuel=FUEL, rest=False, known=None, but=(), more=None, memory=None):
        self.more, self.memory = more or {}, memory or {}
        self.known = known or {}
        self.certificate, self.folder, self.pool, self.fuel = certificate, folder, pool, fuel
        self.functions = functions
        self.lands = {b.at for b in spans(code) if b.at}
        self.rest = [] if not rest else [OTHERS, SHORT] if functions else [OTHERS]
        names = [*(n for n in functions if n not in but), *self.rest]
        self.old = looks_for_any(code)
        self.cuts, self.deep, self.graphs = cuts_of(code, names, self.old)
        self.posts, self.found, self.number = {}, {}, itertools.count()
        self.avoid, self.varies = collections.defaultdict(set), collections.defaultdict(set)
        self.apart, self.came, self.extra = collections.defaultdict(set), {}, collections.defaultdict(set)
        self.settle([("call", n) for n in names if n not in self.deep])

    def again(self, avoid):
        """Cut the runs of some calls anew, but for loops at none of the places that this names for each."""
        for name, labels in avoid.items():
            self.avoid[name] |= labels
            g, order = self.graphs[name]
            self.cuts[name] = g.turns()[0]
            self.cuts[name] |= self.extra[name] - self.avoid[name]
            more_cuts(g, self.cuts[name], order, self.avoid[name])
        self.settle(self.anew(set(avoid)))

    def ways_of(self, leg):
        """Which words here only say which of two ways a run came, as 0 or 1: that all went well, or that it didn't."""
        return {i for i, xs in enumerate(self.came.get(leg, ())) if xs == {0, 1}}

    def tell_apart(self, posts):
        """Have two posts instead of each of these, one for each way that a run came."""
        for leg in posts:
            self.apart[leg[-1], leg[0]] |= self.ways_of(leg)
        self.settle(self.anew({leg[-1] for leg in posts}))

    def anew(self, names):
        """Forget what was found of these calls."""
        self.came = {leg: x for leg, x in self.came.items() if leg[-1] not in names}
        self.posts = {leg: x for leg, x in self.posts.items() if leg[-1] not in names}
        self.found = {leg: x for leg, x in self.found.items() if leg[-1] not in names}
        return [("call", name) for name in names]

    def settle(self, todo):
        """Follows these. A word that a loop changes is a number the first time round, and then nothing says how it compares with
        others. So where memory matters, once it is known which words change, all is followed again without these numbers. The
        same goes for a word that is so far behind where free memory begins. And if a leg had to be cut, what was lost on the way
        that it went before may not be lost any more."""
        while todo:
            before, extra = {leg: len(x) for leg, x in self.varies.items()}, {name: len(x) for name, x in self.extra.items()}
            self.follow_all(todo)
            todo = self.anew(
                {leg[-1] for leg, x in self.varies.items() if leg[-1] in self.memory and len(x) > before.get(leg, 0)}
                | {name for name, x in self.extra.items() if len(x) > extra.get(name, 0)}
            )

    def follow_all(self, todo):
        while todo:
            changed, long = {}, []
            for leg, found in together(self.pool, todo, self.follow).items():
                self.found[leg] = found
                if found is None:
                    long.append(leg)
                for x in found or ():
                    if x[0] == "left":
                        self.arrive(leg[-1], x, changed)
            changed |= dict.fromkeys(self.shorten(long))
            todo = list(changed)

    def calls(self, name):
        """These calls as `Calls` in `Kept.antt` has them."""
        return {OTHERS: f"(to_others ({written(self.functions)}[]))", SHORT: "no_bytes" if self.old else "too_short"}.get(name, f"({'any_to' if self.old else 'calls_to'} {name})")

    def starts(self, leg):
        """The places in the graph of these calls where this leg begins."""
        g, order = self.graphs[leg[-1]]
        return [g.root] if leg[0] == "call" else [x for x in order if x[0] == leg[0]]

    def shorten(self, long):
        """One more cut in each leg that was too much. A word read from storage may be any of those written before, if their
        hashes are the same, and a graph doesn't show these ways. Gives the legs that have to be followed again."""
        new = collections.defaultdict(set)
        for leg in long:
            if starts := self.starts(leg):
                (g, order), cuts = self.graphs[leg[-1]], self.cuts[leg[-1]]
                blocks = sizes(g, cuts, order, 1)
                best = best_cut(g, cuts, order, blocks, max(starts, key=blocks.__getitem__), alone(order), self.avoid[leg[-1]])
                if best is not None:
                    new[leg[-1]].add(best)
        # A leg that is in no graph may go anywhere.
        again = [leg for leg in self.found if leg[-1] in new and (not (some := self.starts(leg)) or any(self.meets(leg[-1], at, new[leg[-1]]) for at in some))]
        for name, labels in new.items():
            self.cuts[name] |= labels
            self.extra[name] |= labels
        return again

    def meets(self, name, start, labels):
        """Whether the leg from there comes to one of these labels."""
        graph = self.graphs[name][0]
        seen, todo = set(), list(graph.after[start])
        while todo:
            at = todo.pop()
            if at[0] in labels:
                return True
            if at not in seen and at[0] not in self.cuts[name]:
                seen.add(at)
                todo += graph.after[at]
        return False

    def follow(self, legs):
        """How each of these legs ends, or None if that is too much."""
        folder = self.folder / f"{next(self.number)}"
        names = list(dict.fromkeys(leg[-1] for leg in legs))
        cuts = "".join(
            f"cuts{i} : List ℕ\ncuts{i} = {written(sorted(self.cuts[name]))}[]\nclaims{i} : Facts\nclaims{i} = {facts(self.claims(name))}\n"
            f"kept{i} : List Kept\nkept{i} = {keeps((place, 0) for place in self.memory.get(name, []))}\n"
            for i, name in enumerate(names)
        )
        source = SOURCE.format(cuts=cuts, legs=written(f"({self.leg(x, names.index(x[-1]))})" for x in legs))
        return compute(self.certificate, folder, source, "found")

    def leg(self, leg, i):
        if leg[0] == "call":
            return f"scout_first cuts{i} table {self.fuel} claims{i} kept{i} {self.facts(leg[-1])}"
        return f"scout_from cuts{i} table {self.fuel} claims{i} kept{i} {self.post(leg)}"

    def post(self, leg):
        stack, holds, words = self.posts[leg]
        # What is kept at a place of which nothing is known may be anywhere, so nothing else could be read from memory then.
        told = [c[0] for c, h in zip(self.claims(leg[-1]), holds) if h]
        said = {f"got {i}" for i, x in enumerate(stack, 2) if x is not None}
        kept = [(place, x) for place, x in zip(self.memory.get(leg[-1], []), words) if x is not None and place[1] not in said
                and any(c.startswith(f"duo 16 ({place[1]}) (num ") for c in told)]
        return post(leg[0], stack, [c for c, h in zip(self.claims(leg[-1]), holds) if h], kept)

    def claims(self, name):
        """What a post of these calls may say."""
        return CLAIMS + self.known.get(name, []) + self.more.get(name, [])

    def facts(self, name):
        """What is known when such a call begins."""
        return f"({written(f'({e}, {n})' for e, n in self.known.get(name, []))}facts_of {self.calls(name)})"

    def key(self, name, x):
        """The leg that goes on where one of these calls comes to a post."""
        label, stack = x[1:3]
        apart = self.apart.get((name, label), ())
        return label, tuple(n if (n := one(s)) in self.lands or i in apart else None for i, s in enumerate(stack)), name

    def arrive(self, name, x, changed):
        key, stack, holds, words = self.key(name, x), [one(s) for s in x[2]], [h == "true" for h in x[3]], [one(s) for s in x[4]]
        old = self.posts.get(key)
        for xs, n in zip(self.came.setdefault(key, [set() for _ in stack]), stack):
            xs.add(n if n in (0, 1) else None)
        stack = [None if i in self.varies[key] else a for i, a in enumerate(stack)]
        if old:
            self.varies[key] |= {i for i, (a, b) in enumerate(zip(old[0], stack)) if a is not None and b is not None and a != b}
            stack = [a if a == b else None for a, b in zip(old[0], stack)]
            holds = [a and b for a, b in zip(old[1], holds)]
            words = [a if a == b else None for a, b in zip(old[2], words)]
        if (stack, holds, words) != old:
            self.posts[key] = stack, holds, words
            changed[key] = True

    def of(self, name):
        """All legs of these calls."""
        return {leg: ways for leg, ways in self.found.items() if leg[-1] == name}

    def posts_of(self, name):
        """Their posts, in the order in which a proof has them."""
        return [leg for leg in self.posts if leg[-1] == name]


def one(s):
    """What there is, if there is something, with a number as such."""
    if not isinstance(s, tuple):
        return None
    return s[1][1] if isinstance(s[1], tuple) and s[1][0] == "num" else s[1]


class Asked:
    """What AnTT finds for each leg, as long as it doesn't take too long. The questions may also be about these libraries."""

    def __init__(self, found, folder, pool, **mounts):
        self.found, self.folder, self.pool, self.mounts = found, folder, pool, mounts
        self.number = itertools.count()

    def ask(self, head, source, one, only=(), legs=None, before=lambda name, i: ""):
        """`source` writes the question from all legs, and `one` that about a leg from the names of its posts and its tree.
        With `only`, these calls are asked about, and with `legs`, only these of their legs. `before` writes what goes with the
        posts of some calls."""

        def some(chosen):
            names = list(dict.fromkeys(leg[-1] for leg in chosen))
            posts = "".join(f"posts{i} : List Post\nposts{i} = {written(map(self.found.post, self.found.posts_of(name)))}[]\n" + before(name, i) for i, name in enumerate(names))
            questions = written(one(leg, f"posts{i}", self.tree(leg, f"posts{i}")) for leg in chosen for i in [names.index(leg[-1])])
            return compute(self.found.certificate, self.folder / str(next(self.number)), head + posts + source(questions), "found", **self.mounts)

        known = [leg for leg, ways in self.found.found.items() if (not only or leg[-1] in only) and (legs is None or leg in legs) and ways is not None and not any(x[0] == "stuck" for x in ways)]
        return together(self.pool, known, some)

    def tree(self, leg, posts):
        if leg[0] == "call":
            return f"(first_leg {posts} table {self.found.fuel} {self.found.facts(leg[-1])})"
        return f"(leg_from {posts} table {self.found.fuel} {self.found.post(leg)})"


def by_calls(found, open_, posts, rule, goal):
    """The parts of a proof about every call but those to the functions in `open_`: what goes before it, a lemma for each kind
    of calls, and how they make up the whole. `posts` writes what a rule says about posts, `rule` is how it is applied, and
    `goal` what comes out."""
    names = [n for n in (*found.functions, *found.rest) if n not in open_]
    # Calls that name no function are left out by saying so of the call.
    some = {OTHERS: ("named", "(To_none (names_of functions) C → ⊥)"), SHORT: ("long", f"(Among {found.calls(SHORT)} C → ⊥)")}
    left = [some[n] for n in found.rest if n in open_]
    by = {n: f"(λ h. absurd ({some[n][0]} h))" if n in open_ else f"by{names.index(n)}" for n in found.rest}
    # Without functions the first is about every call.
    by.setdefault(SHORT, f"(λ _. {by[OTHERS]} tt)")
    at = {name: i for i, name in enumerate(names)}
    before = "".join(
        f"\n-- Calls {('to no function' if found.functions else 'of any kind') if name == OTHERS else ('without any bytes' if found.old else 'too short to name one') if name == SHORT else f'to {name:#010x}'}.\n"
        f"abbrev posts{i} : List Post\nposts{i} = {written(map(found.post, found.posts_of(name)))}[]\n" + posts(name, i)
        for name, i in at.items()
    )  # fmt: skip
    lemmas = "".join(
        f"  by{i} : Among {found.calls(name)} C → (m : ℕ) → (o : Ending Rest) → run (evm O C) code m (at 0 [] (begun O C c)) ≡ ended o → {goal}\n"
        f"  unfolding {UNFOLD}\n  by{i} = {rule(name, i)}\n"
        for name, i in at.items()
    )  # fmt: skip
    each = "tt"
    for n in reversed(found.functions):
        each = each if n in open_ else f"(by{at[n]}, {each})"
    listed = written(f"({n}, {str(n in open_).lower()})" for n in found.functions)
    whole = "".join(f"λ {name}. " for name, _ in left) + f"{'any-call' if found.old else 'each-call'} C functions {by[SHORT]} {each} {by[OTHERS]}"
    return {"before": before, "functions": listed, "lemmas": lemmas, "but": "".join(f"{x} → " for _, x in left), "whole": whole}


UNFOLD = "lifter.World.binary lifter.World.power lifter.World.unary"
# What every such proof begins with: `before` and so on are from `by_calls`.
START = """from contract use code, table, table-right
from Prim.Native.Nat use ℕ
from lifter.Kept use Among, any-call, any_to, calls_to, each-call, left_out, names_of, no_bytes, to_others, too_short, To_none
from lifter.Legs use Post
from lifter.Machine use at, ended, run
from lifter.Sound use Closed
from lifter.Terms use Ordinary, Words, atom, duo, empty, hashed, held, input, num, part, reply, uno
from lifter.Trail use never-back
from lifter.World use Call, Chain, Ending, Outside, begun, evm
from std.Bool use Bool, false, true
from std.List use List, [], ◌∷◌
from std.Option use none, some
from std.Path use refl, ◌≡◌
{uses}
closed : Closed code
closed = never-back code table table-right refl

-- Each function's selector, and whether the rule leaves it out:{open}
abbrev pub functions : List (ℕ × Bool)
functions = {functions}[]
{before}"""
