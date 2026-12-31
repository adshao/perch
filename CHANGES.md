# Changes to Rattle

Perch starts from [anthropics/rattle](https://github.com/anthropics/rattle) at commit 3237c1496bb7566637d2bacf51c67d8c984d4e56. [upstream/perch.patch](upstream/perch.patch) has every change to its files, and each source file that it changes says so near its top.

| Where | What changed |
| --- | --- |
| `rattle/compiler`, `rattle/logic`, `rattle/library`, `rattle/third_party/rust` | The integer types `u256` and `i256`, from the parser to the semantics and the proofs about them. No machine code is generated for them |
| `rattle/logic/typing/tests` | A test of the alignment of empty vectors, whose proof the new types affect |
| `antt` | A port to Apple Silicon, described in `antt/DOWNSTREAM.md`. `antt/Cargo.lock` has the matching dependency |

`skills/rattle` and `skills/antt` are copies from that repository. All else here is new.

## What was checked

On 21 December 2026 the changed compiler was built with the original one. Bazel then checked the logic, the contracts and proofs of the standard library (`core`, `alloc`, `std` and the crates below them), the compiler's `types` and `mir`, and the two contracts that `evm` had then with it. For both contracts it writes the same MIR file, byte for byte, as the original compiler.

The proofs of the compiler's other crates, and a complete bootstrap from this source, have not been run.
