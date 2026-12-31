# SPDX-License-Identifier: Apache-2.0
"""Compare the model of the EVM with Ethereum's official tests.

python3 evm/lifter/official.py FOLDER [--part K/N] [--only NAME] [--most N] [--jobs N]

FOLDER has the unpacked `fixtures_general_state_tests.tgz` of a release of github.com/ethereum/tests. `reference.py` runs
each test, and its end has to be the one that Ethereum wants, to the last wei. Then AnTT proves for each call of a contract
in it that the model comes to the same stack, memory, storage, logs and requests to others, and ends in the same way.
"""

import argparse
import collections
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "prover")]
sys.set_int_max_str_digits(0)

import reference  # noqa: E402
from core import ROOT, TOOLS  # noqa: E402

# Of memory and of a reply, so many bytes are compared.
SEEN = 4096
# What is too long for AnTT at first may take so many times as much, with so few cases at once.
MORE, FEW = 40, 8
# What is still too long is asked in pieces. Each is about the whole run, but compares only so many bytes of what others are
# given with a request, or those of one request. Together they compare all. AnTT doesn't compute what nothing asks for.
PIECE = 250_000

HEAD = """from Prim.Native.Nat use ℕ, zero, suc, ◌*◌, ◌+◌, ◌-◌, ◌/◌, ◌%◌, ◌^◌
from lifter.Machine use Code, State, at, ended, failed, len, nth, run
from lifter.World use
    Answer, Bytes, Call, Chain, Ending, Log, Outside, Request, W, World, begun, binary, copy, evm, fetch, gives_back, power, reverts, store, unary, write
from native.Bool use eqb, ltb
from std.Bool use Bool, cond, false, true, ◌&&◌
from std.List use List, [], ◌++◌, ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

bytes_of : ℕ → ℕ → Bytes
bytes_of n x i = cond (ltb i n) (x / 256 ^ (n - suc i) % 256) 0

-- Places and what is there. The first one counts.
abbrev Places : Type 0
Places = List (ℕ × ℕ)

look : Places → (ℕ → ℕ) → ℕ → ℕ
look [] f k = f k
look (p ∷ ps) f k = cond (eqb k p.0) p.1 (look ps f k)

same : List ℕ → List ℕ → Bool
same [] [] = true
same (x ∷ xs) (y ∷ ys) = eqb x y && same xs ys
same _ _ = false

-- What another contract did when it was asked for something, and what it was asked for.
record Reply : Type 0 where
  asked : List ℕ
  -- Whether the bytes that it was given are compared too. They are last in `asked` then.
  whole : Bool
  result : ℕ
  size : ℕ
  bytes : ℕ
  stored : Places
  passing : Places
  said : List Log

-- `rest` counts the requests. One that is not the right one gets no answer, and ruins the count.
wrong : Chain ℕ → Answer ℕ
wrong c = record { result = 0; size = 0; bytes = λ i. 0; chain = record c { rest = 10 ^ 9 } }

calls : List Reply → Request → Chain ℕ → Answer ℕ
calls rs r c = go (nth c.rest rs)
  where
    go : Option Reply → Answer ℕ
    go none = wrong c
    go (some q) = cond (same (r.kind ∷ r.gas ∷ r.target ∷ r.value ∷ r.size ∷ r.salt ∷ cond q.whole (r.input ∷ []) []) q.asked)
      (record { result = q.result; size = q.size; bytes = bytes_of q.size q.bytes;
        chain = record { storage = look q.stored c.storage; transient = look q.passing c.transient; logs = q.said ++ c.logs; rest = suc c.rest } })
      (wrong c)

-- What only looks at the chain: which instruction, its word, when, and what it gave.
asks : List (List ℕ × ℕ) → List (List ℕ × (ℕ × ℕ)) → ℕ → ℕ → ℕ → ℕ → ℕ
asks ls cs o a k c = cond (eqb o 60) (codes cs) (others ls)
  where
    codes : List (List ℕ × (ℕ × ℕ)) → ℕ
    codes [] = 10 ^ 90
    codes (p ∷ ps) = cond (same (a % W ∷ k ∷ c ∷ []) p.0) (bytes_of p.1.0 p.1.1 (a / W)) (codes ps)
    others : List (List ℕ × ℕ) → ℕ
    others [] = 10 ^ 90
    others (p ∷ ps) = cond (same (o ∷ a ∷ k ∷ c ∷ []) p.0) p.1 (others ps)

hashes : List (List ℕ × ℕ) → ℕ → ℕ → ℕ
hashes [] n x = 10 ^ 90
hashes (p ∷ ps) n x = cond (same (n ∷ x ∷ []) p.0) p.1 (hashes ps n x)

seen_logs : List Log → List ℕ
seen_logs [] = []
seen_logs (l ∷ ls) = len l.topics ∷ (l.topics ++ (l.size ∷ l.bytes ∷ seen_logs ls))

all : (ℕ → ℕ) → List ℕ → List ℕ
all f [] = []
all f (k ∷ ks) = f k ∷ all f ks

record Case : Type 0 where
  size : ℕ
  code : ℕ
  input_size : ℕ
  input : ℕ
  caller : ℕ
  value : ℕ
  self : ℕ
  reads : Bool
  stored : Places
  passing : Places
  replies : List Reply
  looks : List (List ℕ × ℕ)
  codes : List (List ℕ × (ℕ × ℕ))
  hashed : List (List ℕ × ℕ)
  -- What to look at in the end.
  room : ℕ
  heard : ℕ
  keys : List ℕ
  passing_keys : List ℕ

-- How things are before the last instruction, and how that one ends the run.
before : Case → State (World ℕ) (Ending ℕ) → List ℕ
before c (at pc st w) = pc ∷ len st ∷ (st ++ (w.reply_size ∷ fetch c.heard w.reply 0 ∷ w.clock ∷ w.chain.rest ∷ fetch c.room w.memory 0 ∷
  (all w.chain.storage c.keys ++ (all w.chain.transient c.passing_keys ++ seen_logs w.chain.logs))))
before c _ = 10 ^ 90 ∷ []

after : State (World ℕ) (Ending ℕ) → List ℕ
after (ended (gives_back n x c)) = 1 ∷ n ∷ x ∷ c.rest ∷ []
after (ended (reverts n x)) = 0 ∷ n ∷ x ∷ []
after failed = 2 ∷ []
after (at pc st w) = 3 ∷ []

ran : Case → ℕ → ℕ → List ℕ
ran c n last =
  let call : Call = record { size = c.input_size; input = bytes_of c.input_size c.input; caller = c.caller; value = c.value; self = c.self;
    code_size = c.size; code = bytes_of c.size c.code; reads = c.reads } in
  let outside : Outside ℕ = record { hash = hashes c.hashed; calls = calls c.replies; asks = asks c.looks c.codes } in
  let start : Chain ℕ = record { storage = look c.stored (λ k. 0); transient = look c.passing (λ k. 0); logs = []; rest = 0 } in
  let go : ℕ → State (World ℕ) (Ending ℕ) → State (World ℕ) (Ending ℕ) = run (evm outside call) (record { size = c.size; bytes = c.code }) in
  let s : State (World ℕ) (Ending ℕ) = go n (at 0 [] (begun outside call start)) in
  before c s ++ cond (eqb last 0) [] (after (go 1 s))
"""

OPEN = """unfolding after all asks before binary bytes_of calls copy fetch hashes look power ran same seen_logs store unary write wrong
"""


def packed(data):
    """These bytes as one number. A long one takes much too long to write with decimal digits."""
    return hex(reference.number(data))


def listed(xs):
    return "".join(f"{x} ∷ " for x in xs) + "[]"


def places(some):
    return listed(f"({k}, {x})" for k, x in some.items())


def logs(some):
    return listed(f"record {{ topics = {listed(t)}; size = {len(x)}; bytes = {packed(x)} }}" for _, t, x in some)


def reply(call, whole=True):
    (kind, gas, target, value, size, given, salt), result, back, stored, passing, said = call
    asked = [kind, gas, target, value, size, salt, *([given] if whole else [])]
    return (
        f"record {{ asked = {listed(asked)}; whole = {str(whole).lower()}; result = {result}; size = {len(back)}; bytes = {packed(back)}; "
        f"stored = {places(stored)}; passing = {places(passing)}; said = {logs(said)} }}"
    )


def pieces(note):
    """Which requests to compare whole in each piece, if one isn't enough."""
    out, size = [set()], 0
    for i, (asked, *_) in enumerate(note.calls):
        if out[-1] and size + asked[4] > PIECE:
            out.append(set())
            size = 0
        out[-1].add(i)
        size += asked[4]
    return out if len(out) > 1 else []


def case(note, whole=None):
    """What AnTT is asked about this call: its two sides, and whether its last instruction is compared too. `whole` has the
    requests whose bytes are compared, if not all are."""
    n, kind, back = note, *note.end
    room, heard, keys, passing = min(len(n.memory), SEEN), min(len(n.reply), SEEN), sorted(n.final), sorted(n.final_transient)
    given = (
        f"record {{ size = {len(n.code)}; code = {packed(n.code)}; input_size = {len(n.input)}; input = {packed(n.input)}; caller = {n.caller}; "
        f"value = {n.value}; self = {n.self}; reads = {str(n.static).lower()}; stored = {places(n.storage)}; passing = {places(n.transient)}; "
        f"replies = {listed(reply(x, whole is None or i in whole) for i, x in enumerate(n.calls))}; looks = {listed(f'({listed(k)}, {x})' for k, x in n.asked.items())}; "
        f"codes = {listed(f'({listed(k)}, ({len(x)}, {packed(x)}))' for k, x in n.codes.items())}; "
        f"hashed = {listed(f'({listed(k)}, {x})' for k, x in n.hashes.items())}; room = {room}; heard = {heard}; "
        f"keys = {listed(keys)}; passing_keys = {listed(passing)} }}"
    )
    last = n.code[n.pc] if n.pc < len(n.code) else 0
    # SELFDESTRUCT is a request too, but the run ends with it.
    made = len(n.calls) - (last == 0xFF and kind == "gave")
    want = [n.pc, len(n.stack), *n.stack[::-1], len(n.reply), packed(n.reply[:heard]), n.clock, made, packed(n.memory[:room])]
    want += [n.final[k] for k in keys] + [n.final_transient[k] for k in passing]
    for _, topics, x in n.said:
        want += [len(topics), *topics, len(x), packed(x)]
    # The model doesn't count gas, and it has CLZ, which came after Cancun.
    ends = kind != "no gas" and last != 0x1E
    if ends:
        want += {"gave": [1, len(back), packed(back), len(n.calls)], "reverted": [0, len(back), packed(back)]}.get(kind) or ([0, 0, 0] if kind == "not allowed" or last == 0xFE else [2])
    return f"{n.steps - 1} {int(ends)}", given, listed(want), ends, n.steps


def study(work):
    """Runs the tests of one file, and gives what they are and the calls in them."""
    file, steps, size, most = work
    said, cases = collections.Counter(), {}

    def go():
        for name, test in json.loads(file.read_text()).items():
            for post in test["post"].get("Cancun", []):
                if "expectException" in post:
                    said["not a valid transaction"] += 1
                    continue
                try:
                    evm = reference.transact(test, post["indexes"], noted=(steps, size))
                except reference.Beyond as e:
                    said[f"left out: {e}"] += 1
                    continue
                if wrong := reference.differs(evm, post):
                    raise ValueError(f"{name} {post['indexes']}: the reference is wrong: {wrong[:3]}")
                said["as Ethereum wants"] += 1
                for note in evm.notes:
                    said["calls"] += 1
                    if not note.kept:
                        said[f"calls left out: too many {'steps' if note.steps > steps else 'bytes'}"] += 1
                        continue
                    how, given, want, whole, n = case(note)
                    key = hashlib.sha256(f"{how}{given}{want}".encode()).digest()
                    cases.setdefault(key, (how, given, want, whole, n, f"{file.stem} {post['indexes']}", [case(note, some)[1] for some in pieces(note)]))

    failed = []

    def safe():
        try:
            go()
        except Exception as e:  # noqa: BLE001
            failed.append(f"{file.stem}: {type(e).__name__}: {e}")

    # A call can be 1,024 calls deep.
    sys.setrecursionlimit(30000)
    threading.stack_size(512 << 20)
    thread = threading.Thread(target=safe)
    thread.start()
    thread.join()
    # Some tests make the same call 50,000 times, with a little less gas each time. The hashes choose which are kept.
    if len(cases) > most:
        said["calls left out: the same test has many like them"] += len(cases) - most
        cases = {key: cases[key] for key in sorted(cases)[:most]}
    return said, cases, failed


def check(folder, k, cases, limit, alone=None):
    """The cases of this batch that AnTT doesn't prove, those that take it too long, and what else is wrong. `alone` is how
    many declarations there are without any case: all others have to be admitted, but for the cases that it names."""
    work = folder / f"part{k}"
    (work / "src").mkdir(parents=True)
    lib = ROOT / "antt/lib"
    mounts = {"std": str(lib), "native": str(lib / "native"), "lifter": str(HERE)}
    (work / "antt-project.json").write_text(json.dumps({"name": f"part{k}", "mounts": mounts, "native-extensions": ["nat"]}))
    tests = [f"\ncase{i} : Case\ncase{i} = {c[1]}\n\ntest{i} : ran case{i} {c[0]} ≡ {c[2]}\n{OPEN.rstrip()} case{i}\ntest{i} = refl\n" for i, c in enumerate(cases)]
    (work / "src/Lib.antt").write_text(HEAD + "".join(tests))
    p = subprocess.run(["nice", TOOLS / "antt", "check", "--no-cache", "--step-limit", str(limit), "src"], cwd=work, capture_output=True, text=True)
    said = p.stdout + p.stderr
    wrong, long, other, unread = [], [], [], set()
    for line in re.split(r"\n(?=src/)", said):
        if re.match(r"\S+ (note|warning):", line):
            continue
        # A case may be too long even to read. Then nothing is asked about it.
        if m := re.match(r"\S+ ResourceLimit: in `case(\d+)`", line):
            unread.add(int(m[1]))
            long.append((int(m[1]), line[:600]))
        elif (m := re.match(r"\S+ DependsOnUnadmitted: .* depends? on `case(\d+)`", line)) and int(m[1]) in unread:
            continue
        elif m := re.search(r"in `test(\d+)`|test(\d+): ", line):
            (long if "ResourceLimit" in line else wrong).append((int(m[1] or m[2]), line[:600]))
        elif re.match(r"src/\S+ \w+:", line):
            other.append(line[:600])
    m = re.search(r"checked together: 1 module\(s\).*?([\d,]+) declaration\(s\) admitted, ([\d,]+) not", said)
    admitted, refused = (int(x.replace(",", "")) for x in m.groups()) if m and "stopped before" not in said else (0, 0)
    if alone is None:
        return admitted if admitted and not p.returncode else sys.exit(said[:3000])
    named = len({i for i, _ in wrong + long})
    if admitted != alone + 2 * len(cases) - named - len(unread) or refused != named + len(unread):
        other.append(f"{admitted} admitted and {refused} not, of {alone} and {len(cases)} cases\n{said[:1500]}")
    return wrong, long, other


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--part", default="0/1", help="only each Nth case, from the Kth on")
    parser.add_argument("--steps", type=int, default=20_000, help="leave out calls with more instructions")
    parser.add_argument("--bytes", type=int, default=2_000_000, help="leave out calls with more code, memory and data")
    parser.add_argument("--most", type=int, default=4000, help="of each test, take at most so many calls that differ")
    parser.add_argument("--limit", type=int, default=50_000_000, help="how much AnTT may do for one case")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--only", default="", help="only files with this in their path")
    parser.add_argument("--keep", type=Path, help="write the cases that differ into this file")
    a = parser.parse_args()
    k, n = map(int, a.part.split("/"))
    files = [f for f in sorted(a.folder.rglob("*.json")) if a.only in str(f)]
    said, cases, failed = collections.Counter(), {}, []
    with Pool(a.jobs) as pool:
        for x, y, z in pool.imap_unordered(study, [(f, a.steps, a.bytes, a.most) for f in files], 4):
            said += x
            cases |= y
            failed += z
    for x, m in sorted(said.items()):
        print(f"{m:>9,} {x}")
    if failed:
        sys.exit("\n".join(failed[:20]))
    order = sorted(cases)[k::n]
    chosen = sorted((cases[x] for x in order), key=lambda c: c[4])
    print(f"{len(cases):>9,} calls that differ from each other, {len(chosen):,} of them for AnTT", flush=True)
    wrong, other = [], []
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(a.jobs) as pool:
        folder = Path(folder).resolve()
        alone = check(folder, "alone", [], a.limit)

        def ask(cases, size, limit):
            """What is wrong goes to the lists above. Gives those that are too long."""
            # Long and short ones in each batch.
            parts = -(-len(cases) // size)
            batches, long = [cases[i::parts] for i in range(parts)], []
            for batch, (x, y, z) in zip(batches, pool.map(lambda i: check(folder, f"{size}-{i}", batches[i], limit, alone), range(parts))):
                wrong.extend((batch[i], line) for i, line in x)
                long += [batch[i] for i, _ in y]
                other.extend(z)
            return long

        long = ask(ask(chosen, 150, a.limit), FEW, MORE * a.limit)
        # Each piece goes alone, since what the pieces need of memory adds up.
        parts = [(c[0], given, *c[2:6], c) for c in long for given in c[6]]
        missed = {id(x[6]) for x in ask(parts, 1, MORE * a.limit)} if parts else set()
        # A case with a wrong piece is wrong, once.
        found = {id(c[6]): (c[6], line) for c, line in wrong if isinstance(c[6], tuple)}
        wrong = [x for x in wrong if not isinstance(x[0][6], tuple)] + list(found.values())
        cut = len({id(c[6]) for c in parts} - missed - found.keys())
        long = [c for c in long if not c[6] or id(c) in missed - found.keys()]
    proved = len(chosen) - len({id(c) for c, _ in wrong}) - len(long)
    whole = sum(c[3] for c in chosen)
    if other:
        sys.exit("something else went wrong, so nothing is said of the model:\n" + "\n".join(other[:3]))
    print(f"{proved:>9,} proved the same, {len(long):,} too long for AnTT, {len(wrong):,} differ")
    if cut:
        print(f"{cut:>9,} of them in pieces")
    print(f"{whole:>9,} of them to the end, {len(chosen) - whole:,} up to where the gas ran out or a newer instruction came")
    if long:
        print("          too long:", ", ".join(f"{x} ({m})" for x, m in collections.Counter(c[5].split(" {")[0] for c in long).most_common(8)))
    if a.keep:
        a.keep.write_text(json.dumps([[*c[:6], line] for c, line in wrong], indent=1))
    for c, line in wrong[:8]:
        print(c[5], c[0], line[:300])
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
