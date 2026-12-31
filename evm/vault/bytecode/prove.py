# SPDX-License-Identifier: Apache-2.0
"""Prove that vault runtimes meet Rules.antt.in for every state and amount."""

import sys
from pathlib import Path

import decode
from core import ROOT, SHARED, finish, solc
from mir import one, pinned
from symbolic import FlowProver, Prover, le

BASE = Path(__file__).resolve().parent
SOLIDITY = ROOT / "evm/vault/solidity/Vault.sol"
SELECTORS = {"deposit": 0xB6B55F25, "redeem": 0xDB006A75}
PAID = "((c.arg * ((db 0) + 1)) / ((db 1) + 1))"
# Omega does not find the one nonlinear fact by itself.
HINTS = {PAID: [(f"{PAID} ≤ db 0", "redeem-funded (db 0) (db 1) c.arg omega")]}


def claims(label, code):
    """One theorem for a runtime, over every call and every state."""
    prover = Prover(code, f"{label}Image", "Vault c db", HINTS)
    body = prover.prove(list(SELECTORS.values()))
    text = f"""
abbrev pub {label}Image : ℕ
{label}Image = {le(code)}
pub {label}Meets : (c : Call) → (db : Store) → c.size < 2 ^ 64 → Vault c db (invoke {label}Image c db)
{label}Meets c db f0 =
 {body}
"""
    return text, prover.leaves


def sources(records):
    """Bind each MIR record to a decoded flow and prove the flow's statement."""
    text = [p.read_text() for p in (SHARED / "Source.antt.in", BASE / "Flow.antt.in")]
    for name, data in records.items():
        types, ops = decode.decode(data)
        goal = f"Meets ({name}OK db n) (delivered ({name}To db n) 1) db"
        paid = PAID.replace("c.arg", "n")
        hints = {paid: [(f"{paid} ≤ db 0", "redeem-funded (db 0) (db 1) n omega")]}
        prover = FlowProver(f"{name}Flow", goal, ops, hints)
        stack = "nil"
        for x in reversed(types):
            stack = f"(push {x} {stack})"
        text.append(f"""
{prover.definitions()}
abbrev pub {name}Record : ℕ
{name}Record = {le(data)}
pub {name}Wire : record3 {stack} {name}Flow0 ≡ {name}Record
{name}Wire = refl
pub {name}Source : (db : Store) → (n : ℕ) → {goal} (source {name}Flow0 db n)
{name}Source db n =
 {prover.prove()}
""")
    return "".join(text)


def statement():
    parts = [SHARED / "Machine.antt.in", BASE / "Rules.antt.in"]
    parts += [SHARED / "Prices.antt.in", BASE / "Follows.antt.in"]
    return "".join(p.read_text() for p in parts)


def build(out, codes, records):
    source, paths, constants = statement(), {}, {}
    theorems = ["depositRules", "redeemRules", "agree"]
    for label, code in codes.items():
        text, leaves = claims(label, code)
        source += text
        paths[label] = len(leaves)
        constants[label + "Image"] = code
        theorems.append(label + "Meets")
    source += sources(records)
    link = (BASE / "Link.antt.in").read_text()
    for name, data in records.items():
        link = link.replace(f"@{name}@", str(SELECTORS[name]))
        constants[name + "Record"] = data
        theorems += [name + x for x in ("Wire", "Source", "Refines")]
    theorems += ["equivalent", "sameHistory"]
    finish(out, source + link, codes, constants, theorems, paths)


if __name__ == "__main__":
    items = pinned("vault")
    records = {n: one(items, "fn", "vault::" + n).data for n in SELECTORS}
    rattle = decode.emit([(SELECTORS[n], decode.decode(d)[1]) for n, d in records.items()])
    codes = {"rattle": rattle, "solidity": solc(SOLIDITY)}
    build(Path(sys.argv[1]).resolve(), codes, records)
