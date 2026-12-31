# Versions

A proof is about bytecode. So a project names the version of Perch that it was written for, and an update never changes its bytecode without being asked:

```toml
perch = "0.1"
```

* **Versions with the same first two numbers**, such as 0.1.0 and 0.1.3, compile the same source to the same bytes. Proofs go on holding.
* **When the second number goes up**, the bytecode may differ. To move a project, change the line, and run `perch prove` again. A proof may need changes. It can't hold wrongly: the kernels read the new bytecode.

`evm/tool/bytes.py` compares what the projects in this repository compile to with [bytes.json](evm/tool/bytes.json), and stops if the bytes change while the version doesn't. Only these projects are compared, so tell us if another one changes.

Each file in `out` says under `perch` how it was made: the version, the commit of Rattle's compiler with the hash of the changes to it, whether `--plain` was used, and the hash of the source. `rattle` is null if the container wasn't made by `make image`. `perch --version` gives the same numbers.

Each release has a tag, such as `v0.1.0`. To make an old contract again, check out its tag. The tag also has the commit of Rattle's, the changes to it, and the versions of Bazel and Rust for the image.

## 0.1.0, not released yet

The first version.

* The commands `new`, `build`, `explain`, `prove`, `link`, `writers` and `rules`.
* In interfaces: lists of any type, also of strings, structs and other lists, and lists of a fixed length.
* For every opcode of the mainnet that a contract can use, a function in the library. `CALLCODE`, `PC` and `MSIZE` have none.
* In storage: `Packed`, for small numbers that share a slot.
