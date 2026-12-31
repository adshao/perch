# SPDX-License-Identifier: Apache-2.0
"""Show what a certified contract does with any call, as a tree of conditions for each function.

`explore` in `src/Walk.antt` computes the tree, which `src/Follow.antt` proves right. This file only prints it.
"""

import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from core import TOOLS
from lift import NAMES

SOURCE = """from contract use table
from lifter.Terms use Exp, atom, duo, empty, hashed, held, input, num, part
from lifter.Walk use Tree, explore, fresh
{more}from std.List use List, [], ◌∷◌

selector : Exp
selector = duo 28 (num 224) (input (num 0))

tree : Tree
tree = {explore} table {fuel} 0 [] (fresh ({facts}[]))
"""
# Steps for one function, and seconds. A loop whose end isn't known goes past them.
STEPS, SECONDS = 1_000_000_000, 60
SIGNS = {
    "ADD": "+", "SUB": "-", "MUL": "*", "DIV": "/", "MOD": "%", "EXP": "**", "LT": "<", "GT": ">", "EQ": "==",
    "AND": "&", "OR": "|", "XOR": "^",
}  # fmt: skip
ATOMS = ["caller", "sent", "this", "size", "codesize"]
SHIFTS = {"SHL": "<<", "SHR": ">>"}
# A call that gives its selector.
LONG_ENOUGH = ("duo 16 (atom 3) (num 4)", 0)
TOKEN = re.compile(r"[(){};,]|[^\s(){};,]+")

# A tree may be deep, and what reads and prints it calls itself.
sys.setrecursionlimit(1_000_000)
threading.stack_size(512 << 20)


class Reader:
    """Read a normal form that AnTT prints: applications, lists, pairs and records."""

    def __init__(self, text):
        self.tokens, self.at = TOKEN.findall(text), 0

    def peek(self):
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def take(self, expected=None):
        token = self.tokens[self.at]
        if expected and token != expected:
            raise ValueError(f"expected {expected}, found {token}")
        self.at += 1
        return token

    def whole(self):
        """A pair or a list, or one application."""
        first = self.applied()
        if self.peek() == ",":
            self.take()
            return (first, self.whole())
        return first

    def applied(self):
        parts = []
        while self.peek() not in (None, ")", ",", ";", "}", "∷"):
            parts.append(self.one())
        if parts[0] == "◌∷◌":
            return [parts[1], *parts[2]]
        first = parts[0] if len(parts) == 1 else tuple(parts)
        if self.peek() == "∷":
            self.take()
            return [first, *self.applied()]
        return first

    def one(self):
        token = self.take()
        if token == "(":
            inside = self.whole()
            self.take(")")
            return inside
        if token == "record":
            self.take("{")
            fields = {}
            while self.peek() != "}":
                name = self.take()
                self.take("=")
                fields[name] = self.whole()
                if self.peek() == ";":
                    self.take()
            self.take("}")
            return fields
        name = token.rsplit(".", 1)[-1]
        return [] if name == "[]" else int(name) if name.isdigit() else name


def number(n):
    return hex(n) if n > 0xFFFF else str(n)


def term(e, functions=None):
    head, *rest = e if isinstance(e, tuple) else (e,)
    if head == "num":
        return number(rest[0])
    if head == "atom":
        return ATOMS[rest[0]]
    if head == "input":
        return f"input[{term(rest[0])}]"
    if head == "code_at":
        return f"code[{term(rest[0])}]"
    if head in ("held", "kept"):
        when = f"@{rest[0]}" if rest[0] else ""
        return f"{'storage' if head == 'held' else 'transient'}{when}[{term(rest[1])}]"
    if head in ("got", "long"):
        return f"{'result' if head == 'got' else 'length'}{rest[0]}"
    if head == "reply":
        return f"answer{rest[0]}[{rest[1]}]"
    if head == "recalled":
        return f"answer0[{term(rest[0])}]"
    if head == "hashed":
        return f"hash({data(rest[0])})"
    if head == "asked":
        return f"{NAMES.get(rest[0], rest[0])}({term(rest[1])})@{rest[2]}"
    if head == "named":
        return f"loop{rest[0]}({term(rest[1])})"
    name = NAMES.get(rest[0], str(rest[0]))
    parts = [term(p) for p in rest[1:]]
    if name in SIGNS:
        return f"({parts[0]} {SIGNS[name]} {parts[1]})"
    if name in SHIFTS:
        return f"({parts[1]} {SHIFTS[name]} {parts[0]})"
    return f"{name}({', '.join(parts)})"


def bytes_of(source, start, size):
    if source[0] == "theirs":
        name = f"code of {term(source[1])}"
    else:
        name = {"sent": "input", "coded": "code"}.get(source) or f"answer{source[1]}"
    return f"{name}[{term(start)} for {term(size)}]"


def done(deed):
    """What was put in memory, at an address that may be any."""
    head, *rest = deed
    if head == "wrote":
        size, at, e, _ = rest
        return f" with {term(e)}{'' if size == 32 else f':{size}'} at {term(at)}"
    if head == "copied":
        source, at, start, size, _ = rest
        return f" with {bytes_of(source, start, size)} at {term(at)}"
    if head == "moved":
        at, start, size, _ = rest
        return f" with memory[{term(start)} for {term(size)}] at {term(at)}"
    return ""


def data(d):
    out = []
    while d != "empty":
        kind, *rest, d = d
        if kind == "part":
            size, e = rest
            out.append(term(e) if size == 32 else f"{term(e)}:{size}")
        elif kind == "slice":
            out.append(bytes_of(*rest))
        else:
            out.append(f"zeros after {term(rest[0])}")
    return ", ".join(out)


def changes(chain):
    """What the chain has by now. Later writes are listed last."""
    for name, field in (("storage", "stored"), ("transient", "passing")):
        for key, value in reversed(chain[field]):
            yield f"{name}[{term(key)}] = {term(value)}"
    for log in reversed(chain["logs"]):
        yield f"log({', '.join(map(term, log['topics']))}; {data(log['bytes'])})"


def lines(t, depth, functions):
    pad = "  " * depth
    head, *rest = t if isinstance(t, tuple) else (t,)
    if head == "split":
        test, zero, other = rest
        shown = term(test)
        name = re.fullmatch(r"\((0x[0-9a-f]+) == \(input\[0\] >> 224\)\)", shown)
        note = f"  # {functions[int(name[1], 16)]}" if name and int(name[1], 16) in functions else ""
        yield f"{pad}if {shown}:{note}"
        yield from lines(other, depth + 1, functions)
        yield from lines(zero, depth, functions)
    elif head == "asking":
        i, request, chain, after = rest
        yield from (pad + line for line in changes(chain))
        kind = NAMES.get(request["kind"], request["kind"])
        yield (
            f"{pad}result{i} = {kind}({term(request['target'])}, value {term(request['value'])}; {data(request['input'])}"
            f"{', salt ' + term(request['salt']) if kind == 'CREATE2' else ''})"
        )
        yield from lines(after, depth, functions)
    elif head == "noting":
        i, _, base, offset, size, after = rest
        yield f"{pad}result{i} = memory[{' + '.join([str(offset), *map(term, base)])} for {size}]"
        yield from lines(after, depth, functions)
    elif head == "clouding":
        i, deed, after = rest
        yield f"{pad}answer{i} = memory{done(deed)}"
        yield from lines(after, depth, functions)
    elif head == "working":
        i, name, words, after = rest
        yield f"{pad}result{i} = f{name}({', '.join(map(term, words))})"
        yield from lines(after, depth, functions)
    elif head == "staging":
        i, name, words, before, _, many, _, after = rest
        yield from (pad + line for line in changes(before["chain"]))
        results = ", ".join(f"result{i + 1 + n}" for n in range(many))
        yield f"{pad}{results} = stretch{name}({', '.join(map(term, words))})"
        yield from lines(after, depth, functions)
    elif head == "gives":
        yield from (pad + line for line in changes(rest[1]))
        yield f"{pad}return {data(rest[0])}".rstrip()
    elif head == "undone" and rest[0] != "empty" and rest[0][:2] == ("part", 0):
        _, _, (_, at), after = rest[0]
        yield f"{pad}NOT KNOWN: at {at}, given {data(after) or 'nothing'}"
    elif head == "undone":
        yield f"{pad}revert {data(rest[0])}".rstrip()
    else:
        yield f"{pad}{'use up the gas' if head == 'fails' else 'NOT KNOWN'}"


def compute(certificate, folder, facts, fuel):
    """The tree of the calls for which these facts hold, or None if there are too many ways to go."""
    (folder / "src").mkdir(parents=True, exist_ok=True)
    # The bytecode of another compiler is followed with its whole stack.
    foreign = "from lifter.Flow use" in (certificate / "src/Lib.antt").read_text()
    source = SOURCE.replace("Tree, explore, fresh", "Tree, fresh") if foreign else SOURCE
    way = dict(more="from lifter.Blame use trace\n", explore="trace [] []") if foreign else dict(more="", explore="explore []")
    facts = "".join(f"({e}, {n}) ∷ " for e, n in facts)
    (folder / "src/Lib.antt").write_text(source.format(fuel=fuel, facts=facts, **way))
    project = (certificate / "antt-project.json").read_text()
    (folder / "antt-project.json").write_text(
        project.replace('"mounts": {', f'"mounts": {{"contract": "{certificate}", ').replace(
            '"contract", ', '"tree", ', 1
        )
    )
    command = [TOOLS / "antt", "nf", "--whole", "--no-cache", "--step-limit", str(STEPS), "src/Lib.antt", "tree"]
    try:
        p = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=SECONDS)
    except subprocess.TimeoutExpired:
        return None
    if p.returncode:
        if "ResourceLimit" in p.stdout + p.stderr:
            return None
        raise ValueError((p.stdout + p.stderr)[-3000:])
    return Reader(p.stdout).whole()


def explain(certificate, functions, fuel=200):
    """What each function of the contract with this certificate does. `functions` has their names by selector."""
    cases = [(name, [LONG_ENOUGH, ("selector", n)]) for n, name in functions.items()]
    cases.append(("any other call", [(f"duo 20 (num {n}) selector", 0) for n in functions]))

    def one(case):
        i, (name, facts) = case
        tree = compute(certificate, certificate.parent / "tree" / str(i), facts, fuel)
        body = ["  NOT KNOWN: there are too many ways to go"] if tree is None else lines(tree, 1, functions)
        return "\n".join([f"{name}:", *body]) + "\n"

    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        return "\n".join(pool.map(one, enumerate(cases)))
