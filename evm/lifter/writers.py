# SPDX-License-Identifier: Apache-2.0
"""Who can change a word of storage, of any contract.

python3 evm/lifter/writers.py ARTIFACT.json WORD [--out FOLDER] [--jobs N]

An artifact is what Foundry or Hardhat writes for a contract, with `abi` and `deployedBytecode`. This names the functions
that may change the word with this number, and proves that no other call does: `src/Kept.antt` says exactly what that means.
Both kernels check the proof. The contract may have loops, call others, and come from any compiler.
"""

import argparse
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
import rules  # noqa: E402
from score import certificate  # noqa: E402

KEEPS = """from contract use table
from lifter.Cases use judge_all
from lifter.Kept use any_to, calls_to, checks_by, facts_of, no_bytes, to_others, too_short
from lifter.Legs use Post, first_leg, leg_from
from lifter.Terms use atom, duo, input, num, reply, uno
from Prim.Native.Nat use ℕ
from std.Bool use Bool, true
from std.List use List, [], ◌∷◌
from std.Option use none, some

"""
PROOF = f"""-- Made by `lifter/writers.py`: only {{who}} may change word {{word}} of storage.
{legs.START}
-- The data whose hashes the proof may take for inputs of the run, of all its legs.
abbrev pub hashable : List Data
hashable = {{data}}[]

-- The posts of each part of the proof, with what it knows of the call.
abbrev pub proofs : List (List Post × Facts)
proofs = {{proofs}}[]

mod _ {{{{Rest : Type 0}}}} (O : Outside Rest) (C : Call) (ord : Ordinary O C) (c : Chain Rest) (w : Words c) (same : Kept_by {{word}} O) where
  -- What the run hashes, of which the proof speaks: the data in `hashable` in the scenes of the legs of `proofs` where this run
  -- comes.
  abbrev pub inputs : ℕ → ℕ → Type 0
  inputs = Hashed_any O C ord c w code table {{fuel}} hashable proofs
{{lemmas}}
  -- Whatever a call does, if it is to none of those left out, then once it ends the word is what it was before, or the run
  -- gives an example of an input of `inputs` whose hash is almost this word's number. Calls that others make in between are
  -- such calls too, which is why that is asked of them.
  pub kept : {{but}}To_none (left_out functions) C → (m : ℕ) → (o : Ending Rest) → run (evm O C) code m (at 0 [] (begun O C c)) ≡ ended o → Leaves O {{word}} inputs c o
  kept = {{whole}}
"""


def options(parser):
    parser.add_argument("artifact", type=Path)
    parser.add_argument("word", type=int)
    parser.add_argument("--out", type=Path, help="keep the certificate and the proof in this new folder")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))


def writers(a):
    """Name the functions that may change the word, and prove the rest. A ValueError says that this failed."""
    explain.STEPS, explain.SECONDS = 40_000_000, 3600
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(a.jobs) as pool:
        out = (a.out or Path(t)).resolve()
        out.mkdir(parents=True, exist_ok=not a.out)
        code, functions = certificate(a.artifact, out / "certificate")
        found = legs.Legs(out / "certificate", out / "legs", code, [f[1] for f in functions], pool, rest=True)
        keeps = legs.Asked(found, out / "keeps", pool).ask(
            KEEPS, lambda x: f"found : List Bool\nfound = {x}[]\n",
            lambda leg, posts, tree: (lambda n: f"(judge_all true ((checks_by (λ _. true) {a.word}).ends {n}) ((checks_by (λ _. true) {a.word}).leaves {n} 0) [] {tree})")(int(leg[0] != "call")),
        )  # fmt: skip
        may = {n for n in (*found.functions, legs.OTHERS, legs.SHORT) if n in found.deep or any(keeps.get(leg) != "true" for leg in found.of(n))}
        named = [f for f in functions if f[1] in may]
        for signature, _, _ in named:
            print(f"{signature} may change word {a.word}", flush=True)
        # The data whose hashes the proof may take for inputs of the run.
        said = legs.Asked(found, out / "keeps", pool).ask(
            KEEPS + "from lifter.Entries use tree_data\nfrom lifter.Terms use Data\n", lambda x: f"found : List (List Data)\nfound = {x}[]\n", lambda leg, posts, tree: f"(tree_data {tree})"
        )  # fmt: skip
        data = list({rules.written(d): d for ds in said.values() for d in ds or ()}.values())
        shutil.rmtree(out / "legs")
        shutil.rmtree(out / "keeps")
        if may & {legs.OTHERS, legs.SHORT}:
            raise ValueError("a call that names no function of the interface may change it")

        def rule(name, i):
            return f"kept-rule O C ord c w code table table-right closed posts{i} {found.fuel} {a.word} hashable refl same proofs {i} {found.calls(name)} refl refl"

        names = [n for n in (*found.functions, *found.rest) if n not in may]
        text = PROOF.format(
            data=rules.listing(data), proofs=legs.written(f"(posts{k}, facts_of {found.calls(n)})" for k, n in enumerate(names)), fuel=found.fuel,
            who=", ".join(f[0] for f in named) or "nobody", word=a.word,
            uses="from lifter.Kept use Kept_by, Leaves, facts_of, kept-rule\nfrom lifter.Legs use Hashed_any\nfrom lifter.Places use Facts\nfrom lifter.Terms use Data\n" + rules.brought(data), open="".join(f"\n--   {f[1]} is {f[0]}" for f in named) or " none",
            **legs.by_calls(found, may, lambda name, i: "", rule, f"Leaves O {a.word} inputs c o"),
        )  # fmt: skip
        certify.library(out / "proof", "proof", text, contract=out / "certificate")
        certify.elaborate(out / "proof")
        certify.judge(out / "proof", "Lib", out / "kept.core.antt")
        print(f"No other call changes it: proved for all {len(code):,} bytes, in {len(found.found)} legs. Both kernels accept the proof.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options(parser)
    try:
        writers(parser.parse_args())
    except ValueError as e:
        sys.exit(f"not proved: {e}")
