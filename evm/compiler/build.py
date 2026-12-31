# SPDX-License-Identifier: Apache-2.0
"""Compile a contract's MIR to its runtime bytecode.

The entry function takes `&mut Env` and, if the contract has storage, `&mut` its
struct, whose fields start at slot 0. It gives `Ok` with what to return or `Err`
with what to revert with. A constructor takes the same, and gives `Ok` with the
words that `Env::attached` finds after the contract's code.
"""

import argparse
import sys
from pathlib import Path

sys.path += [str(Path(__file__).resolve().parent.parent / folder) for folder in ("prover", "tool")]

import emit
import records
import stack
from improve import improve
from lower import Function, Program
from mir import require


def start(program, name, creates=False, part=False):
    """The code around an entry. A constructor's gives the contract's code, with the bytes after it.

    A part of a contract only runs for the contract, so it refuses to run at its own address, which is after its code."""
    require(name in program.names, f"no function {name}")
    inner = program.instance(program.names[name], ())
    f = next(f for f in program.functions.values() if f.name == inner)
    require(f.results == 2, f"{name} doesn't give a Result of bytes")
    outer = Function("start", [], 0)
    tag, out, to = outer.fresh(3)
    data = [("ADD", 32, ("r", out)), ("MLOAD", ("r", out))]
    outer.body = [
        ("call", inner, [0] * len(f.params), [tag, out]),
        ("if", ("r", tag), [("stop", "REVERT", *data)], []),
    ]
    size = ("code", "size")
    if part:
        outer.body[:0] = [
            ("do", "CODECOPY", 0, ("SUB", ("CODESIZE",), 32), 32),
            ("if", ("EQ", ("ADDRESS",), ("MLOAD", 0)), [("stop", "REVERT", 0, 0)], []),
        ]
    if creates:
        outer.body += [
            ("set", to, ("FREE",)),
            ("do", "CODECOPY", ("r", to), ("code", "start"), size),
            ("do", "MCOPY", ("ADD", ("r", to), size), *data),
            ("stop", "RETURN", ("r", to), ("ADD", size, data[1])),
        ]
    else:
        outer.body.append(("stop", "RETURN", *data))
    return {g.name: g for g in program.functions.values()} | {"start": outer}


def emitter_for(crates, name, better=True, runtime=None, backend=stack, checked=True, embedded=b"", kept=None):
    """`runtime` is for a constructor: what it creates. `embedded` is what `Env::embedded` finds. `kept` is for a part
    of a contract: how many words the contract keeps after its code."""
    functions = start(Program(*crates, checked=checked, kept=kept), name, runtime is not None, kept is not None)
    if better:
        functions = improve(functions, "start")
    make = backend.StackEmitter if better and backend is stack else emit.Emitter
    return make(functions, "start", runtime or embedded)


def compile_entry(crates, name, better=True, runtime=None, backend=stack, checked=True):
    emitter = emitter_for(crates, name, better, runtime, backend, checked)
    return emitter.functions, emitter.run()


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("entry", help="the function that the contract runs, such as v4::manager::main")
    a.add_argument("crates", nargs="+")
    a.add_argument("--creates", help="its constructor, for code that puts the contract on the chain")
    a.add_argument("--output")
    a.add_argument("--plain", action="store_true", help="skip every improvement")
    a.add_argument("--unchecked", action="store_true", help="leave out the checks that a proof makes needless")
    a = a.parse_args()
    crates = [records.crate(Path(p).read_bytes()) for p in a.crates]
    code = compile_entry(crates, a.entry, not a.plain, checked=not a.unchecked)[1]
    print(len(code), "bytes")
    if a.creates:
        code = compile_entry(crates, a.creates, not a.plain, code, checked=not a.unchecked)[1]
        print(len(code), "bytes with the constructor")
    if a.output:
        Path(a.output).write_text(code.hex())
