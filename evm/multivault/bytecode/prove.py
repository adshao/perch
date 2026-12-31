# SPDX-License-Identifier: Apache-2.0
"""Prove the multi-holder vault, from Rattle and from Solidity, against Rules.antt.in."""

import re
import sys
from pathlib import Path

import accessors
from core import ROOT, SHARED, finish, solc
from symbolic import le
from walker import PAID, Runtime, Source

BASE = Path(__file__).resolve().parent
SELECTORS = {"deposit": 0xB6B55F25, "redeem": 0xDB006A75, "transfer": 0xA9059CBB}
CRATE = ROOT / "evm/multivault"
SOLIDITY = CRATE / "solidity/Vault.sol"
HINTS = {PAID: [(f"{PAID} ≤ db 0", "redeem-funded (db 0) (db 1) c.arg omega")]}


PRELUDE = """-- The names that the Rattle prelude takes from the standard library.
mod Prelude where
pub from Prim.Native.Nat use
    ℕ, ◌%◌, ◌*◌, ◌+◌, ◌-◌, ◌/◌, ◌<◌, ◌≤◌
pub from native.Bool use eqb
pub from std.Bool use Bool, cond, false, true, ◌&&◌
pub from std.List use List, [], ◌++◌, ◌∷◌
pub from std.Logic use inl, inr, ◌⊎◌
pub from std.Path use ◌≡◌
"""
HEADER = """pub mod Prelude
pub mod Specs
pub mod Ledger
use vault.Specs as specs
use vault.Ledger as ledger
from std.Bool use Bool, cond, false, true
from std.List use [], ◌++◌, ◌∷◌
"""


def crate_files(changed=None):
    """The crate's specification and model, with the names of this library."""
    files = {"Prelude": PRELUDE}
    for name, path in (("Specs", "specs/Lib.antt"), ("Ledger", "proofs/Ledger.antt")):
        text = (changed or {}).get(path) or (CRATE / path).read_text()
        text = text.replace("from RattleGenerated.Prelude use", "from vault.Prelude use")
        text = text.replace("from Rattle.multivault.specs use", "from vault.Specs use")
        files[name] = text if name == "Ledger" else "mod Specs where\n" + text
    return files


def preamble():
    parts = [SHARED / "Machine.antt.in", BASE / "Rules.antt.in", SHARED / "Slots.antt.in"]
    return "".join(
        p.read_text() for p in (*parts, BASE / "Holders.antt.in", SHARED / "Prices.antt.in")
    )


def claims(label, code, separate):
    prover = Runtime(code, f"{label}Image", "Vault c db", HINTS)
    proof = prover.prove(list(SELECTORS.values()))
    given, name = ("Separate c.keccak → ", "sep ") if separate else ("", "")
    text = f"""
abbrev pub {label}Image : ℕ
{label}Image = {le(code)}
pub {label}Meets : (c : Call) → (db : Store) → {given}c.size < 2 ^ 64 → c.caller < 2 ^ 160 →
  Vault c db (invoke {label}Image c db)
{label}Meets c db {name}f0 fc =
 {proof}
"""
    return text, prover.leaves


def typed(ops):
    """The proof that each operand register has the kind that its use needs."""
    checks = {
        "calc": 2,
        "same": 2,
        "total": 2,
        "held": 2,
        "setTotal": 3,
        "setHeld": 3,
        "leave": 2,
        "ask": 3,
    }
    count = sum(checks.get(op, 0) for op, *_ in ops)
    parts = []
    for op, *_ in ops:
        # The bound on a slot or a returned value is an inequality of numerals.
        parts += ["omega" if (op, i) in ORDERS else "refl" for i in range(checks.get(op, 0))]
    return "".join(f"({p}, " for p in parts) + "only" + ")" * count


ORDERS = {("total", 0), ("setTotal", 0), ("leave", 1)}


def sources(records, idents):
    flow = (BASE / "Flow.antt.in").read_text()
    for name, ident in idents.items():
        flow = flow.replace(f"@{name}@", str(ident))
    parts = (SHARED / "Source.antt.in", BASE / "Storage.antt.in")
    text = [p.read_text() for p in parts] + [flow, (BASE / "Walk.antt.in").read_text()]
    for name, data in records.items():
        head, result, ops = accessors.decode(data, idents)
        end = "(delivered (transferTo c db) 1)" if name == "transfer" else f"({name}End c db)"
        goal = f"Meets ({name}OK c db) {end} db"
        prover = Source(f"{name}Flow", goal, ops, HINTS)
        given, args = "", ""
        if name == "transfer":
            given = "Separate c.keccak → c.caller < 2 ^ 160 → c.arg < 2 ^ 160 → "
            args = " sep fc fa"
        text.append(f"""
{prover.definitions()}
abbrev pub {name}Record : ℕ
{name}Record = {le(data)}
pub {name}Wire : recordOf {head} {int.from_bytes(data[:head], "little")} {result} {name}Flow0 ≡ {name}Record
{name}Wire = refl
pub {name}Source : (c : Call) → (db : Store) → {given}{goal} (source {name}Flow0 c db)
{name}Source c db{args} =
 {prover.prove()}
pub {name}Typed : Typed {name}Flow0 (set (set (set (set (λ k. 0) 0 3) 1 2) 2 {2 if name == "transfer" else 1}) 3 1)
{name}Typed = {typed(ops)}
""")
    return "".join(text)


def followed(name):
    """The runtime against the source read over the vault, for one function."""
    kind, extra, fits = 1, "", "(λ e. absurd omega)"
    if name == "transfer":
        kind, extra, fits = 2, "c.arg < 2 ^ 160 → ", "(λ e. ha)"
    given = " ha" if extra else ""
    sel, size = SELECTORS[name], 36 + 32 * bool(extra)
    return f"""
pub {name}Followed : (c : Call) → (v : ledger.Ledger) → (db : Store) → Env c → c.size < 2 ^ 64 → Stored c.keccak v db →
  Asks c {sel} {size} → {extra}Agrees c.keccak c.self db (walk {name}Flow0 v (entry c)) (invoke rattleImage c db)
{name}Followed c v db env small st form{given} =
  subst (Agrees c.keccak c.self db (walk {name}Flow0 v (entry c)))
    (sym ({name}Refines c db env.0 small env.1 form{given}))
    (in-step c db env.0 {name}Flow0 (kinds {kind}) {name}Typed v db (entry c) (sizedEntry c {kind} env.1 {fits}) st)
"""


def numbered(idents):
    """Contracts.antt proves which number each contract has. They must be the MIR's."""
    text = (CRATE / "proofs/Contracts.antt").read_text()
    found = re.findall(r"^pub (\w+)-number : \w+\.(\w+)-contract\.id ≡ (\d+)$", text, re.M)
    want = {n: v for n, v in idents.items() if n != "Vault"}
    if {a: int(n) for a, b, n in found if a == b} != want or len(found) != len(want):
        raise ValueError("Contracts.antt numbers other functions")


def build(out, codes, records, idents):
    source, constants, paths = HEADER + preamble(), {}, {}
    theorems = ["separable", "agree", "equivalent", "staysBacked", "keepsPrice"]
    theorems += ["rattleSolvent", "soliditySolvent", "sameHistory"]
    theorems += ["in-step", "follows", "rattleMirrors", "solidityMirrors", "freshStored"]
    theorems += ["every-run", "honestToken", "ordinary", "rattleRuns", "solidityRuns"]
    kinds = ("Serial", "Steady", "Funded", "Mirrored")
    theorems += [label + kind for label in ("rattle", "solidity") for kind in kinds]
    for label, code in codes.items():
        text, leaves = claims(label, code, label == "rattle")
        source += text
        constants[label + "Image"] = code
        theorems.append(label + "Meets")
        paths[label] = len(leaves)
    source += sources(records, idents)
    parts = [n + ".antt.in" for n in ("History", "Lands", "World", "Reenter")]
    link = "".join(
        p.read_text()
        for p in (
            BASE / "Link.antt.in",
            SHARED / "World.antt.in",
            SHARED / "Shares.antt.in",
            *(BASE / p for p in parts),
        )
    )
    for name, data in records.items():
        link = link.replace(f"@{name}@", str(SELECTORS[name]))
        constants[name + "Record"] = data
        theorems += [name + x for x in ("Wire", "Source", "Typed", "Refines", "Followed")]
    source += link + "".join(followed(name) for name in records)
    finish(out, source, codes, constants, theorems, paths, crate_files())


def compile_rattle(records, idents):
    parts = []
    for name, data in records.items():
        _, arity, ops = accessors.decode(data, idents)
        parts.append((SELECTORS[name], arity, ops))
    return accessors.emit(parts)


if __name__ == "__main__":
    records, idents = accessors.load("multivault", list(SELECTORS))
    numbered(idents)
    codes = {"rattle": compile_rattle(records, idents), "solidity": solc(SOLIDITY)}
    build(Path(sys.argv[1]).resolve(), codes, records, idents)
