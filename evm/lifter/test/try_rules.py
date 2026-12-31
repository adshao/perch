# SPDX-License-Identifier: Apache-2.0
"""Try `rules.py` on a bank whose books add up, and on others with a mistake or a hidden way in.

python3 evm/lifter/test/try_rules.py [NUMBER...]
"""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "tool"), str(HERE.parents[1] / "compiler"), str(HERE.parents[1] / "lifter")]

import perch  # noqa: E402

LAST = "    receive() external payable {"
ETHER, OTHERS, CODE, END, WHO = "Who can send ether", "Who can make others act", "Who can run the code of others", "Who can destroy the contract", "Who can change who is let"
WHOM, ITSELF = "Who can choose whom it calls", "by itself it calls only"
SETS, WHICH = "Who can set what it keeps as they like", "what some call sets to what it says"
OWED, SUPPLY = "against ether", "against the total"
BODY = "        balance[msg.sender] -= value;\n        balance[to] += value;\n    }\n\n    function allow"
OPEN = "not proved"
AFTER = "what is said besides"
SHORT, NONE = "any call too short to name one", "any call to no function"
# What `rules.py` says of the bank: for each power who has it but for nobody, and which functions may break the books.
FINE = {
    ETHER: {"anybody": {"take(uint256)"}},
    OTHERS: {"anybody": {"take(uint256)"}},
    CODE: {},
    END: {},
    WHO: {"the address in word 0": {"hand_over(address)"}},
    WHOM: {ITSELF: {"the caller"}},
    SETS: {WHICH: {"word 2"}, "the address in word 0": {"close(bool)"}},
    OWED: {},
    SUPPLY: {},
}
TAKE, GIVE = {"anybody": {"take(uint256)"}}, {"anybody": {"give(address,uint256)"}}
UNNAMED = {"anybody": {"take(uint256)", SHORT, NONE}}
TRUSTED = "those with an entry in the mapping at word 5"
# Some whom the bank trusts, kept in a mapping, may take all its ether.
TRUST = """    mapping(address => bool) trusted;

    function trust(address who, bool so) external%s {
        trusted[who] = so;
    }

    function rescue() external {
        require(trusted[msg.sender], "not trusted");
        (bool done, ) = msg.sender.call{value: address(this).balance}("");
        require(done);
    }

"""
RESCUED = {ETHER: {**TAKE, TRUSTED: {"rescue()"}}, OTHERS: {**TAKE, TRUSTED: {"rescue()"}}, OWED: {"anybody": {"rescue()"}}}
# The bank asks a token, after a loop, so that the address of the token has to be known where the way is cut.
ASK = """    address token;
    address[] tokens;
    uint256 tries;

    function ask(address whom, uint256 times) internal {
        for (uint256 i = 0; i < times; i++) tries = i;
        (bool done, ) = whom.call(abi.encodeWithSignature("sync()"));
        require(done);
    }

    function set_token(address to) external only_owner {
        token = to;
    }

    function sync(uint256 times, address other) external {
        %s
    }

"""
SYNC, SET = "sync(uint256,address)", "set_token(address)"
ASKED = {OTHERS: {"anybody": {"take(uint256)", SYNC}}}
GIVEN, STORED, CHANGED = "is given with the call", "is in storage at a place that depends on something", "is in a word that this may change"
SAID, OTHERWISE = "is set to what the call says", "is changed in another way"
BY_OWNER = "anybody through the address in word 0"
# If the token isn't one that the bank calls by itself.
TOKEN = {WHICH: {"word 2", "word 5"}, "the address in word 0": {"close(bool)", SET}}
# If the bank calls its owner.
OWNED = {ITSELF: {"the caller", "the address in word 0"}, "the address in word 0": {"hand_over(address)"}}
BURN = "    function burn(uint256 value) external {\n        %s\n        balance[address(0)] += value;\n    }\n\n"
LIMIT = """    uint256 limit;

    function set_limit(uint256 to) external%s {
        limit = to;
    }

"""
# A pool that lends calls back in the middle of it, and the bank then calls whom the pool says.
POOL = """    address pool;

    function set_pool(address to) external only_owner {
        pool = to;
    }

    function borrow(uint256 value) external%s {
        (bool done, ) = pool.call(abi.encodeWithSignature("lend(uint256)", value));
        require(done);
    }

    function lent(address whom) external {
        require(msg.sender == pool, "not the pool");
        (bool done, ) = whom.call(abi.encodeWithSignature("sync()"));
        require(done);
    }

"""
BORROW, LENT, SET_POOL, THROUGH = "borrow(uint256)", "lent(address)", "set_pool(address)", "anybody through the address in word 5"
LENDER = {WHO: {"the address in word 0": {"hand_over(address)", SET_POOL}}}
# Each has several numbers: when they came, what they put in, and what they took.
ACCOUNTS = """    struct Account {
        uint256 since;
        uint256 put_in;
        uint256 taken;
    }

    mapping(address => Account) accounts;

    function join() external payable {
        Account storage a = accounts[msg.sender];
        a.since = block.timestamp;
        a.put_in += msg.value;
    }

    function leave(uint256 value) external {
        Account storage a = accounts[msg.sender];
        require(value <= a.put_in, "too much");
        %s
        (bool done, ) = msg.sender.call{value: value}("");
        require(done, "not taken");
    }

"""
JOIN, LEAVE, PARTS = "join()", "leave(uint256)", "the sum of slot 1 of all entries in the mapping at word 5 against ether"
TAKEN = {"anybody": {"take(uint256)", LEAVE}}
# The ether is that of both then, so what one of them does isn't in the books of the other.
BOTH = {ETHER: TAKEN, OTHERS: TAKEN, OWED: {"anybody": {JOIN, LEAVE}}}
BANKS = {"put()", "take(uint256)", SHORT, NONE}
# For each: what it is, what is put instead of what, how it's compiled, and what is said that isn't said of the bank.
CASES = [
    ("the bank as it is", [], [], {}),
    ("the same by another path of the compiler", [], ["--via-ir"], {}),
    ("the total is forgotten", [("        total -= value;\n", "")], [], {SUPPLY: TAKE}),
    ("who sends to themself gets more", [(BODY, "        uint256 mine = balance[msg.sender] - value;\n        uint256 theirs = balance[to] + value;\n        balance[msg.sender] = mine;\n        balance[to] = theirs;\n    }\n\n    function allow")], [], {OWED: GIVE, SUPPLY: GIVE}),
    ("ether that wasn't taken is forgotten", [('        require(done, "not taken");\n', "        done;\n")], [], {OWED: TAKE}),
    ("one can send more than they have", [(BODY, "        unchecked { balance[msg.sender] -= value; }\n        balance[to] += value;\n    }\n\n    function allow")], [], {OWED: GIVE, SUPPLY: GIVE}),
    ("one can take more than they have", [("        balance[msg.sender] -= value;\n        total", "        unchecked { balance[msg.sender] -= value; }\n        total")], [], {OWED: TAKE, SUPPLY: TAKE}),
    ("two are paid with one product that goes over", [(LAST, "    function give_two(address a, address b, uint256 value) external {\n        unchecked { balance[msg.sender] -= 2 * value; }\n        balance[a] += value;\n        balance[b] += value;\n    }\n\n" + LAST)], [], {OWED: {"anybody": {"give_two(address,address,uint256)"}}, SUPPLY: {"anybody": {"give_two(address,address,uint256)"}}}),
    ("ether that comes by itself is worth more", [("        put();\n", "        put();\n        if (msg.value == 7) balance[tx.origin] += 1000;\n")], [], {OWED: {"anybody": {SHORT, NONE}}, SUPPLY: {"anybody": {SHORT, NONE}}}),
    ("a number makes one the owner", [("        allowance[msg.sender][who] = value;\n", "        allowance[msg.sender][who] = value;\n        if (value == 12345) owner = who;\n")], [], {WHO: {"anybody": {"allow(address,uint256)"}, "the address in word 0": {"hand_over(address)"}}}),
    ("anybody can hand over", [("function hand_over(address to) external only_owner", "function hand_over(address to) external")], [], {WHO: {"anybody": {"hand_over(address)"}}}),
    ("who began the transaction is asked, not who calls", [("require(msg.sender == owner", "require(tx.origin == owner")], [], {WHO: None, SETS: {WHICH: {"word 0", "word 2"}, SAID: {"close(bool)", "hand_over(address)"}}}),
    ("the owner can take all", [("        closed = so;\n", '        closed = so;\n        (bool done, ) = owner.call{value: address(this).balance}("");\n        require(done);\n')], [], {ETHER: {"anybody": {"take(uint256)"}, "the address in word 0": {"close(bool)"}}, OTHERS: {"anybody": {"take(uint256)"}, "the address in word 0": {"close(bool)"}}, WHOM: OWNED, OWED: {"anybody": {"close(bool)"}}}),
    ("what has no name runs the code of the owner", [(LAST, "    fallback() external { (bool done, ) = owner.delegatecall(msg.data); done; }\n" + LAST)], [], {**{k: {"anybody": {SHORT, NONE}} for k in FINE}, ETHER: UNNAMED, OTHERS: UNNAMED, WHO: {"anybody": {SHORT, NONE}, BY_OWNER: {"hand_over(address)"}}, WHOM: {**OWNED, "the address in word 0": None, CHANGED: {SHORT, NONE}, f"{BY_OWNER}: {CHANGED}": {"hand_over(address)"}}, SETS: {WHICH: {"word 2"}, OTHERWISE: {SHORT, NONE}, f"{BY_OWNER}: {SAID}": {"close(bool)"}}}),
    ("whom the bank trusts is in a mapping", [(LAST, TRUST % " only_owner" + LAST)], [], {**RESCUED, WHO: {"the address in word 0": {"hand_over(address)", "trust(address,bool)"}}}),
    ("anybody can say whom the bank trusts", [(LAST, TRUST % "" + LAST)], [], {**RESCUED, WHO: {"anybody": {"trust(address,bool)"}, "the address in word 0": {"hand_over(address)"}}}),
    ("what is burnt goes to the address zero", [(LAST, BURN % "balance[msg.sender] -= value;" + LAST)], ["--via-ir"], {}),
    ("one can burn more than they have", [(LAST, BURN % "unchecked { balance[msg.sender] -= value; }" + LAST)], ["--via-ir"], {OWED: {"anybody": {"burn(uint256)"}}, SUPPLY: {"anybody": {"burn(uint256)"}}}),
    ("a token is asked that the owner has set", [(LAST, ASK % "other; ask(token, times);" + LAST)], [], {**ASKED, WHOM: {ITSELF: {"the caller", "the address in word 5"}, "the address in word 0": {SET}}}),
    ("a token is asked that the caller names", [(LAST, ASK % "ask(other, times);" + LAST)], [], {**ASKED, SETS: TOKEN, WHOM: {ITSELF: {"the caller"}, GIVEN: {SYNC}}}),
    ("a number makes the bank ask another one", [(LAST, ASK % "ask(times == 12345 ? other : token, times);" + LAST)], [], {**ASKED, WHOM: {ITSELF: {"the caller", "the address in word 5"}, "the address in word 0": {SET}, GIVEN: {SYNC}}}),
    ("the token is another one for a while", [(LAST, ASK % "address old = token; token = other; ask(token, times); token = old;" + LAST)], [], {**ASKED, SETS: {**TOKEN, SAID: {SYNC}}, WHOM: {ITSELF: {"the caller"}, GIVEN: {SYNC}}}),
    ("a token is asked that is in a list", [(LAST, ASK % "other; ask(tokens[times], times);" + LAST)], [], {**ASKED, SETS: TOKEN, WHOM: {ITSELF: {"the caller"}, STORED: {SYNC}}}),
    ("anybody can say how much is allowed", [(LAST, LIMIT % "" + LAST)], [], {SETS: {**FINE[SETS], WHICH: {"word 2", "word 5"}, SAID: {"set_limit(uint256)"}}}),
    ("the owner says how much is allowed, but a number changes it", [(LAST, LIMIT % " only_owner" + LAST), ("        allowance[msg.sender][who] = value;\n", "        allowance[msg.sender][who] = value;\n        if (value == 12345) limit++;\n")], [], {SETS: {WHICH: {"word 2", "word 5"}, "the address in word 0": {"close(bool)", "set_limit(uint256)"}, OTHERWISE: {"allow(address,uint256)"}}}),
    ("anybody can add to what is allowed", [(LAST, "    uint256 limit;\n    uint256 since;\n\n    function pledge(uint256 more) external {\n        if (limit == 0) since = block.timestamp;\n        limit += more;\n    }\n\n" + LAST)], [], {}),
    ("a pool calls back for anybody", [(LAST, POOL % "" + LAST)], [], {**LENDER, OTHERS: {"anybody": {"take(uint256)", BORROW}, THROUGH: {LENT}}, WHOM: {ITSELF: {"the caller", "the address in word 5"}, "the address in word 0": {SET_POOL}, f"{THROUGH}: {GIVEN}": {LENT}}}),
    ("a pool calls back for the owner", [(LAST, POOL % " only_owner" + LAST)], [], {**LENDER, OTHERS: {"anybody": {"take(uint256)"}, "the address in word 0": {BORROW}, "the address in word 5": {LENT}}, WHOM: {ITSELF: {"the caller", "the address in word 5"}, "the address in word 0": {SET_POOL}, "the address in word 5": {LENT}}}),
    ("one of several numbers adds up", [(LAST, ACCOUNTS % "a.put_in -= value;" + LAST)], [], {**BOTH, PARTS: {"anybody": BANKS}}),
    ("one takes and what they put in stays", [(LAST, ACCOUNTS % "a.taken += value;" + LAST)], [], {**BOTH, PARTS: {"anybody": {*BANKS, LEAVE}}}),
]  # fmt: skip


def report(text):
    """What `rules.py` prints, as the cases have it."""
    who, said, now, through = {}, {}, None, ""
    for line in text.splitlines():
        if line.startswith("  ") and now is None:
            if not line.startswith("  But"):
                who[line.split()[0]] = line.split(None, 1)[1]
        elif line and not line.startswith(" ") and line.endswith(":"):
            now = line[:-1]
            if now.startswith(("The proofs take", "No books")):
                now = AFTER
            elif now.startswith("The sum"):
                which, against = now.split(" changes as ") if " changes as " in now else (now, "")
                against = "against ether" if "the ether" in against else "against the total" if "word 1 " in against else against
                more = "" if "never grows by more" in now else ", but for what goes over"
                now = (against if which.endswith("all entries in the mapping at word 3") and "slot" not in which else f"t{which[1:]} {against}") + more
            elif now.startswith("Whom"):
                now = None
                continue
            if now != AFTER:
                said[now] = {}
        elif now == AFTER:
            continue
        elif line.startswith(("  by itself", "  what some call", "    ")):
            name, functions = line.strip().split(": ")
            said[now][(through if line.startswith("    ") else "") + name] = set(functions.split(", "))
        elif line.startswith("  maybe") or line.startswith("  only"):
            words = line.replace(",", "").split()
            name = "anybody" if words[0] == "maybe" else who[words[1].rstrip(":")]
            if words[:3] == ["maybe", "anybody", "through"]:
                name = f"anybody through {who[words[3].rstrip(':')]}"
            through = f"{name}: " if " through " in name else ""
            if ": " in line:
                said[now][name] = set(line.split(": ")[1].split(", "))
        elif line.startswith("  not proved"):
            said[now] = OPEN
    return said


def attempt(i):
    name, changes, options, differs = CASES[i]
    source = (HERE / "Bank.sol").read_text()
    for old, new in changes:
        if source.count(old) != 1:
            return i, f"the text to change isn't there: {old}"
        source = source.replace(old, new)
    with tempfile.TemporaryDirectory() as t:
        command = [str(perch.foundry_solc()), "--optimize", *options, "--combined-json", "abi,bin-runtime", "-"]
        made = json.loads(subprocess.run(command, input=source, capture_output=True, text=True, check=True).stdout)
        found = made["contracts"]["<stdin>:Bank"]
        file = Path(t) / "Bank.json"
        file.write_text(json.dumps({"abi": found["abi"], "deployedBytecode": found["bin-runtime"]}))
        p = subprocess.run([sys.executable, HERE.parent / "rules.py", file, "--jobs", "3"], capture_output=True, text=True)
    said = report(p.stdout)
    want = {k: {who: fs for who, fs in v.items() if fs is not None} if isinstance(v, dict) else v for k, v in (FINE | differs).items() if v is not None}
    # What is said of sums that may go over 2^256 is less than what is wanted here.
    weaker = {k: v for k, v in said.items() if k.endswith("goes over")}
    wrong = {k: (said.get(k), want.get(k)) for k in want.keys() | (said.keys() - weaker.keys()) if said.get(k) != want.get(k)}
    if wrong or (p.returncode != 0) != (OPEN in want.values()):
        return i, "\n".join(f"  {k}: {a}, not {b}" for k, (a, b) in wrong.items()) + f"\n{p.stderr[-1500:]}"
    return i, None


# Bytecode without functions, and a line that `rules.py` has to say of it.
BARE = [
    ("hands every call on", "363d3d373d3d3d363d73" + "be" * 20 + "5af43d82803e903d91602b57fd5bf3", f"by itself it calls only: the address 0x{'be' * 20}\n  nobody by any other call: proved"),
    ("counts zeros", "5f351e5f5260205ff3", "Who can send ether:\n  nobody by any other call: proved"),
    ("an instruction that isn't known", "4b5f5260205ff3", "Byte 0 is the instruction 0x4b"),
    ("an instruction that isn't known proves nothing", "5f5fe6005f5260205ff3", "Who can send ether:\n  maybe anybody: any call\n  that is every call, so nothing is proved"),
]


def bare(case):
    with tempfile.TemporaryDirectory() as t:
        file = Path(t) / "Bare.json"
        file.write_text(json.dumps({"abi": [], "deployedBytecode": case[1]}))
        p = subprocess.run([sys.executable, HERE.parent / "rules.py", file, "--jobs", "3"], capture_output=True, text=True)
    return None if case[2] in p.stdout and p.returncode == 0 else p.stdout + p.stderr[-1500:]


def main():
    chosen = [int(n) for n in sys.argv[1:]] or range(len(CASES))
    with ThreadPoolExecutor(3) as pool:
        wrong = 0
        for i, said in pool.map(attempt, chosen):
            wrong += said is not None
            print(f"{i} {CASES[i][0]}: {said or 'as expected'}", flush=True)
        for case, said in zip(BARE, pool.map(bare, [] if sys.argv[1:] else BARE)):
            wrong += said is not None
            print(f"{case[0]}: {said or 'as expected'}", flush=True)
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
