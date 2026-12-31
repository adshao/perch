# SPDX-License-Identifier: Apache-2.0
"""Who can do what with any contract.

python3 evm/lifter/rules.py ARTIFACT.json [--word N]... [--out FOLDER] [--jobs N]

An artifact is what Foundry or Hardhat writes for a contract, with `abi` and `deployedBytecode`. For each power, such as to let
ether go, this says which functions have it for anybody, and which only for those that the contract lets, such as its owner.
Then it proves that no other call has it: `src/Guard.antt` says exactly what that means. Both kernels check the proofs.

It says too what the contract's books are held against. For a mapping from addresses, such as everybody's balances, it finds
whether the sum of all entries changes as some word of storage does, such as the total supply, or as the contract's ether, or
not at all. It names the functions that may break that, and proves that no other call does: `src/Ledger.antt` says what that means.

Whom a contract lets is found in its bytecode: whose address is compared with the caller's, and which mappings are asked
about the caller. A function that is said to have a power may be harmless: the tool can't tell then.
"""

import argparse
import collections
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), *(str(HERE.parent / d) for d in ("compiler", "prover", "tool"))]

import certify  # noqa: E402
import explain  # noqa: E402
import legs  # noqa: E402
from keccak import keccak  # noqa: E402
from score import certificate  # noqa: E402

LOW = 2**160 - 1
# Each power: its name, what of a request is harmless without it, and what it says of all else that there is.
POWERS = [
    ("send ether", "keeps_ether"),
    ("make others act", "only_looks"),
    ("run the code of others", "runs_own_code"),
    ("destroy the contract", "stays"),
]
WHO, WHOM, SETS = "change who is let", "choose whom it calls", "set what it keeps as they like"

# Where an address may come from that a contract calls, as `Sight.antt` has it.
SOURCES = [
    ("given", "is given with the call"),
    ("made", "is worked out from something"),
    ("answered", "is what another contract said"),
    ("stored", "is in storage at a place that depends on something"),
    ("unseen", "is one that this tool doesn't follow"),
    (None, "is in a word that this may change"),
]

# What becomes of the words that some call sets to what it says.
CHANGES = [
    (True, "is set to what the call says"),
    (False, "is changed in another way"),
]

START, END = "start", "end"
# So often a function is cut anew, if it was cut between two writes that belong together.
ROUNDS = 3
# The number of a word above this may be a hash that somebody chose, so nothing is said that needs it to be none.
PLAIN = 2**128
# Addresses that programs name. A compiler may write where their entries are as numbers.
NAMED = (0, 1, 0xDEAD)

LOOK = """from contract use table
from lifter.Guard use Key, Rule, all_harmless, caller_is, keeps_ether, not_zero, only_looks, runs_own_code, stays
from lifter.Kept use any_to, calls_to, facts_of, no_bytes, to_others, too_short
from lifter.Ledger use Books, ether, nothing, word
from lifter.Legs use Post, first_leg, leg_from
from lifter.Sight use Asked, Flow, Seen, Spot, Summed, flows_of, keys_of, sight, spots_of, sums_of
from lifter.Terms use atom, duo, empty, hashed, held, input, num, part, reply, uno
from Prim.Native.Nat use ℕ
from std.Bool use false, true
from std.List use List, [], ◌∷◌
from std.Option use none, some

"""
KEYS = """
found : List (List Asked)
found = {legs}[]
"""
FLOWS = """
found : List (List Flow)
found = {legs}[]
"""
SIGHTS = """
keys : List Key
keys = {keys}[]

words : List (List ℕ)
words = {words}[]

rules : List Rule
rules = {rules}[]

found : List (List Seen)
found = {legs}[]
"""
SPOTS = """
found : List (List Spot)
found = {legs}[]
"""
DATA = """
found : List (List Data)
found = {legs}[]
"""
SUMS = """
books : List Books
books = {books}[]

found : List (List Summed)
found = {legs}[]
"""
PROOF = f"""-- Made by `lifter/rules.py`: who can {{power}}.
{legs.START}
-- Who is let:{{let}}
abbrev pub rule : Rule
rule = {{rule}}

-- The data whose hashes the proof may take for inputs of the run, of all its legs.
abbrev pub hashable : List Data
hashable = {{data}}[]

-- The posts of each part of the proof, with what it knows of the call.
abbrev pub proofs : List (List Post × Facts)
proofs = {{proofs}}[]

mod _ {{{{Rest : Type 0}}}} (O : Outside Rest) (C : Call) (ord : Ordinary O C) (c : Chain Rest) (w : Words c){{known}} (Fine : Rest → Rest → Type 0) (same : Kept_to O C c rule Fine) where
  -- What the run hashes, of which the proof speaks: the data in `hashable` in the scenes of the legs of `proofs` where this run
  -- comes, and the entries that the compiler worked out.
  abbrev pub inputs : ℕ → ℕ → Type 0
  inputs = Guarded O C ord c w code table {{fuel}} rule hashable proofs
{{lemmas}}
  -- Whatever a call does, if it is to none of those left out, then it comes from someone who is let, or once it ends these
  -- words and mappings are as before and all that was asked of others was harmless, or the run gives an example of a hash of an
  -- input of `inputs` that is almost the number of a word in use, or of two hashes that are almost the same, one of an input of
  -- `inputs` and the other of such an input or of the entry of any address in one of the mappings. Calls that others make in
  -- between are such calls too, which is why that is asked of them.
  pub obeyed : {{but}}To_none (left_out functions) C → (m : ℕ) → (o : Ending Rest) → run (evm O C) code m (at 0 [] (begun O C c)) ≡ ended o → Obeys O C rule inputs Fine c o
  obeyed = {{whole}}
"""
BOOKS = f"""-- Made by `lifter/rules.py`: {{told}}.
{legs.START}
abbrev pub books : Books
books = {{books}}

-- The data whose hashes the proof may take for inputs of the run, of all its legs.
abbrev pub hashable : List Data
hashable = {{data}}[]

-- The posts of each part of the proof, with what it knows of the call.
abbrev pub proofs : List (List Post × Facts)
proofs = {{proofs}}[]

mod _ {{{{Rest : Type 0}}}} (O : Outside Rest) (C : Call) (ord : Ordinary O C) (c : Chain Rest) (w : Words c){{known}} (wealth : Rest → ℕ) (same : Keep_books O wealth books) where
  -- What the run hashes, of which the proof speaks: the data in `hashable` in the scenes of the legs of `proofs` where this run
  -- comes, and the entries that the compiler worked out.
  abbrev pub inputs : ℕ → ℕ → Type 0
  inputs = Booked O C ord c w code table {{fuel}} books hashable proofs
{{lemmas}}
  -- Whatever a call does, if it is to none of those left out, then the books add up when it ends if they did before, or the
  -- run gives an example of two inputs of `inputs` whose hashes are almost the same, or of one and the entry of any address in
  -- the mapping, or of one of either whose hash is almost the number of a word in use. `wealth` is how much ether the contract
  -- has. What is asked of others is that calls that they make in between keep the books too, and that no ether comes or goes
  -- but with calls.
  pub kept : {{but}}To_none (left_out functions) C → (m : ℕ) → (o : Ending Rest) → run (evm O C) code m (at 0 [] (begun O C c)) ≡ ended o → Balanced O wealth books inputs C.value c o
  kept = {{whole}}
"""


def written(e):
    """A term as AnTT reads it."""
    return "(" + " ".join(map(written, e)) + ")" if isinstance(e, tuple) else str(e)


class Kept(collections.namedtuple("Kept", "words maps")):
    """What only those may change that are let: words of storage and mappings from addresses."""

    def __bool__(self):
        return bool(self.words or self.maps)


class Places(collections.namedtuple("Places", "words names")):
    """What is known of the places in storage that a contract writes: the words with fixed numbers, and which of the numbers are
    entries of known addresses, as `Entries.antt` wants them."""

    def numbers(self, *more):
        return legs.written(sorted({*self.words, *more}))

    def named(self):
        return legs.written(f"({at}, ({a}, {m}))" for at, a, m in self.names)


def rule(kept, harmless, keys, places, targets=None):
    whom = "none" if targets is None else f"some ({legs.written(map(written, targets))}[])"
    return f"(record {{ words = {legs.written(kept.words)}[]; maps = {legs.written(kept.maps)}[]; numbers = {places.numbers(*kept.words, *kept.maps)}[]; names = {places.named()}[]; harmless = {harmless}; targets = {whom}; keys = {legs.written(map(written, keys))}[] }})"


def books(place, against, places, strict):
    """The books as AnTT reads them. A place is a mapping, and which of the numbers that it has for each address."""
    mapping, behind = place
    held = f"(word {against})" if isinstance(against, int) else against
    numbers = places.numbers(mapping, *([against] if isinstance(against, int) else []))
    return f"(record {{ mapping = {mapping}; behind = {behind}; against = {held}; strict = {str(strict).lower()}; numbers = {numbers}[]; names = {places.named()}[] }})"


def settled(ways):
    """At which posts what came with the call has to be counted already, for all these ways to keep the books, or None if they
    don't. For each way: the post it comes from, or None for the start of a call, the one it goes to, or None for the end, and
    whether it keeps the books if that is counted neither before nor after, only after, only before, or at both."""
    near = collections.defaultdict(list)
    for way in set(ways):
        for x in way[:2]:
            near[x].append(way)

    def follow(known, new):
        """All that follows from what is known, or None if it can't be."""
        known = known | new
        todo = list(new)
        while todo:
            for a, b, right in near[todo.pop()]:
                before = [known[a]] if a in known else [False, True]
                after = [known[b]] if b in known else [False, True]
                can = [(x, y) for x in before for y in after if right[2 * x + y] == "true" and (a != b or x == y)]
                if not can:
                    return None
                for place, i in ((a, 0), (b, 1)):
                    if place not in known and len({x[i] for x in can}) == 1:
                        known[place] = can[0][i]
                        todo.append(place)
        return known

    known = follow({}, {START: False, END: True})
    for x in list(near):
        if known is None:
            return None
        if x not in known:
            known = follow(known, {x: False}) or follow(known, {x: True})
    return known and {x for x, y in known.items() if y and x != END}


def words_in(e):
    """The words of storage with fixed numbers that a term reads."""
    if isinstance(e, tuple):
        if e[0] == "held" and isinstance(e[2], tuple) and e[2][0] == "num":
            return {e[2][1]}
        return set().union(*map(words_in, e))
    return set()


def map_of(e):
    """The mapping whose entry for the caller this term is, or None."""
    if e[0] == "held" and e[2][0] == "hashed":
        d = e[2][1]
        if d[0] == "part" and d[2] == ("atom", 0) and d[3][0] == "part" and d[3][2][0] == "num" and d[3][3] == "empty":
            return d[3][2][1]
    return None


def maps_in(e):
    """The mappings of which a term reads the caller's entry."""
    if not isinstance(e, tuple):
        return set()
    m = map_of(e) if len(e) == 3 else None
    return set().union({m} - {None}, *map(maps_in, e))


def who_is(e):
    """An address without what cuts it to 160 bits."""
    while e[:2] == ("duo", 22) and ("num", LOW) in e:
        e = e[3] if e[2] == ("num", LOW) else e[2]
    return e


def told(key):
    """Who that is, in words."""
    kind, e = key
    if kind == "caller_is":
        if e == ("atom", 2):
            return "the contract itself"
        if e[0] == "num":
            return f"the address {e[1]:#042x}"
        inner, at = who_is(e), 0
        if inner[:2] == ("duo", 28) and inner[2][0] == "num":
            inner, at = inner[3], inner[2][1]
        if inner[0] == "held" and inner[2][0] == "num":
            return f"the address in word {inner[2][1]}" + (f" from bit {at} on" if at else "")
        return f"the one whose address is {explain.term(e)}"
    if map_of(e) is not None:
        return f"those with an entry in the mapping at word {map_of(e)}"
    return f"those for whom {explain.term(e)} isn't zero"


class Rules(legs.Asked):
    def keys(self):
        """Whom the contract compares with the caller, the most often first, and the mappings that say who is let."""
        said = self.ask(LOOK, lambda x: KEYS.format(legs=x), lambda leg, posts, tree: f"(keys_of {tree} [])")
        count = collections.Counter(k for ks in said.values() for k in {k for _, k in ks or ()})
        maps = set().union(*(maps_in(k) for ks in said.values() for kind, k in ks or () if kind == "gate"))
        return [k for k, _ in sorted(count.items(), key=lambda x: (-x[1], str(x[0])))], maps

    def aims(self):
        """The addresses that the contract knows by itself among those that it calls, or None if it calls nobody. Then for each
        kind of calls, which words on the stack at which post are such addresses, where the others come from, and which of the
        addresses that the contract knows are told something, not only sent ether."""
        said = self.ask(LOOK, lambda x: FLOWS.format(legs=x), lambda leg, posts, tree: f"(flows_of {posts} {tree} [])")
        aims, fixed, others, told_ = set(), {}, {}, {}
        for name in {*self.found.deep, *(leg[-1] for leg in self.found.found)}:
            posts, starts, talks, into = self.found.posts_of(name), set(), set(), collections.defaultdict(set)

            def place(leg, a):
                """A word that a leg starts with is a pair: its post and its place. One that comes after those is a new one."""
                if a[0] != "slot":
                    return a
                return (leg, a[1]) if leg in self.found.posts and a[1] < len(self.found.posts[leg][0]) else "made"

            for leg in self.found.of(name):
                for flow in said.get(leg) or ():
                    if flow[0] == "to_call":
                        starts.add(place(leg, flow[1]))
                        if flow[2] == "true":
                            talks.add(place(leg, flow[1]))
                    else:
                        for k, a in enumerate(flow[2]):
                            into[posts[flow[1]], k].add(place(leg, a))

            def sources(some):
                seen, todo = set(some), list(some)
                while todo:
                    new = into[todo.pop()] - seen
                    seen |= new
                    todo += new
                return seen

            seen = sources(starts)
            known = {a for a in seen if a[0] == "known"}
            strange = {a for a in seen if isinstance(a, str)}
            words = seen - known - strange
            # No word is known that another one goes to of which that isn't so.
            lost = {a for a in words if into[a] & strange}
            while more := {a for a in words - lost if into[a] & lost}:
                lost |= more
            if name in self.found.deep or any(said.get(leg) is None for leg in self.found.of(name)):
                strange.add("unseen")
            aims |= {a[1] for a in known}
            fixed[name], others[name] = words - lost, strange
            told_[name] = {who_is(a[1]) for a in sources(talks) if a[0] == "known"}
        return (sorted(aims, key=str) if any(aims) or any(others.values()) else None), fixed, others, told_

    def fixed_at(self, fixed, name):
        """The same words as AnTT reads them: a list for each post."""
        return f"({legs.written(f'({legs.written(sorted(k for at, k in fixed.get(name, ()) if at == post))}[])' for post in self.found.posts_of(name))}[])"

    def look(self, keys, words, rules, fixed):
        """The ways of each leg, as `Sight.antt` says."""
        source = lambda x: SIGHTS.format(keys=legs.written(map(written, keys)), words=legs.written(f"({legs.written(w.words)}[])" for w in words), rules=legs.written(rules), legs=x)  # noqa: E731

        def one(leg, posts, tree):
            mine = f"({legs.written(sorted(k for at, k in fixed.get(leg[-1], ()) if at == leg))}[])"
            return f"(sight {posts} keys words rules {self.fixed_at(fixed, leg[-1])} {mine} {int(leg[0] != 'call')} [] {tree} [])"

        return self.ask(LOOK, source, one)

    def spots(self, only=()):
        """For each leg the words that it writes: those with fixed numbers, which of these are set to what the call says, and
        which numbers of an address in which mapping."""
        return self.ask(LOOK, lambda x: SPOTS.format(legs=x), lambda leg, posts, tree: f"(spots_of {tree} [])", only)

    def data(self):
        """The data whose hashes the legs may compare with places in storage, as `tree_data` in `Entries.antt` finds them."""
        said = self.ask(LOOK + "from lifter.Entries use tree_data\nfrom lifter.Terms use Data\n", lambda x: DATA.format(legs=x), lambda leg, posts, tree: f"(tree_data {tree})")
        return list({written(d): d for ds in said.values() for d in ds or ()}.values())

    def sums(self, ledgers, only=()):
        """For each leg and each way in it, where it goes and whether it keeps these books."""
        return self.ask(LOOK, lambda x: SUMS.format(books=legs.written(ledgers), legs=x), lambda leg, posts, tree: f"(sums_of {posts} books {int(leg[0] != 'call')} [] {tree} [])", only)

    def between(self, sums, name, i):
        """The posts where one side of these books was written already and the other wasn't, as a way there breaks the books, and
        one from there does."""
        into, out, posts = set(), set(), self.found.posts_of(name)
        for leg in self.found.of(name):
            for x in sums.get(leg) or ():
                if x != "unseen" and "true" not in x[2][i]:
                    out.add(leg)
                    if x[1] != "none":
                        into.add(posts[x[1][1]])
        return {leg[0] for leg in into & out}

    def counted(self, sums, name, i):
        """The posts at which what came is counted, if all these calls keep the books with this number. Else None."""
        if name in self.found.deep:
            return None
        ways, posts = [], self.found.posts_of(name)
        for leg in self.found.of(name):
            if sums.get(leg) is None:
                return None
            for x in sums[leg]:
                if x == "unseen":
                    return None
                ways.append((START if leg[0] == "call" else leg, posts[x[1][1]] if x[1] != "none" else END, tuple(x[2][i])))
        return settled(ways)

    def written(self, names):
        """What each function writes, and what is known of these places."""
        spots = self.spots()
        writes = {n: {x for leg in self.found.of(n) for x in spots.get(leg) or ()} for n in names}
        # What is added to a word that was zero looks like what the call says, so a function that adds to it doesn't set it.
        writes = {n: {(kind, *at) for kind, *at in x if kind != "moved_at" and not (kind == "set_at" and ("moved_at", *at) in x)} for n, x in writes.items()}
        fixed = {n[0] for x in writes.values() for kind, *n in x if kind == "word_at"}
        maps = {n[0] for x in writes.values() for kind, *n in x if kind == "entry_in" and n[0] < PLAIN}
        known = {int.from_bytes(keccak(a.to_bytes(32, "big") + m.to_bytes(32, "big")), "big"): (a, m) for m in maps for a in NAMED}
        for x in writes.values():
            x |= {("entry_in", known[n[0]][1], 0) for kind, *n in x if kind == "word_at" and n[0] in known}
        return writes, Places(sorted(n for n in fixed if n < PLAIN), sorted((n, *known[n]) for n in fixed if n in known))

    def ledgers(self, functions, writes, places):
        """The books that some function keeps by a change on both sides, and the functions that may break them. Then the mappings
        for which there are none, and the functions that write them."""
        names = [f[1] for f in functions]
        some = []
        for at in sorted({tuple(n) for x in writes.values() for kind, *n in x if kind == "entry_in" and n[0] < PLAIN}):
            near = {n[0] for x in writes.values() if ("entry_in", *at) in x for kind, *n in x if kind == "word_at" and n[0] < PLAIN}
            some += [(at, against) for against in ("nothing", "ether", *sorted(near))]
        if not some:
            return [], {}
        listed = [books(*x, places, False) for x in some]
        sums = self.sums(listed)
        fits = lambda n: sum(self.counted(sums, n, i) is not None for i in range(len(some)))  # noqa: E731
        had = {}
        for _ in range(ROUNDS):
            # If it helped none of the books to cut a function anew, it isn't tried again.
            avoid = {n: set() for n in names if n not in self.found.deep and (n not in had or fits(n) > had[n])}
            for i, (at, against) in enumerate(some):
                for n in avoid:
                    if ("entry_in", *at) in writes[n] and ("word_at", against) in writes[n]:
                        avoid[n] |= self.between(sums, n, i) - self.found.avoid[n]
            avoid = {n: labels for n, labels in avoid.items() if labels}
            if not avoid:
                break
            had |= {n: fits(n) for n in avoid}
            self.found.again(avoid)
            sums = {leg: x for leg, x in sums.items() if leg[-1] not in avoid} | self.sums(listed, avoid)
        marks = {((*x, False), n): self.counted(sums, n, i) for i, x in enumerate(some) for n in names}
        touch = {at: [f for f in functions if ("entry_in", *at) in writes[f[1]]] for at, _ in some}
        # Those of use are kept by a function that changes the sum of all entries, whether or not no more is owed then.
        some = [(at, against) for at, against in some if any(marks[(at, against, False), f[1]] is not None and (against == "nothing" or marks[(at, "nothing", False), f[1]] is None) for f in touch[at])]
        # Each is asked for twice: whether the sums are the same but for what goes over 2^256, and whether no more is owed too.
        strict = self.sums([books(*x, places, True) for x in some]) if some else {}
        marks |= {((*x, True), n): self.counted(strict, n, i) for i, x in enumerate(some) for n in names}
        some = [(*x, by) for x in some for by in (False, True)]
        out = [(*x, places, [f for f in functions if marks[x, f[1]] is None], {n: marks[x, n] for n in names}) for x in some]
        # What is stricter says it all, if no more functions break it. Else both are said: who takes more than they have may do
        # so by what goes over the edge.
        out = [x for x in out if x[2] or not any(y[:3] == (*x[:2], True) and y[4] == x[4] for y in out)]
        # That the sum never changes is worth saying only of numbers that are held against nothing else.
        out = [x for x in out if x[1] != "nothing" or not any(y[0] == x[0] and y[1] != "nothing" for y in out)]
        loose = {m: [f for f in functions if any(("entry_in", *at) in writes[f[1]] for at in touch if at[0] == m)] for m in sorted({at[0] for at in touch} - {x[0][0] for x in out})}
        return out, loose

    def judged(self, seen, name, keys, words, which):
        """Which posts are marked for these calls, and which of the legs are wrong then. `keys` are the numbers of those that
        are let, `words` is that of the list of kept words, and `which` that of the rule."""
        some, posts = self.found.of(name), self.found.posts_of(name)

        def ways(leg):
            for x in seen.get(leg) or ["blind"]:
                if x == "blind":
                    yield None, False, False
                else:
                    _, to, let, calm = x
                    yield posts[to[1]] if to != "none" else None, any(let[words][k] == "true" for k in keys), calm[which] == "true"

        # What is known of a leg without ways is that it never ends well.
        all_ways = {leg: list(ways(leg)) if seen.get(leg) != [] else [] for leg in some}
        marked = {leg for leg in some if leg[0] != "call"}
        while True:
            lost = {to for leg in some if leg not in marked for to, let, _ in all_ways[leg] if to in marked and not let}
            if not lost:
                break
            marked -= lost
        wrong = {leg for leg in some if leg not in marked and any(not let and (to in marked or not calm) for to, let, calm in all_ways[leg])}
        return marked, wrong or name in self.found.deep

    def opened(self, seen, functions, keys, words, which):
        """The functions that have the power for anybody, as far as the check can tell, and for each other one whether it has it
        for nobody."""
        said = {}
        for f in functions:
            name = f if isinstance(f, str) else f[1]
            if not self.judged(seen, name, [], words, which)[1]:
                said[f] = "nobody"
            elif self.judged(seen, name, keys, words, which)[1]:
                said[f] = "anybody"
            else:
                # The fewest who have to be let.
                need = [k for k in keys if not self.judged(seen, name, [k], words, which)[1]][:1] or list(keys)
                for k in list(need):
                    if len(need) > 1 and not self.judged(seen, name, [x for x in need if x != k], words, which)[1]:
                        need.remove(k)
                said[f] = tuple(need)
        return said


def options(parser):
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--word", type=int, action="append", default=[], help="also say who can change this word of storage")
    parser.add_argument("--out", type=Path, help="keep the certificate and the proofs in this new folder")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))


def rules(a):
    """Say who has each power, and prove that nobody else has. A ValueError says that the bytecode has no certificate."""
    explain.STEPS, explain.SECONDS = 40_000_000, 3600
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(a.jobs) as pool:
        out = (a.out or Path(t)).resolve()
        out.mkdir(parents=True, exist_ok=not a.out)
        code, functions = certificate(a.artifact, out / "certificate")
        given = json.loads(a.artifact.read_text())["deployedBytecode"]
        if isinstance(given, dict) and given.get("immutableReferences"):
            print("These bytes have zeros for what the constructor puts there. For the contract on a chain, give the code from there.")
        found = legs.Legs(out / "certificate", out / "legs", code, [f[1] for f in functions], pool, rest=True)
        for at, op in sorted(set().union(*(g.strange for g, _ in found.graphs.values()))):
            print(f"Byte {at} is the instruction {op:#x}, which Perch doesn't know. Of calls that may reach it, it proves nothing.")
        of = Rules(found, out / "look", pool)
        # What a contract does with a call that names none of its functions is looked at like a function.
        # Without functions, all calls are one.
        rest = {legs.OTHERS: "any call to no function" if functions else "any call", legs.SHORT: "any call without bytes" if found.old else "any call too short to name one"}
        functions += [(rest[name], name, False) for name in found.rest]
        # This may cut some functions anew, so it comes first.
        writes, places = of.written([f[1] for f in functions])
        ledgers, loose = of.ledgers(functions, writes, places)
        keys, maps = of.keys()
        holds = Kept(tuple(sorted(set().union(*map(words_in, keys)))), tuple(sorted(maps)))
        none = Kept((), ())
        # Each power is looked at twice: without a word about storage, and with the words that say who is let, so that a contract
        # may look at them later too. The one with fewer open functions is proved.
        words = [none, holds] if holds else [none]
        powers = [(name, harmless, ws) for name, harmless in POWERS for ws in words]
        powers += [(WHO, "all_harmless", holds)] if holds else []
        powers += [(f"change word {n}", "all_harmless", Kept(tuple(sorted({n, *ws.words})), ws.maps)) for n in a.word for ws in words]
        # Whom the contract calls by itself depends on the words that say so, so these have to stay too.
        aims, fixed, others, told_ = of.aims()
        there = sorted(set().union(*map(words_in, aims or ())))
        if aims is not None:
            powers += [(WHOM, "all_harmless", Kept(tuple(sorted({*there, *ws.words})), ws.maps)) for ws in words]
        # Those words are asked about already.
        sets = {n[0] for x in writes.values() for kind, *n in x if kind == "set_at" and n[0] < PLAIN} - {*holds.words, *there}
        powers += [(SETS, "all_harmless", Kept(tuple(sorted({*sets, *ws.words})), ws.maps)) for ws in words] if sets else []
        lists = list(dict.fromkeys(ws for *_, ws in powers))
        whom = lambda name: aims if name == WHOM else None  # noqa: E731
        seen = of.look(keys, lists, [rule(ws, harmless, [], places, whom(name)) for name, harmless, ws in powers], fixed)
        best = {}
        for i, (name, harmless, ws) in enumerate(powers):
            said = of.opened(seen, functions, range(len(keys)), lists.index(ws), i)
            size = sum(x == "anybody" for x in said.values()), sum(x != "nobody" for x in said.values())
            if name not in best or size < best[name][0]:
                best[name] = size, harmless, ws, said, i
        # The data whose hashes the proofs may take for inputs of the run.
        data = of.data()
        shutil.rmtree(out / "legs", ignore_errors=True)
        shutil.rmtree(out / "look", ignore_errors=True)

        with ThreadPoolExecutor(a.jobs) as few:
            results = few.map(lambda x: (x[1][0], x[1][1][3], proved(out, of, seen, x[0], x[1][0], lists, *x[1][1][1:], keys, places, whom(x[1][0]), fixed, data)), enumerate(best.items()))
            added = few.map(lambda x: added_up(out, of, x[0], *x[1], data), enumerate(ledgers))
            results, added = list(results), list(added)
        let = sorted({k for _, said, _ in results for who in said.values() if isinstance(who, tuple) for k in who})
        # Someone who is let may be a contract that this one calls itself. Then it may call back for anybody who has it called.
        acts, back = best["make others act"][3], {}
        for k in let:
            if keys[k][0] == "caller_is":
                by = [f[0] for f in functions if who_is(keys[k][1]) in told_.get(f[1], ()) and acts[f] == "anybody"]
                back |= {k: by} if by else {}
        if let:
            print("Whom it lets do what others can't:")
            for k in let:
                print(f"  {letter(k)}  {told(keys[k])}")
            for k, by in back.items():
                print(f"  But {letter(k)} may call back for anybody, since this calls it in: {', '.join(by)}")
        ids = {f[0]: f[1] for f in functions}
        for name, said, failed in results:
            print(f"\nWho can {name}:")
            if name == WHOM:
                by_itself = dict.fromkeys("the caller" if a == ("atom", 0) else told(("caller_is", a)) for a in aims)
                print(f"  by itself it calls only: {', '.join(by_itself) or 'nobody'}")
            if name == SETS:
                print(f"  what some call sets to what it says: {', '.join(f'word {n}' for n in sorted(sets))}")
            lines = collections.defaultdict(list)
            for f, who in said.items():
                lines[who].append(f[0])
            open_ = {"maybe anybody": lines.pop("anybody", [])}
            for who in sorted((w for w in lines if w != "nobody"), key=str):
                if set(who) & back.keys():
                    open_[f"maybe anybody through {' or '.join(letter(k) for k in who)}"] = lines[who]
                else:
                    print(f"  only {' or '.join(letter(k) for k in who)}: {', '.join(lines[who])}")
            for who, some in open_.items():
                if not some:
                    continue
                if name not in (WHOM, SETS):
                    print(f"  {who}: {', '.join(some)}")
                    continue
                # Where an address comes from, or how a word is changed, is only said, not proved. The first that fits is what
                # matters most.
                print(f"  {who}, and it seems that the {'address' if name == WHOM else 'word'}")
                for source, told_as in SOURCES if name == WHOM else CHANGES:
                    fits = lambda n: source is None or source in others.get(n, ()) if name == WHOM else source == any(("set_at", w) in writes[n] for w in sets)  # noqa: E731, B023
                    these = [f for f in some if fits(ids[f])]
                    some = [f for f in some if f not in these]
                    if these:
                        print(f"    {told_as}: {', '.join(these)}")
            if "nobody" in said.values() or any(isinstance(who, tuple) for who in said.values()):
                print(f"  not proved: {failed}" if failed else "  nobody by any other call: proved")
            else:
                print("  that is every call, so nothing is proved")
        for n in sorted(n for n in {*holds.words, *a.word, *(set().union(*map(words_in, aims)) if aims else ())} if n >= PLAIN):
            print(f"\nWord {n:#x} may be the hash of a name. Then that hash is the example that a proof about this word gives, and it says nothing.")
        for (m, against, strict, _, open_, _), failed in zip(ledgers, added):
            said = sum_of(m, against, strict)
            print(f"\n{said[0].upper()}{said[1:]}:")
            if open_:
                print(f"  maybe not in: {', '.join(f[0] for f in open_)}")
            print(f"  not proved: {failed}" if failed else "  in any other call: proved")
        if places.names:
            print("\nThe proofs take for granted what Keccak gives for these. Anybody can compute that:")
            for at, a, m in places.names:
                print(f"  the entry of address {a:#x} in the mapping at word {m} is at {at:#x}")
        if loose:
            print("\nNo books were found for these mappings. Who may change them:")
            for m, fs in loose.items():
                print(f"  word {m}: {', '.join(f[0] for f in fs)}")
        return any(r[2] for r in results) or any(added)


def sum_of(place, against, strict):
    mapping, behind = place
    if strict:
        what = "never grows" if against == "nothing" else f"changes as {'the ether of the contract' if against == 'ether' else f'word {against}'} does, and never grows by more"
    else:
        what = "never changes" if against == "nothing" else f"changes as {'the ether of the contract' if against == 'ether' else f'word {against}'} does"
        what += ", but for what goes over 2^256"
    return f"the sum of {f'slot {behind} of ' if behind else ''}all entries in the mapping at word {mapping} {what}"


def letter(k):
    return chr(65 + k) if k < 26 else f"K{k}"


def proved(out, of, seen, i, name, lists, harmless, words, said, which, keys, places, targets, fixed, data):
    """Prove the rest. Gives why there is no proof if there is none."""
    let = sorted({k for who in said.values() if isinstance(who, tuple) for k in who})
    open_ = [f for f, who in said.items() if who == "anybody"]
    names = [n for n in (*of.found.functions, *of.found.rest) if n not in {f[1] for f in open_}]
    if not names:
        return None
    marks = {n: of.judged(seen, n, let, lists.index(words), which)[0] for n in names}
    found = of.found
    proofs = legs.written(f"(posts{k}, facts_of {found.calls(n)})" for k, n in enumerate(names))
    text = PROOF.format(
        data=listing(data), proofs=proofs, fuel=found.fuel,
        power=name, uses=GUARDS + brought(data), open=listed(open_), let="".join(f"\n--   {told(keys[k])}" for k in let) or " nobody", rule=rule(words, harmless, [keys[k] for k in let], places, targets), known=known(places),
        **parts(of.found, open_, marks, "guard-rule", "rule hashable", lambda k: f"{hashes(places)} Fine same refl proofs {k}", "Obeys O C rule inputs Fine c o", lambda n: of.fixed_at(fixed, n) if targets is not None else "[]", tail=" refl"),
    )  # fmt: skip
    return checked(out, f"rule{i}", text, of.found.certificate)


GUARDS = "from lifter.Entries use Names\nfrom lifter.Guard use Guarded, Kept_to, Obeys, Rule, all_harmless, caller_is, guard-rule, keeps_ether, not_zero, only_looks, runs_own_code, stays\nfrom lifter.Kept use facts_of\nfrom lifter.Places use Facts\nfrom lifter.Terms use Data\n"
LEDGERS = "from lifter.Entries use Names\nfrom lifter.Ledger use Balanced, Booked, Books, Keep_books, books-rule, ether, nothing, word\nfrom lifter.Kept use facts_of\nfrom lifter.Places use Facts\nfrom lifter.Terms use Data\n"
# Heads of terms that a proof may name and that every proof brings in already, or that a rule brings in.
TERMS = {"atom", "duo", "empty", "hashed", "held", "input", "num", "part", "reply", "uno"}


def listed(open_):
    return "".join(f"\n--   {f[1]} is {f[0]}" for f in open_) or " none"


def parts(found, open_, marks, by, what, given, goal, more=lambda n: "", tail=""):
    """What the proofs have in common: at which posts what is known is less, and how the rule for every contract is used."""

    def marked(name, i):
        return f"abbrev marked{i} : List ℕ\nmarked{i} = {legs.written(k for k, x in enumerate(found.posts_of(name)) if x in marks[name])}[]\n"

    def rule(name, i):
        return f"{by} O C ord c w code table table-right closed posts{i} {found.fuel} {what} marked{i} {more(name)} refl {given(i)} {found.calls(name)} refl{tail}"

    return legs.by_calls(found, {f[1] for f in open_}, marked, rule, goal)


def known(places):
    """What a proof takes for granted of the numbers that are entries of known addresses."""
    return f" (hashes : Names O ({places.named()}[]))" if places.names else ""


def hashes(places):
    return "hashes" if places.names else "tt"


def heads(d):
    """The names of constructors in a term."""
    return {d[0], *(x for a in d[1:] for x in heads(a))} if isinstance(d, tuple) else {d} if isinstance(d, str) else set()


def listing(data):
    """The data as AnTT reads them. Some proofs have a theorem `kept`, so the constructor of this name goes by its long one."""

    def long(e):
        return tuple(map(long, e)) if isinstance(e, tuple) else "lifter.Terms.kept" if e == "kept" else e

    return legs.written(written(long(d)) for d in data)


def brought(data):
    """The lines that bring in the constructors which only the data name."""
    return "".join(f"from lifter.Terms use {x}\n" for x in sorted(set().union(*map(heads, data)) - TERMS - {"kept"}))


def added_up(out, of, i, m, against, strict, places, open_, marks, data):
    """Prove that all other calls keep these books. Gives why there is no proof if there is none."""
    found = of.found
    names = [n for n in (*found.functions, *found.rest) if n not in {f[1] for f in open_}]
    proofs = legs.written(f"(posts{k}, facts_of {found.calls(name)})" for k, name in enumerate(names))
    text = BOOKS.format(
        told=sum_of(m, against, strict), uses=LEDGERS + brought(data), open=listed(open_), books=books(m, against, places, strict), known=known(places),
        data=listing(data), proofs=proofs, fuel=found.fuel,
        **parts(found, open_, marks, "books-rule", "books hashable", lambda k: f"{hashes(places)} wealth same proofs {k}", "Balanced O wealth books inputs C.value c o", tail=" refl"),
    )  # fmt: skip
    return checked(out, f"books{i}", text, of.found.certificate)


def checked(out, name, text, certificate_):
    """Have both kernels check a proof. Gives what is wrong with it, or None."""
    certify.library(out / name, "proof", text, contract=certificate_)
    try:
        certify.elaborate(out / name)
        certify.judge(out / name, "Lib", out / f"{name}.core.antt")
    except ValueError as e:
        return str(e)[:600]
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options(parser)
    try:
        sys.exit(rules(parser.parse_args()))
    except ValueError as e:
        sys.exit(f"nothing can be said: {e}")
