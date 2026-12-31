# Share vault, from Rattle and from Solidity

This example asks whether a contract written in Rattle can be shown to do the same as an independent Solidity version without comparing bytecode text. The [Rattle vault](src/main.rt) compiles to 668 bytes and the [Solidity vault](solidity/Vault.sol) to 446 bytes with solc 0.8.30. One [statement](bytecode/Rules.antt.in) is proved of both, for every call and every storage state, and it leaves a single outcome for each call.

Run `make check-vault` to repeat the proof and the tests. It starts from the function records in [mir.json](mir.json). `make check-rattle` checks the Rattle source again and compares its records with that file.

## What the vault does

Storage slots 0, 1 and 2 hold total assets, total shares and the shares of a single holder. `deposit(uint256)` mints `amount * (shares + 1) / (assets + 1)` and `redeem(uint256)` pays `shares * (assets + 1) / (total + 1)`, both rounded down. Assets and shares stay below 2^64.

| Rule | Where it is proved |
| --- | --- |
| Assets per share never fall | `depositRules`, `redeemRules`, and the `fair` clause in Rattle |
| The caller loses less than one unit to rounding | `depositRules`, `redeemRules` |
| No accepted deposit mints zero shares and no accepted redemption pays zero | `depositOK`, `redeemOK` |
| Every other call reverts and changes nothing, including unknown selectors, short calldata and calls with value | `Vault` |

## The chain of evidence

1. Rattle proves the contracts in main.rt. Its default tactic closes all goals but one, which cites a lemma from [the specification](specs/Lib.antt).
2. [decode.py](bytecode/decode.py) decodes the two exported function records and emits a runtime. `depositWire` and `redeemWire` encode the decoded flows again and compare every byte of the records.
3. `depositSource` and `redeemSource` prove the statement of the [source semantics](bytecode/Flow.antt.in), in which overflow, underflow and division by zero have no valid result.
4. [symbolic.py](../prover/symbolic.py) walks each runtime and writes a proof term. `rattleMeets` and `solidityMeets` are checked against the [EVM fragment](../prover/Machine.antt.in). The walker is untrusted.
5. `depositRefines` and `redeemRefines` equate the Rattle runtime with its source. `equivalent` equates the two runtimes and `sameHistory` extends that to every finite sequence of calls.

Both AnTT kernels accept the 1,478 exported items. They refuse all 189 single changes to instructions and record bytes at the expected theorem. The proof also fails for six bugs planted in the Solidity source, and Rattle refuses a mint of one extra share at the `fair` clause.

## Compared with fuzzing

Foundry runs the same rules as properties, with 4,096 runs each, and compares the two runtimes on well-formed and raw calls. It caught the extra share at once. An off-by-one in the capacity check, which locks the vault for good after one exact amount, was harder. Each row below is three seeds of 50,000 runs per test.

| Fuzz setup | Off-by-one |
| --- | --- |
| No rule that the new state stays within the cap, amounts up to the free capacity | Missed by all three |
| With that rule, same amounts | Missed by all three |
| With that rule, amounts up to twice the free capacity | Found by all three |

The proof refused the same bug without a choice of input range. It still depends on the rule being stated, as fuzzing does.

| Warm call | Rattle gas | Solidity gas |
| --- | ---: | ---: |
| deposit | 2,615 | 1,614 |
| redeem | 2,515 | 1,685 |

The Rattle emitter keeps every register in memory, which explains most of the difference.

## What is not shown

* This is not a deployable vault. It has one holder, no caller check, no token transfer, no event and no constructor.
* The EVM fragment is handwritten. It leaves out gas, rejects unaligned memory and assumes calldata below 2^64 bytes. Nothing relates it to a reference EVM semantics.
* The source semantics restates the part of MIR that these functions use. It is not linked to Rattle's own semantics of MIR. The Rattle contracts and the shared statement are separate texts, so the chain above rests on step 3 and not on step 1.
* Python finds the two function records in Rattle's output and copies them to mir.json. The kernels check their content and not their position.
* solc's output is compared under `unchecked` arithmetic with explicit guards. Checked arithmetic adds panic paths that the walker has to prove unreachable, as it already does for division by zero.
* Loops are open, and Uniswap v4 and Aave need them. The [multi-holder vault](../multivault/README.md) adds callers, a mapping and a token.
