# SPDX-License-Identifier: Apache-2.0
"""Prove the vault with a lock, from Rattle and from Solidity, against Rules.antt.in."""

import re
import sys
from pathlib import Path

import accessors
from core import ROOT, SHARED, finish, solc
from symbolic import le
from walker import PAID, Runtime, Source

BASE = Path(__file__).resolve().parent
SELECTORS = {"deposit": 0xB6B55F25, "redeem": 0xDB006A75, "lend": 0xA6AA57CE}
CRATE = ROOT / "evm/lockvault"
SOLIDITY = CRATE / "solidity/Vault.sol"
HINTS = {PAID: [(f"{PAID} ≤ db 0", "redeem-funded (db 0) (db 1) c.arg omega")]}
FILES = ("Shut", "Whole", "Storage", "Flow", "Walk", "Lands")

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
from std.List use List, [], ◌++◌, ◌∷◌
"""


def crate_files(changed=None):
    """The crate's specification and model, with the names of this library."""
    files = {"Prelude": PRELUDE}
    for name, path in (("Specs", "specs/Lib.antt"), ("Ledger", "proofs/Ledger.antt")):
        text = (changed or {}).get(path) or (CRATE / path).read_text()
        text = text.replace("from RattleGenerated.Prelude use", "from vault.Prelude use")
        text = text.replace("from Rattle.lockvault.specs use", "from vault.Specs use")
        files[name] = text if name == "Ledger" else "mod Specs where\n" + text
    return files


def preamble():
    parts = [SHARED / "Machine.antt.in", BASE / "Rules.antt.in", SHARED / "Slots.antt.in"]
    return "".join(p.read_text() for p in (*parts, SHARED / "Prices.antt.in"))


def claims(label, code):
    prover = Runtime(code, f"{label}Image", "Vault c db", HINTS)
    proof = prover.prove(list(SELECTORS.values()))
    text = f"""
abbrev pub {label}Image : ℕ
{label}Image = {le(code)}
pub {label}Meets : (c : Call) → (db : Store) → Separate c.keccak → c.size < 2 ^ 64 → c.caller < 2 ^ 160 →
  Vault c db (invoke {label}Image c db)
{label}Meets c db sep f0 fc =
 {proof}
"""
    return text, prover.leaves


# How each operand is shown to have the kind that its use needs, by operation.
CHECKS = {
    "calc": 2,
    "same": 2,
    "total": 2,
    "held": 2,
    "setTotal": 3,
    "setHeld": 3,
    "leave": 2,
    "ask": 3,
    "inform": 4,
}
NUMBERS = {0: "(inl refl)", 1: "(inr (inl refl))", 4: "(inr (inr refl))"}


def typed(ops):
    """The proof that each operand has its kind, and each number of the vault its slot."""
    parts = []
    for op, *a in ops:
        proofs = ["refl"] * CHECKS.get(op, 0)
        if op in ("total", "setTotal"):
            proofs[0] = NUMBERS[a[0]]
        elif op == "leave":
            proofs[1] = "omega"
        parts += proofs
    return "".join(f"({p}, " for p in parts) + "only" + ")" * len(parts)


BEGINS = {
    "deposit": "(db 4 ≡ 0) db (pull c.self c.caller c.arg (locked db)) (locked db) (depositEnd c db)",
    "redeem": "((db 4 ≡ 0) × redeemOK c (locked db)) db (pay c.caller (quote c.arg (db 0) (db 1)) (burnt c db))"
    " (burnt c db) (redeemEnd c db)",
    "lend": "((db 4 ≡ 0) × lendOK c db) db (pay c.caller c.arg (locked db)) (locked db) (lendPaid c db)",
}


def sources(records, idents):
    """The checked MIR: that it is what Rattle wrote, and what it does."""
    text = []
    for name, data in records.items():
        head, result, ops = accessors.decode(data, idents)
        prover = Source(name, f"{name}Flow", f"Begins {BEGINS[name]}", ops, HINTS)
        goal, sel = prover.goal, SELECTORS[name]
        mine = list(SELECTORS).index(name)
        cases = ["(λ d. absurd (omega (form, d)))"] * len(SELECTORS)
        cases[mine] = "(λ d. it.0 (omega d))"
        text.append(f"""
{prover.definitions()}
abbrev pub {name}Record : ℕ
{name}Record = {le(data)}
pub {name}Wire : recordOf {head} {int.from_bytes(data[:head], "little")} {result} {name}Flow0 ≡ {name}Record
{name}Wire = refl
pub {name}Source : (c : Call) → (db : Store) → {goal} (source {name}Flow0 c db)
{name}Source c db =
 {prover.prove()}
pub {name}Typed : Typed {name}Flow0 kinds
{name}Typed = {typed(ops)}
-- The compiled Rattle runtime does what the checked source does.
pub {name}Refines : (c : Call) → (db : Store) → Separate c.keccak → c.size < 2 ^ 64 → c.caller < 2 ^ 160 →
  Asks c {sel} 36 → invoke rattleImage c db ≡ source {name}Flow0 c db
{name}Refines c db sep small who form =
  let it = {name}Source c db in
  agree c db (invoke rattleImage c db) (source {name}Flow0 c db) (rattleMeets c db sep small who)
    ({", ".join(cases)}, (λ d r l. it.1 (λ ok. {"drl"[mine]} (omega (form, ok)))))
pub {name}Followed : (c : Call) → (v : ledger.Ledger) → (db : Store) → Env c → c.size < 2 ^ 64 → Stored c.keccak v db →
  Asks c {sel} 36 → Agrees c.keccak c.self db (walk {name}Flow0 v (entry c)) (invoke rattleImage c db)
{name}Followed c v db env small st form =
  subst (Agrees c.keccak c.self db (walk {name}Flow0 v (entry c)))
    (sym ({name}Refines c db env.0 small env.1 form))
    (in-step c db env.0 {name}Flow0 kinds {name}Typed v db (entry c) (sizedEntry c env.1) st)
""")
    return "".join(text)


def numbered(idents):
    """Contracts.antt proves which number each contract has. They must be the MIR's."""
    text = (CRATE / "proofs/Contracts.antt").read_text()
    found = re.findall(r"^pub (\w+)-number : \w+\.(\w+)-contract\.id ≡ (\d+)$", text, re.M)
    want = {n: v for n, v in idents.items() if n != "Vault"}
    if {a: int(n) for a, b, n in found if a == b} != want or len(found) != len(want):
        raise ValueError("Contracts.antt numbers other functions")


def build(out, codes, records, idents):
    source, constants, paths = HEADER + preamble(), {}, {}
    theorems = ["separable", "agree", "equivalent", "in-step", "logged", "follows", "freshStored"]
    theorems += ["honestToken", "ordinary", "rattleRuns", "solidityRuns"]
    kinds = ("Meets", "Shut", "Serial", "Steady", "Funded", "Mirrored")
    theorems += [label + kind for label in codes for kind in kinds]
    for label, code in codes.items():
        text, leaves = claims(label, code)
        source += text
        constants[label + "Image"] = code
        paths[label] = len(leaves)
    shared = [SHARED / f"{n}.antt.in" for n in ("World", "Shares", "Source")]
    rest = "".join(p.read_text() for p in (*shared, *(BASE / f"{n}.antt.in" for n in FILES)))
    for name, ident in idents.items():
        rest = rest.replace(f"@{name}@", str(SELECTORS.get(name, ident)))
    for name, data in records.items():
        constants[name + "Record"] = data
        theorems += [name + x for x in ("Wire", "Source", "Typed", "Refines", "Followed")]
    finish(
        out,
        source + rest + sources(records, idents),
        codes,
        constants,
        theorems,
        paths,
        crate_files(),
    )


def compile_rattle(records, idents):
    parts = []
    for name, data in records.items():
        _, arity, ops = accessors.decode(data, idents)
        parts.append((SELECTORS[name], arity, ops))
    return accessors.emit(parts)


if __name__ == "__main__":
    records, idents = accessors.load("lockvault", list(SELECTORS))
    numbered(idents)
    codes = {"rattle": compile_rattle(records, idents), "solidity": solc(SOLIDITY)}
    build(Path(sys.argv[1]).resolve(), codes, records, idents)
