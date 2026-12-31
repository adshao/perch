# SPDX-License-Identifier: Apache-2.0
"""Do what a found way says, on two EVMs: the one in `reference.py`, and Foundry's. Only this decides whether it is a witness.

All that a witness needs is in `Scene`: the accounts with their code and storage, and transactions. The actors are contracts whose
code is made here. An actor knows by a clock, another contract, how far all has gone, and does then what the way says.
"""

import json
import os
import re
import shutil
import subprocess

import reference
import terms
from explore import ACTOR_SIZE, CHAIN, CLOCK, ORIGIN, Asked
from terms import E, Model, make

GO = b"perch"
GAS = 1_000_000_000
RICH = 1 << 110


def push(x, size=None):
    size = size or max(1, (x.bit_length() + 7) // 8)
    return bytes([0x5F + size]) + x.to_bytes(size, "big")


# With any input: SSTORE(0, SLOAD(0) + 1). Then it gives SLOAD(0).
CLOCK_CODE = bytes.fromhex("3615600c575f546001015f555b5f545f5260205ff3")


def actor(entries, this):
    """The code of all actors. Each entry has a key, which is the hash of the clock, the actor's address and its input, and
    steps: `tick`, `call` or `try` with a value and data, `give` or `fail` with data. What is tried has to fail."""
    data = bytearray()
    kept = {}

    def place(some):
        if bytes(some) not in kept:
            kept[bytes(some)] = len(data)
            data.extend(some)
        return kept[bytes(some)]

    # Where the data begins isn't known before all is written, so addresses have two bytes.
    def write(base, labels):
        out = bytearray()
        out += push(32) + b"\x5f" * 3 + push(CLOCK, 20) + b"\x5a\xfa\x50"
        out += b"\x30" + push(32) + b"\x52" + b"\x36\x5f" + push(64) + b"\x37" + b"\x36" + push(64) + b"\x01\x5f\x20"
        for i, (key, _) in enumerate(entries):
            out += b"\x80" + push(key, 32) + b"\x14" + push(labels.get(i, 0), 2) + b"\x57"
        out += push(int.from_bytes(b"unforeseen", "big"), 32) + b"\x5f\x52" + push(32) + b"\x5f\xfd"
        bad = len(out)
        out += b"\x5b\x3d\x5f\x5f\x3e\x3d\x5f\xfd"
        for i, (_, steps) in enumerate(entries):
            labels[i] = len(out)
            out += b"\x5b"
            for kind, *rest in steps:
                if kind == "tick":
                    out += b"\x5f\x5f" + push(1) + b"\x5f\x5f" + push(CLOCK, 20) + b"\x5a\xf1\x50"
                    continue
                some = rest[-1]
                at = place(some)
                out += push(len(some), 2) + push(base + at, 2) + b"\x5f\x39"
                if kind in ("call", "try"):
                    out += b"\x5f\x5f" + push(len(some), 2) + b"\x5f" + push(rest[0], 32) + push(this, 20) + b"\x5a\xf1" + (b"\x15" if kind == "call" else b"") + push(bad, 2) + b"\x57"
                else:
                    out += push(len(some), 2) + b"\x5f" + (b"\xf3" if kind == "give" else b"\xfd")
        return bytes(out)

    labels = {}
    size = len(write(0, labels))
    code = write(size, labels) + bytes(data)
    if len(code) > ACTOR_SIZE:
        raise ValueError("the actors have too much to do")
    return code.ljust(ACTOR_SIZE, b"\0")


class State:
    """What the contract keeps, for a rule to ask about."""

    def __init__(self, storage, passing):
        self.held = {"storage": storage, "transient": passing}

    def word(self, space, key):
        return self.held[space].get(key, 0)

    def storage(self, key):
        return self.word("storage", key)

    def transient(self, key):
        return self.word("transient", key)

    def same(self, other, space, but=()):
        mine, theirs = self.held[space], other.held[space]
        return all(mine.get(k, 0) == theirs.get(k, 0) for k in {*mine, *theirs} if k not in but)

    def count(self, space, but=()):
        return sum(1 for k, v in self.held[space].items() if v and k not in but)


def variables(conditions):
    seen, todo, out = set(), list(conditions), []
    while todo:
        x = todo.pop()
        if isinstance(x, E) and x not in seen:
            seen.add(x)
            todo += x.args
            if x.op == "var":
                out.append(x)
    return sorted(out, key=lambda e: e.n)


NAMES = [0xA11CE00000000000000000000000000000000001, 0xB0B0000000000000000000000000000000000002, 0xCA201000000000000000000000000000000003, 0xDA5E000000000000000000000000000000000004]


def simpler(way):
    """The same way with small numbers for the inputs where that is possible."""
    model, conditions = way.model, list(way.conditions)
    words = sorted((e for e in terms.Script.inside([*conditions, *way.actors]) if e.op == "sel"), key=lambda e: e.n)
    values = [model(e) for e in words]
    for v in variables(conditions):
        name, now = v.args[0], model.inputs.get(v.args[0], 0)
        for x in ([] if v.args[1] == 160 else [0, 1, 2, 100, 1000]) + NAMES:
            if now == x:
                break
            if x >> v.args[1]:
                continue
            # A word of the starting state moves along with its key, if that depends on this input.
            other = Model({**model.inputs, name: x})
            for e, value in zip(words, values):
                other.state.setdefault((e.args[0], other(e.args[1])), value)
            if all(map(other, conditions)):
                model = other
                break
    return model


class Scene:
    """A found way with numbers for all that wasn't known."""

    def __init__(self, found, explorer, model=None):
        way, value = found.way, model or found.way.model
        self.this, self.code, self.rule, self.made = explorer.this, explorer.code, explorer.rule, found.made
        self.after, self.during = way.phase, [e.during for e in way.entries]
        data = lambda some: bytes(value(b) if isinstance(b, int) else value(b[0]) >> 8 * (31 - b[1]) & 255 for b in some)  # noqa: E731
        self.calls = [(m.name, value(m.caller), value(m.value), data(m.data), m.entry, m.phase, "try" if m.undone else "call") for m in way.made]
        entries, self.sent = {}, []
        self.said = []

        def steps(j):
            for i, (_, _, v, d, entry, _, how) in enumerate(self.calls):
                if entry == j:
                    yield from (("tick",), (how, v, d), ("tick",))

        def key(phase, who, some):
            return int.from_bytes(reference.keccak(phase.to_bytes(32, "big") + who.to_bytes(32, "big") + some), "big")

        for i, (_, who, v, d, entry, phase, how) in enumerate(self.calls):
            if entry is None:
                go = GO + bytes([i])
                entries[key(phase - 1, who, go)] = [("tick",), (how, v, d), ("tick",), ("give", b"")]
                self.sent.append((who, go))
        for j, e in enumerate(way.entries):
            who, some, ok = value(e.who), data(e.data), 1 if e.ok is None else e.ok
            reply = data(e.reply or [])
            does = [] if e.static else [("tick",), *steps(j)]
            entries.setdefault(key(e.phase, who, some), [*does, ("give" if ok else "fail", reply)])
            self.said.append((who, value(e.value), some, e.static, ok, reply))
        self.actors = sorted({*(c[1] for c in self.calls), *(x[0] for x in self.said), *map(value, way.actors)})
        self.actor = actor(list(entries.items()), self.this)
        self.held = {"storage": {}, "transient": {}}
        for space, some in self.held.items():
            if space in explorer.base.any:
                some |= {k: v for (s, k), v in value.state.items() if s == space and v}
                for i in range(value(explorer.base.others(space))):
                    some[int.from_bytes(reference.keccak(f"another word {i}".encode()), "big")] = 1
            else:
                some |= explorer.base.known.get(space, {})
        self.funds, self.time, self.block = value(terms.var("funds", 100)), value(terms.var("time", 40)), value(terms.var("block", 32))
        self.balances = {a: RICH for a in self.actors}
        # Others that hold the scene together may not be the ones that it names.
        if CLOCK in self.actors or self.this in self.actors or any(a < 1 << 16 for a in self.actors):
            raise ValueError("an actor has an address that is taken")

    def reference(self):
        """Run it here. Gives what happened in each call of the contract, and whether each transaction went well."""
        accounts = {a: reference.Account(1, self.balances[a], self.actor) for a in self.actors}
        accounts[CLOCK] = reference.Account(1, 0, CLOCK_CODE)
        accounts[self.this] = reference.Account(1, self.funds, self.code, dict(self.held["storage"]))
        env = {"number": self.block, "blobs": [], 0x32: ORIGIN, 0x3A: 0, 0x41: 0, 0x42: self.time, 0x43: self.block, 0x44: 0, 0x45: 30_000_000, 0x46: CHAIN, 0x48: 0, 0x4A: 1}
        passing, notes, went = dict(self.held["transient"]), [], []
        for who, data in self.sent:
            evm = reference.EVM(accounts, env, 50_000_000, (10**8, 10**10))
            evm.transient[self.this] = passing
            passing = {}
            ok, _, _ = evm.call(who, who, ORIGIN, 0, True, data, GAS, False, 0)
            went.append(ok)
            notes += [n for n in evm.notes if n.self == self.this and n.code == self.code]
        return notes, went

    def confirm(self):
        """Whether the call that breaks the rule does so here. Gives why not, or None, and what was seen."""
        notes, went = self.reference()
        self.notes = notes
        if len(notes) <= self.made:
            return "the calls went another way", None
        broken = []
        for i, n in enumerate(notes):
            before = State(n.storage, n.transient)
            after = State({**n.storage, **n.final}, {**n.transient, **n.final_transient})
            call = self.asked(i, n)
            if not self.rule.before(before, call):
                continue
            if not (self.rule.after(before, after, call) if n.end[0] == "gave" else not hasattr(self.rule, "refused") or self.rule.refused(before, call)):
                broken.append(i)
        self.broken, self.went = broken, went
        if self.made not in broken:
            return f"call {self.made} doesn't break the rule: it {notes[self.made].end[0]}", broken
        return None, broken

    def asked(self, i, n):
        """The call with this number, for the rule."""
        return Asked(self.calls[i][0] if i < len(self.calls) else "?(", n.input, n.caller, n.value, self.this, self.time)

    def solidity(self, name):
        """A test for Foundry that does the same, and fails if the rule isn't broken."""
        n = self.notes[self.made]
        after = {"storage": {**n.storage, **n.final}, "transient": {**n.transient, **n.final_transient}}
        before = {"storage": n.storage, "transient": n.transient}
        keys = [(s, k) for s in ("storage", "transient") for k in sorted({*after[s], *before[s]})]
        rule = Written(self.rule, keys, self.asked(self.made, n), n.end[0] != "gave")
        if len(self.sent) > 1 and any(s == "transient" for s, _ in keys):
            raise ValueError("transient storage would stay from one transaction to the next, as this test is one")
        store = "".join(f"        vm.store(THIS, bytes32({word(k)}), bytes32({word(v)}));\n" for k, v in self.held["storage"].items())
        passing = "".join(f"{k:064x}{v:064x}" for k, v in self.held["transient"].items())
        calls = "\n".join(self.story("///   "))
        etch = "".join(f"        vm.etch({address(a)}, actor);\n        vm.deal({address(a)}, {self.balances[a]});\n" for a in self.actors)
        go = "".join(f'        vm.prank(ORIGIN, ORIGIN);\n        (ok,) = {address(a)}.call(hex"{d.hex()}");\n' for a, d in self.sent)
        phase = self.calls[self.made][5]
        words = "\n".join(f"        words[{i}] = {f'passing({word(k)})' if space == 'transient' else f'uint256(vm.load(THIS, bytes32({word(k)})))'};" for i, (space, k) in enumerate(keys))
        return TEST.format(
            name=name, calls=calls, statement=self.rule.STATEMENT, this=address(self.this), clock=address(CLOCK), origin=address(ORIGIN), store=store, passing=passing,
            etch=etch, go=go, code=self.code.hex(), actor=self.actor.rstrip(b"\0").hex(), size=ACTOR_SIZE, funds=self.funds, time=self.time, block=self.block, chain=CHAIN,
            phase=phase, after=self.after, many=len(keys), words=words, before=rule.before, held=rule.after,
        )  # fmt: skip

    def story(self, pad="  "):
        """What happens, call by call."""

        def tell(entry, depth):
            for i, (name, who, value, data, inside, _, how) in enumerate(self.calls):
                if inside == entry:
                    words = [int.from_bytes(data[k : k + 32], "big") for k in range(4, len(data), 32)]
                    yield f"{pad}{'  ' * depth}{who:#042x} calls {name}{f' with {value} wei' if value else ''}: ({', '.join(hex(x) if x > 9999 else str(x) for x in words)}){', which fails' if how == 'try' else ''}{'   <-- breaks the rule' if i == self.made else ''}"
                    for j in self.asked_in(i):
                        to, sent, some, static, ok, reply = self.said[j]
                        yield f"{pad}{'  ' * depth}  it calls {to:#042x}{f' with {sent} wei' if sent else ''} {'0x' + some[:4].hex() if some else 'without data'}, which {'answers ' + ('0x' + reply.hex() if reply else 'nothing') if ok else 'fails'}"
                        yield from tell(j, depth + 2)

        return list(tell(None, 0))

    def asked_in(self, i):
        return [j for j, x in enumerate(self.during) if x == i]


class Written:
    """The rule's hypothesis and conclusion about these words, in Solidity."""

    def __init__(self, rule, keys, call, undone):
        def view(name):
            class Words:
                def word(self, space, key):
                    # A word that the run didn't touch may still be one that the rule asks about.
                    if (space, key) not in keys:
                        keys.append((space, key))
                    return make("var", (f"{name}[{keys.index((space, key))}]", 256), 256)

                def storage(self, key):
                    return self.word("storage", key)

                def transient(self, key):
                    return self.word("transient", key)

                def same(self, other, space, but=()):
                    return terms.and_(*(terms.eq(self.word(s, k), other.word(s, k)) for s, k in list(keys) if s == space and k not in but))

                def count(self, space, but=()):
                    out = 0
                    for s, k in keys:
                        if s == space and k not in but:
                            out = terms.add(out, terms.bit(terms.truth(self.word(s, k))))
                    return out

            return Words()

        s, t = view("was"), view("now_")

        def asked():
            return rule.before(s, call), rule.refused(s, call) if undone else rule.after(s, t, call)

        # The first time only shows which words matter.
        asked()
        self.before, self.after = map(solidity, asked())


SIGNS = {0x01: "+", 0x02: "*", 0x03: "-", 0x16: "&", 0x17: "|", 0x18: "^"}


def solidity(e):
    if isinstance(e, bool):
        return str(e).lower()
    if isinstance(e, int):
        return word(e) if e > 9999 else str(e)
    if e.op == "var":
        return e.args[0]
    a = [solidity(x) for x in e.args]
    if e.op == "hash":
        size, *some = a
        n = e.args[0] % 32 or 32
        return f"uint256(keccak256(bytes.concat({', '.join([*(f'bytes32({x})' for x in some[:-1]), f'bytes{n}(bytes32({some[-1]} << {256 - 8 * n}))'])})))"
    if e.op == "recover":
        return f"uint256(uint160(ecrecover(bytes32({a[1]}), uint8({a[2]}), bytes32({a[3]}), bytes32({a[4]}))))"
    if e.op == "and":
        return "(" + " && ".join(a) + ")"
    if e.op in ("eq", "lt"):
        return f"({a[0]} {'==' if e.op == 'eq' else '<'} {a[1]})"
    if e.op == "slt":
        return f"(int256({a[0]}) < int256({a[1]}))"
    if e.op == 0x19:
        return f"(~{a[0]})"
    if e.op == "not":
        return f"(!{a[0]})"
    if e.op == "bit":
        return f"({a[0]} ? 1 : uint256(0))"
    if e.op == "ite":
        return f"({a[0]} ? {a[1]} : {a[2]})"
    if e.op in SIGNS:
        return f"({a[0]} {SIGNS[e.op]} {a[1]})"
    if e.op in (0x1B, 0x1C):
        return f"({a[1]} {'<<' if e.op == 0x1B else '>>'} {a[0]})"
    raise ValueError(f"a rule may not use {e.op}")


def word(x):
    """A number that Solidity doesn't take for an address."""
    return f"uint256({x:#066x})"


def address(a):
    """An address as Solidity takes it, whatever its letters."""
    return f"address(uint160({word(a)}))"


TEST = """// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.26;

interface Vm {{
    function etch(address, bytes calldata) external;
    function store(address, bytes32, bytes32) external;
    function load(address, bytes32) external view returns (bytes32);
    function deal(address, uint256) external;
    function warp(uint256) external;
    function roll(uint256) external;
    function chainId(uint256) external;
    function prank(address, address) external;
    function allowCheatcodes(address) external;
    function setEnv(string calldata, string calldata) external;
    function envOr(string calldata, string calldata) external view returns (string memory);
}}

Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
address constant THIS = {this};
address constant CLOCK = {clock};
address constant ORIGIN = {origin};

/// Counts the steps, so that the actors know how far all has gone. Right before and after the call in question it looks at
/// what the contract keeps.
contract Clock {{
    uint256 public step;
    uint256[] was;

    fallback() external {{
        if (msg.data.length > 0) {{
            step++;
            if (step == {phase}) {{
                was = look();
            }} else if (step == {after}) {{
                uint256[] memory now_ = look();
                if (allowed() && !holds(now_)) vm.setEnv("PERCH_{name}", "broken");
            }}
        }}
        uint256 n = step;
        assembly {{
            mstore(0, n)
            return(0, 32)
        }}
    }}

    /// What the rule asks of the state before a call.
    function allowed() internal view returns (bool) {{
        unchecked {{
            return {before};
        }}
    }}

    /// {statement}
    function holds(uint256[] memory now_) internal view returns (bool) {{
        unchecked {{
            return {held};
        }}
    }}

    function look() internal returns (uint256[] memory words) {{
        words = new uint256[]({many});
{words}
    }}

    /// A word of the contract's transient storage, which only code at its address can read.
    function passing(uint256 key) internal returns (uint256) {{
        bytes memory code = THIS.code;
        // TLOAD(CALLDATALOAD(0))
        vm.etch(THIS, hex"5f355c5f5260205ff3");
        (, bytes memory word) = THIS.staticcall(abi.encode(key));
        vm.etch(THIS, code);
        return abi.decode(word, (uint256));
    }}
}}

/// {statement}
/// This breaks it:
{calls}
contract Witness_{name} {{
    function test_breaks_the_rule() external {{
        vm.warp({time});
        vm.roll({block});
        vm.chainId({chain});
        // For each word of transient storage: TSTORE(key, value).
        bytes memory passing = hex"{passing}";
        if (passing.length > 0) {{
            vm.etch(THIS, hex"5f5b36811015601757806020013581355d6040016001565b00");
            (bool set,) = THIS.call(passing);
            require(set);
        }}
        vm.etch(THIS, hex"{code}");
        vm.deal(THIS, {funds});
{store}        bytes memory actor = new bytes({size});
        bytes memory does = hex"{actor}";
        for (uint256 i; i < does.length; i++) actor[i] = does[i];
{etch}        vm.etch(CLOCK, address(new Clock()).code);
        vm.allowCheatcodes(CLOCK);
        bool ok;
{go}        require(keccak256(bytes(vm.envOr("PERCH_{name}", string("")))) == keccak256("broken"), "the rule isn't broken");
    }}
}}
"""


def foundry(folder, tests, isolate=False):
    """Run these tests, by name, with forge. Gives for each whether it passed, and what forge said."""
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "test").mkdir(parents=True)
    (folder / "foundry.toml").write_text(f'[profile.default]\nsrc = "src"\ntest = "test"\nlibs = []\nsolc = "0.8.26"\nevm_version = "cancun"\noptimizer = false\nisolate = {str(isolate).lower()}\ngas_limit = "18446744073709551615"\nmemory_limit = 1073741824\n')
    for name, text in tests.items():
        (folder / f"test/{name}.t.sol").write_text(text)
    environment = os.environ | {"FOUNDRY_DISABLE_NIGHTLY_WARNING": "1"}
    p = subprocess.run(["nice", "-n", "15", "forge", "test", "--offline", "-j", "2", "--json"], cwd=folder, env=environment, capture_output=True, text=True)
    out = {}
    for line in p.stdout.splitlines():
        if line.startswith("{"):
            for where, suite in json.loads(line).items():
                name = re.search(r"test/(\w+)\.t\.sol", where)[1]
                for result in suite["test_results"].values():
                    out[name] = result["status"] == "Success", result.get("reason")
    if not out:
        raise ValueError((p.stdout + p.stderr)[-3000:])
    return out
