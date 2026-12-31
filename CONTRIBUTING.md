# Contributing

Open an issue before a large change. For a small one, a pull request is enough.

* Before you write Rattle, read [skills/rattle/SKILL.md](skills/rattle/SKILL.md). Before you write AnTT, read [skills/antt/SKILL.md](skills/antt/SKILL.md).
* Run `make check`. After a change in `evm/lifter`, also `make check-lifter`. After one in `evm/tool`, `evm/compiler` or `evm/library`, also `make check-tool`. The last two need Rattle's compiler, so say so if you couldn't run them.
* A change of the compiler or its library that gives other bytecode needs [another version](VERSIONS.md). `make check-tool` stops without one.
* After a change in `evm/lifter/src`, every proof that rests on it has to be checked again, also those in [perch-protocols](https://github.com/adshao/perch-protocols).
* Never make a proof pass by weakening what it says. If a rule can't be proved, say so in the README next to it.
* If you add a rule, plant mistakes that it has to refuse, and add them to the project's `plant.py`.
* Proofs about other people's protocols belong in perch-protocols, where each folder has the license of its original.
* Changes to AnTT or Rattle go into [upstream/perch.patch](upstream/README.md).

What you contribute is under the [Apache License 2.0](LICENSE).
