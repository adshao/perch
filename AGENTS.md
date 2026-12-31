# Working with this repository

Perch proves what smart contracts do, from their EVM bytecode. Contracts are written in Rattle, a language like Rust, or in Solidity. Proofs are written in AnTT, a proof assistant. Rattle isn't Rust, and AnTT is neither Lean nor Agda, so read the matching skill first.

| To | Read |
|---|---|
| Use the `perch` command, write a contract for the EVM, or prove a rule about one | [skills/perch/SKILL.md](skills/perch/SKILL.md) |
| Write Rattle (`.rt` files) | The same, and [skills/rattle/SKILL.md](skills/rattle/SKILL.md) for the language |
| Write AnTT (`.antt` files) | [skills/antt/SKILL.md](skills/antt/SKILL.md) |
| Change the model of the EVM or the proofs about bytecode | [evm/lifter/README.md](evm/lifter/README.md) |

* `make tools` gets AnTT into `antt/` and builds it. `rattle/`, `antt/` and `x86-model/` come from [upstream](upstream/README.md): don't edit them in place.
* Rattle's compiler runs in a Docker container named `perch`, or as `RATTLE_CONTAINER` says. Building it takes hours, so look for one with `docker ps -a` first.
* Never make a proof pass by weakening its statement. If something can't be proved, say so.
* [CONTRIBUTING.md](CONTRIBUTING.md) says which checks to run.
