# Perch

**Rattle for EVM smart contracts.**

[getperch.org](https://getperch.org) · [Guide](https://getperch.org/docs/) · [Skill for agents](skills/perch/SKILL.md)

[Rattle](https://github.com/anthropics/rattle) is a Rust-like language for code that comes with a mathematical proof. Perch brings it to the EVM, with a compiler, a contract library and proofs about the bytecode. You set the rules, and AI writes the code and the proofs. It has these goals:

- **Correctness**: a rule is proved of the EVM bytecode that runs on the chain, for every caller, every input and every state that it covers. Each proof says what it assumes.
- **Little to trust**: two independent kernels check each proof. The compiler, the scripts that search for proofs and the AI that writes them can all be wrong without a false rule passing.
- **For any contract**: new ones are written in Rattle, a language like Rust. For those in Solidity, also when they are on the chain already, the bytecode is enough.

We built Perch because formal verification is key to correct and safe code when AI writes most of it. AI writes faster than people can read, while contracts hold money and are hard to change once they are deployed. Tests cover the calls that somebody thought of. A rule such as “nobody else can lower your deposit” is short enough for a person to read, and a machine can check its proof. Such proofs used to take experts a long time. Now AI can write them.

> [!WARNING]
> This is a research prototype without a security audit. Don't use it as the only protection for funds.

## Three ways to use it

| You have | Command | You get |
| --- | --- | --- |
| Any contract's bytecode | `perch rules` | Who can send its ether, make others act, change who is let, or break its books, and a proof that no other call can |
| A rule and a contract, of any compiler | `perch prove --of` | A proof that the bytecode keeps the rule, or a refusal |
| An idea for a new contract | `perch new`, `build`, `prove` | A contract in Rattle, a language like Rust, as a file that Foundry and ethers can deploy, with proofs about it |

`perch rules` asks fixed questions, and most flaws are elsewhere. In two [blind tests](evm/lifter/BLIND.md) with ten contracts each that had lost money, it led to the flaw in two of the first ten and in none of the second. A good report doesn't mean that a contract is safe.

## Next to the tools you have

| | With Perch |
| --- | --- |
| Solidity | Keep it. Perch proves rules about the bytecode that it compiles to. For new contracts there is also Rattle |
| Foundry | Use both. Forge checks the calls that it tries, and Perch proves all of them |
| Certora, Halmos and others | The same kind of tool. Solvers do more by themselves and show an example when a rule is wrong. Perch has a written proof that two kernels check, so no solver has to be trusted |
| Audits | Use both. Auditors also see what no rule covers |

[The full comparison](https://getperch.org/docs/compare.html) says when another tool fits better.

## Start

You need [rustup](https://rustup.rs), Python 3.11 or later, [Foundry](https://getfoundry.sh) and 16 GB of memory.

```sh
git clone https://github.com/adshao/perch
cd perch
make tools                     # gets AnTT and builds it, in some fifteen minutes
export PATH="$PWD/bin:$PATH"

perch rules path/to/out/MyContract.json
```

To write contracts you also need Rattle's compiler. It runs in Docker, and building it takes hours (about 7 on a Mac with Apple silicon) and about 16 GiB of memory:

```sh
make image
perch new counter
perch build counter && (cd counter && forge test)
perch prove counter
```

[The guide](https://getperch.org/docs/) goes on from here. macOS on Apple Silicon and Linux on x86-64 are the intended hosts. Everything has been tested on the first. On Linux, the installation, `perch rules` and the proofs about the three vaults are checked on GitHub after each change.

## What was proved with it

[perch-protocols](https://github.com/adshao/perch-protocols) has proofs about the bytecode of contracts in use, such as Uniswap v4's PoolManager, PancakeSwap Infinity's Vault, SparkLend's pool and tokens, Lista's Moolah and Polymarket's exchanges. It also has Uniswap v2, v3 and v4, Morpho Blue and Aave v3's pool written in Rattle. Each says what is proved and what isn't.

This repository has four examples:

| Contract | Proved for every call |
| --- | --- |
| [Token with approval by signature](evm/token) | The supply and the sum of balances stay the same, and a balance only falls if its holder makes the call or has allowed the caller that much |
| [Share vault](evm/vault/README.md) | The version in Rattle and the one in Solidity meet one statement. The price of a share never falls |
| [Vault with many holders](evm/multivault/README.md) | The same, and holders never own more than exists, also with calls back from a hostile token |
| [Vault with flash loans](evm/lockvault/README.md) | The same for functions that call others and then go on. With an honest token, a loan can't leave it short |

Others have proved things about bytecode too, such as [EquiVM](https://arxiv.org/abs/2607.26306) for Uniswap v3, v4 and Morpho.

## What a proof takes for granted

* **The model of the EVM** is written by hand. It covers [every opcode](https://getperch.org/docs/evm.html) of the mainnet since Fusaka, but not yet the four that Glamsterdam adds. It does the same as [Ethereum's official tests](evm/lifter/README.md#ethereums-official-tests) in all 205,006 calls that were compared.
* **Gas** isn't in it. A proof says what is true of a call that ends. It doesn't say that a call goes through when it should.
* **Hashes** can't be proved to have no collisions. Each theorem says which ones it leaves out.
* **The rule** is yours. What nobody wrote down isn't checked.

[More on this](evm/lifter/README.md#what-it-says).

## Where things are

| Folder | Contents |
| --- | --- |
| [bin](bin), [evm/tool](evm/tool/README.md) | The `perch` command, and what it makes a project of |
| [evm/lifter](evm/lifter/README.md) | The model of the EVM, the proofs that turn bytecode into something to reason about, and the rules for any contract |
| [evm/compiler](evm/compiler/README.md), [evm/library](evm/library/src/lib.rt) | From Rattle to EVM bytecode, and the EVM as Rattle types |
| [evm/prover](evm/prover), [evm/export](evm/export) | What the vaults' proofs share, and Rattle's compiler in Docker |
| [skills](skills) | Guides for AI agents: Perch, Rattle and AnTT |
| [upstream](upstream) | Gets Rattle and AnTT, and [the changes to them](CHANGES.md) |

The programs that compile, search and write proofs aren't trusted. If one of them is wrong, the kernels refuse the proof.

## Checks

```sh
make check         # proves the vaults and tries to break the proofs: some minutes
make check-lifter  # the proofs about bytecode, which needs the compiler
make check-tool    # the command, the token and the compiler
```

## Rattle and AnTT

Perch is built on [Rattle](https://github.com/anthropics/rattle) and its proof assistant AnTT, which Anthropic published as an unmaintained research preview. Perch is independent of Anthropic, and not endorsed by it.

## Versions

Perch is at 0.1.0. A project names the version that it is for, so an update never changes its bytecode unasked. [VERSIONS.md](VERSIONS.md) has the rules and the changes.

## License

[Apache 2.0](LICENSE). [NOTICE](NOTICE) names the original authors. To report a flaw, see [SECURITY.md](SECURITY.md).
