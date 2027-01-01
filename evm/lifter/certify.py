# SPDX-License-Identifier: Apache-2.0
"""Write the AnTT file that says which program a contract's bytecode is, and have both kernels check it."""

import json
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "prover")]
sys.set_int_max_str_digits(0)

# Scripts of others take the tools and the limits from here.
from core import JOBS, ROOT, TOOLS, antt, deep, kernel, strip  # noqa: E402, F401
from lift import Block, instructions, width  # noqa: E402

# So many instructions are checked in one declaration.
PART = 900
# How many blocks a loop has at most, if no compiler says where it is.
FAR = 12
# Where a statement has the label that it goes on to.
GOES = {"goto": 1, "branch": 2, "call": 3}

HEAD = """-- Made by `lifter/certify.py`: what the bytecode of a contract is, block by block.
from Prim.Native.Nat use ℕ
from lifter.Bytes use Spot, blocks, either, either-right, find, origin
from lifter.Machine use Code, Instructions, at, ended, run
from lifter.Program use Block, Instr, Table, counter, dest, dup, execute, halted, jump, jumpi, op, pop, push, swap
from lifter.Shapes use shape_of
from lifter.Sound use Right, sound
from std.Bool use Bool, false, true
from std.List use List, [], ◌∷◌
from std.Path use refl, ◌≡◌
"""

TAIL = """
-- Whatever memory, storage and other contracts do: if the program ends, the bytecode ends in the same way.
pub faithful : {V O : Type 0} → (allows : ℕ → List ℕ → V → Bool) → (breaks : O) → (gives : ℕ → List ℕ → V → ℕ) → (leaves : ℕ → List ℕ → V → V) → (ends : ℕ → List ℕ → V → O) →
  (fuel : ℕ) → (v : V) → (o : O) →
  let I : Instructions V O = record { shape = shape_of; allows = allows; breaks = breaks; gives = gives; leaves = leaves; ends = ends } in
  execute I table fuel 0 [] v ≡ halted o → (m : ℕ) × (run I code m (at 0 [] v) ≡ ended o)
faithful allows breaks gives leaves ends fuel v o =
  sound (record { shape = shape_of; allows = allows; breaks = breaks; gives = gives; leaves = leaves; ends = ends }) code table table-right first refl refl omega fuel v o
"""

FOREIGN_HEAD = (
    HEAD.replace("dup, execute, halted", "dup, halted")
    .replace("from lifter.Machine", "from lifter.Flow use All_fit, Part, Shorts, flow, flows\nfrom lifter.Machine")
    .replace("use Right, sound", "use Right\nfrom lifter.Walk use Cuts")
)
FOREIGN_TAIL = (
    TAIL.replace("execute I table", "flow I table")
    .replace("  (fuel : ℕ) → (v : V)", "  (cuts : Cuts) → (parts : List Part) → (names : ℕ → ℕ → ℕ) → (fuel : ℕ) → (v : V)")
    .replace("  flow I table fuel", "  Shorts I table names cuts → All_fit I table names parts → flow I cuts parts names table fuel")
    .replace("ends fuel v o =", "ends cuts parts names fuel v o short fit =")
    .replace("sound (record", "flows (record")
    .replace("table-right first refl refl omega fuel", "table-right cuts parts names short fit fuel")
)


def instruction(i):
    return " ".join(map(str, i))


def block(b):
    code = " ∷ ".join(map(instruction, b.code))
    flags = [str(x).lower() for x in (b.inside, b.kind == "function", b.kind == "ending")]
    return (
        f"record {{ words = {b.words}; inside = {flags[0]}; function = {flags[1]}; ending = {flags[2]}; "
        f"room = {b.room}; code = {code} ∷ [] }}"
    )


def parts(found):
    out, size = [[]], 0
    for b in found:
        if size > PART:
            out.append([])
            size = 0
        out[-1].append(b)
        size += len(b.code)
    return out


def tables(names, starts):
    """A balanced table of these parts, with the proof for it."""
    if len(names) == 1:
        return f"(find {starts[0]} blocks{names[0]})", f"placed{names[0]}.0"
    m = len(names) // 2
    (t, p), (u, q) = tables(names[:m], starts[:m]), tables(names[m:], starts[m:])
    k = starts[m]
    return f"(either {k} {t} {u})", f"(either-right code {k} {t} {u} {p} {q})"


def loops(found):
    """The blocks of each function that can come back to one of them, by where they start."""
    functions = [[]]
    for b in found:
        if b.kind == "function":
            functions.append([])
        functions[-1].append(b)
    for blocks in functions:
        labels = [b.at for b in blocks]
        # A block goes on to a label at the end, after a test, or once a function that it calls is done.
        after = {b.at: {x[GOES[x[0]]] for x in b.body if x[0] in GOES} for b in blocks}
        for middle in labels:
            for to in after.values():
                if middle in to:
                    to |= after[middle]
        if any(at in to for at, to in after.items()):
            yield labels


def turns(found):
    """The same for a compiler that says nothing of its functions: for each jump back to a place that is written
    before it, the blocks from the one before that place to the first after the jump that ends with a return. Those
    with many blocks between are functions that share code, and not loops."""
    at = {b.at: i for i, b in enumerate(found)}
    for i, b in enumerate(found):
        for push, jump in zip(b.code, b.code[1:]):
            to = at.get(push[-1], len(found)) if push[0] == "push" and jump[0] in ("jump", "jumpi") else len(found)
            if to <= i:
                end = next((k for k in range(i, len(found)) if returns(found[k].code)), i)
                if end - to < FAR:
                    yield [x.at for x in found[max(to - 1, 0) : end + 1]]


def returns(code):
    return len(code) > 1 and code[-1][0] == "jump" and code[-2][0] != "push"


def source(code, found, foreign=False):
    out = [FOREIGN_HEAD if foreign else HEAD, f"\npub code : Code\ncode = record {{ size = {len(code)}; bytes = {int.from_bytes(code, 'big')} }}\n"]
    groups = parts(found)
    starts = [g[0].at for g in groups]
    ends = [*starts[1:], found[-1].at + sum(map(width, found[-1].code))]
    for k, group in enumerate(groups):
        spot = "origin code" if k == 0 else f"placed{k - 1}.1"
        body = " ∷\n  ".join(map(block, group))
        out.append(f"\nabbrev pub blocks{k} : List Block\nblocks{k} =\n  {body} ∷ []\n")
        out.append(f"placed{k} : Right code (find {starts[k]} blocks{k}) × Spot code {ends[k]}\nunfolding code\n")
        out.append(f"placed{k} = blocks code {starts[k]} blocks{k} ({spot}) refl\n")
    table, proof = tables(range(len(groups)), starts)
    out.extend([cycles(turns(found))] if foreign else notes(found))
    out.append(
        f"\nabbrev pub table : Table\ntable = {table}\n\npub table-right : Right code table\ntable-right = {proof}\n"
    )
    out.append(FOREIGN_TAIL if foreign else TAIL)
    return "".join(out)


def cycles(found):
    lists = "".join(f"({' ∷ '.join(map(str, labels))} ∷ []) ∷ " for labels in found)
    return f"\n-- The functions with a loop: where each of their blocks starts.\nabbrev pub loops : List (List ℕ)\nloops = {lists}[]\n"


def notes(found):
    yield cycles(loops(found))
    yield f"\nabbrev pub first : Block\nfirst = {block(found[0])}\n"


def spans(code):
    """The instructions from each place where a jump can land up to the next one, without what a compiler put after
    the code about itself."""
    end = len(code)
    about = int.from_bytes(code[-2:], "big") + 2
    if about < end and code[-about] >> 5 == 5:
        end -= about
    found = [Block(0, 0, False, "block")]
    for at, i in instructions(code, 0, end):
        if i[0] == "dest":
            found.append(Block(at, 0, False, "block"))
        if at + width(i) <= end:
            found[-1].code.append(i)
    return found


def project(folder, name, **mounts):
    """Say where the libraries are."""
    lib = ROOT / "antt/lib"
    mounts = {"std": lib, "native": lib / "native", "lifter": HERE, **mounts}
    text = json.dumps({"name": name, "mounts": {k: str(v) for k, v in mounts.items()}, "native-extensions": ["nat"]})
    (folder / "antt-project.json").write_text(text)


# How much AnTT may do for one declaration. A check of a whole function works out all that the function may do.
STEPS = 400_000_000


def small(folder):
    """Whether a project has only one module. Proofs that `perch rules` writes do, and take little memory."""
    return len(list((folder / "src").glob("*.antt"))) == 1


def elaborate(folder):
    """Check all modules of a project."""
    log = antt("check", "--no-cache", "--step-limit", str(STEPS), "src", small=small(folder), cwd=folder)
    if log.returncode:
        said = [x for x in (log.stdout + log.stderr).splitlines() if not x.startswith("antt: cache:")]
        refused = [x[:300] for x in said if re.match(r"\S+\.antt:\d+:\d+: (?!note|warning)", x)]
        raise ValueError("\n".join([*refused, "", *said])[: 4000 + sum(map(len, refused))])


def judge(folder, module, core):
    """Check the core terms of a module, and of all that it rests on, with both kernels."""
    said = antt("print", "--standalone", "--no-cache", "--step-limit", str(STEPS), f"src/{module}.antt", most=2, small=small(folder), cwd=folder, check=True)
    core.write_text(strip(said.stdout))
    p = kernel("both", core, STEPS)
    if p.returncode or not {"kernel: new", "kernel: proved", "passed"} <= set((p.stdout + p.stderr).splitlines()):
        raise ValueError((p.stdout + p.stderr)[-2000:])


def certify(code, found, out):
    """Prove which program a contract's bytecode is. Without blocks from our compiler, any other may have made it."""
    (out / "src").mkdir(parents=True, exist_ok=True)
    project(out, "contract")
    (out / "src/Lib.antt").write_text(source(code, found or spans(code), foreign=not found))
    elaborate(out)
    judge(out, "Lib", out / "contract.core.antt")


def unseen(modules, last, out):
    """The modules with a theorem that none of the last ones rests on, so that the kernels haven't seen it yet."""
    seen = "".join((out / f"{name.lower()}.core.antt").read_text() for name in last)
    for name, text in modules.items():
        # The fields of a record look like theorems.
        text = re.sub(r"^(abbrev )?(pub )?record .*\n((  .*)?\n)*", "", text, flags=re.M)
        theorems = re.findall(r"^ *pub ([^\s:(]+) :", text, re.M)
        if name not in last and any(f'"proofs.{name}.{x}"' not in seen for x in theorems):
            yield name


def library(folder, name, text, more=(), **mounts):
    """Write a library of this module and those of these files."""
    shutil.rmtree(folder / "src", ignore_errors=True)
    (folder / "src").mkdir(parents=True)
    project(folder, name, **mounts)
    (folder / "src/Lib.antt").write_text(text)
    for path in more:
        shutil.copy(path, folder / "src")
    return folder


def loops_of(proofs, compiler):
    """What a project says of its loops and parts, as this compiler writes them."""
    own = proofs / "loops"
    said = own / f"{compiler}.antt" if own.is_dir() else HERE / "reading/none.antt"
    if not said.is_file():
        raise ValueError(f"{own} says nothing about the loops of this compiler: no {said.name}")
    return said


def follows(proofs):
    """Whether our own bytecode is to be read as any compiler's, which is so if the project has parts of it."""
    return (proofs / "loops").is_dir() and "\nabbrev pub parts : " in loops_of(proofs, "rattle").read_text()


def certified(certificate):
    """The bytecode that a certificate is about."""
    size, number = re.search(r"code = record { size = (\d+); bytes = (\d+) }", (certificate / "src/Lib.antt").read_text()).groups()
    return int(number).to_bytes(int(size), "big")


def placed(text, code):
    """Say where the blocks are that a line such as `-- at NAME: dest ∷ push 2 _ ∷ jump` asks for: the first that begins
    so. A number may also be a name that an earlier line found. This only finds them. If they aren't the right ones, the
    proofs about them fail."""
    found = [(b.at, " ∷ ".join(map(instruction, b.code)) + " ∷") for b in spans(code)]
    names = {}

    def place(m):
        words = [r"\S+" if w == "_" else str(names.get(w, w)) for w in m[2].split()]
        begins = re.compile(" ".join(words) + " ∷")
        names[m[1]] = next((at for at, shown in found if begins.match(shown)), 0)
        return f"{m[0]}\nabbrev {m[1]} : ℕ\n{m[1]} = {names[m[1]]}"

    return re.sub(r"^-- at (\w+): (.*)$", place, text, flags=re.M)


def reading(proofs, out, compiler):
    """Write the modules that have what all runs of a certified contract do, in the same words for any compiler. A
    project's `proofs/loops` has a file for each compiler, about how that writes the contract's loops."""
    said = loops_of(proofs, compiler)
    more = [p for p in sorted((proofs / "loops").glob("*.antt")) if p.stem not in ("rattle", "other")]
    contract = out / "certificate"
    loops = library(out / "loops", "loops", placed(said.read_text(), certified(contract)), more, contract=contract)
    text = (HERE / f"reading/{compiler}.antt").read_text()
    if compiler == "rattle" and follows(proofs):
        # What this compiler does with addresses stays the same.
        ours, text = text, (HERE / "reading/other.antt").read_text()
        shown = re.compile(r"^-- How the contract writes an address.*?\nshown a = .*?\n", re.M | re.S)
        text = shown.sub(lambda _: shown.search(ours)[0], text).replace("Words, duo, num\n", "Words\n").replace("use ℕ, suc, ◌-◌, ◌<◌, ◌^◌", "use ℕ, suc, ◌<◌")
    return {"loops": loops, "reading": library(out / "reading", "reading", text, contract=contract, loops=loops)}


def prove(proofs, out, compiler="rattle"):
    """Check the proofs that a project has about its certified bytecode. Return the modules that the kernels were given:
    those that nothing else uses, and those with theorems that these leave out."""
    code, given = certified(out / "certificate"), out
    if compiler == "rattle" and follows(proofs):
        out = out / "followed"
        certify(code, None, out / "certificate")
    mounts = reading(proofs, out, compiler)
    if out != given or compiler != "rattle":
        # The project's own folder says where its own certificate is.
        copy = out / "proofs"
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(proofs / "src", copy / "src")
        proofs = copy
    project(proofs, "proofs", contract=out / "certificate", **mounts)
    modules = {p.stem: p.read_text() for p in sorted((proofs / "src").glob("*.antt")) if p.stem != "Lib"}
    used = {name for text in modules.values() for name in re.findall(r"^from package\.\w+\.(\w+) use", text, re.M)}
    last = [name for name in modules if name not in used]
    if not last:
        raise ValueError(f"no proofs in {proofs / 'src'}")
    elaborate(proofs)
    with ThreadPoolExecutor(3) as pool:
        both = lambda name: judge(proofs, name, out / f"{name.lower()}.core.antt")  # noqa: E731
        list(pool.map(both, last))
        more = list(unseen(modules, last, out))
        list(pool.map(both, more))
    return [*last, *more]
