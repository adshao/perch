# Vault with many holders, from Rattle and from Solidity

This extends the [share vault](../vault/README.md) to any number of holders, with the caller as holder, a mapping, transfers and a real token. A deposit collects tokens with `transferFrom` and a redemption pays them out with `transfer`. The [Rattle version](src/main.rt) compiles to 1,124 bytes and the [Solidity version](solidity/Vault.sol) to 1,032 bytes with solc 0.8.30. One [statement](bytecode/Rules.antt.in) is proved of both and leaves a single outcome for each call.

Run `make check-multivault` to repeat the proof and the tests. It starts from the function records in [mir.json](mir.json). `make check-rattle` checks the Rattle source again, compares its records with that file and plants the mistakes in the crate.

## What is proved

| Theorem | Meaning |
| --- | --- |
| `rattleMeets`, `solidityMeets` | Each runtime does what the statement says, for every call and every storage state |
| `equivalent`, `sameHistory` | Both runtimes give the same outcome for each call, with the same request to the token and the same reaction to any reply. They leave the same storage after any finite list of calls by any callers |
| `rattleSolvent`, `soliditySolvent` | From empty storage, after any such list, the shares of any set of different holders add up to no more than the supply |
| `keepsPrice` | No call lowers the assets per share |
| `depositRefines`, `redeemRefines`, `transferRefines` | The Rattle runtime does what its decoded source does |
| `rattleMirrors`, `solidityMirrors` | After any such list, storage holds the vault that the functions in Ledger.antt leave, call by call |
| `in-step` | For every flow of accessor calls, reading and writing storage gives the same outcome as reading and writing the vault |
| `rattleSerial`, `soliditySerial` | Whatever the token and other contracts do during a call, the storage that anyone can read is one that ordinary calls leave, one after another |
| `rattleSteady`, `soliditySteady` | At every such moment holders own no more than exists, if they did at the start, and the assets per share have not fallen |
| `rattleFunded`, `solidityFunded` | With an honest token, the vault has at least the assets that it records whenever no call is open, if it did at the start |
| `rattleMirrored`, `solidityMirrored` | At every such moment, storage holds a vault that calls of the functions in Ledger.antt leave |
| `rattleRuns`, `solidityRuns` | Every run with calls that overlap around one runtime is also one around the other |
| `ordinary` | The model of overlapping calls includes every ordinary list of calls, if the token can always agree and the vault is not among the callers |

The theorems hold for calls with an address below 2^160 as caller and less than 2^64 bytes of calldata. Both AnTT kernels accept the 2,169 exported items.

## Calls to the token

Another contract that the vault calls can call back before the first call is done. This is called reentrancy, and a vault that pays before it writes can be made to pay twice.

In the [machine](../prover/Machine.antt.in) a call ends the run with `asked`: the request, the storage at that moment, and what the program does with any reply and any storage that it finds afterwards. Two programs are equal only if they agree on all three. [Rules.antt.in](bytecode/Rules.antt.in) states them for the vault. All writes come first. The call goes to the address in slot 3 without value. If it fails, everything is undone and the token's error is passed on. If it succeeds, it must return at least 32 bytes whose first word is 1, or everything is undone.

[The shared World.antt.in](../prover/World.antt.in) says what may happen around the vault. While it waits, any code may call it any number of times, those calls may wait and be interrupted too, and tokens may move. `every-run` proves a relation for all such runs from one rule for each kind of step. [Reenter.antt.in](bytecode/Reenter.antt.in) uses it for the theorems above. They also cover what another contract reads while a call is open. In that window a deposit is already recorded and not yet paid, so only the price and the shares are safe to read, and the tokens held can be less than the assets recorded.

`Honest` is what the last theorem assumes of the token. If it agrees to collect `n`, the vault gets at least `n`. If it agrees to pay `n`, the vault loses at most `n`. Nothing else can lower the vault's balance. A token that keeps a fee on transfers is not honest, and the theorem says nothing about it. `honestToken` shows that the assumption can be met. The other theorems hold for any token.

In Rattle a request is the last step of a function. On the CPU, `pull` and `pay` add it to a log. The EVM backend turns it into the call. [Contracts.antt](proofs/Contracts.antt) proves which request each function logs, and `Logged` in Lands.antt.in ties that entry to the request that goes out.

## From storage back to the Rattle contracts

In Rattle, holdings are a log in a `Vec`, and the latest entry of a holder counts. In the runtime they are a mapping. Two proofs join the two views, and both compile [Ledger.antt](proofs/Ledger.antt) and [the specification](specs/Lib.antt), which say what each accessor and each function does to a vault.

1. [Contracts.antt](proofs/Contracts.antt) is part of the Rattle crate, so Rattle's build checks it. It cites the contracts that Rattle generates from main.rt. The contract of each accessor leaves it exactly the behavior in Ledger.antt. What `deposit`, `redeem` and `transfer` do there meets every clause of their contracts, both when they return true and when they return false. The log itself can differ from that of main.rt, which writes nothing when a holder sends to oneself, but every holder has the same shares.
2. [Storage.antt.in](bytecode/Storage.antt.in) defines `Stored`: slots 0 and 1 hold the totals, and the slot of each address holds what the log says. Every write of an accessor keeps this. [Lands.antt.in](bytecode/Lands.antt.in) shows that each call to either runtime moves storage as Ledger.antt moves the vault.

Together they say that the bytecode meets the contracts written in main.rt. This path does not use the restated source semantics. It holds for solc's output too, since it starts from the shared statement.

[Walk.antt.in](bytecode/Walk.antt.in) covers the compiler's step. `in-step` is proved once for every flow, so a new function needs no new proof of it. It also has the kernels check the kind of each operand register.

## The hash assumption

The model treats KECCAK256 as an unknown function of the address and the slot number. `Separate` assumes that different addresses get different slots and that no address gets one of the slots 0 to 3. It is a hypothesis of each theorem that needs it, not an axiom, and `separable` shows that some function meets it. `solidityMeets` holds without it. The Rattle runtime needs it because its transfer reads the receiver before it debits the sender. The theorems about all holders need it too.

## Sending to oneself

A transfer that reads both balances before it writes mints shares when sender and receiver are the same. The Rattle version returns early in that case. The Solidity version debits first and then reads the receiver again. The two are proved equal.

## Checks on the proof

* All 374 single changes to instructions and record bytes are refused by both kernels at the expected theorem.
* The proof fails for nine bugs planted in the Solidity source, including the transfer above and a payment before the writes. Foundry finds a concrete wrong result for each, so these are real violations and not limits of the proof generator.
* The generator proves four correct rewrites of the Solidity source. One reads both balances first and handles the transfer to oneself. The others swap two writes, keep the token's answer in a variable, and read the token's address before the writes. An earlier generator refused three of them.
* Thirteen mistakes are planted in the model, the specification, the contracts of main.rt and the function numbers. The Rattle crate refuses all thirteen. The storage proof refuses the eight that touch its files, each at the theorem named in [mistakes.json](mistakes.json).
* Foundry runs both runtimes through 4,096 random histories of 24 calls by four holders, the same again with an attacker that calls back during token calls, 4,096 random replies of the token, and 4,096 raw calls.

Random histories without calls back missed two of the nine planted bugs.

| Planted bug | Random histories | Found by |
| --- | --- | --- |
| Pay out before the writes, the classic reentrancy bug | Missed | An attacker written for it, and random calls back |
| Ignore a token that returns false | Missed | Random replies |
| The other seven | Found | |

So fuzzing finds both once someone thinks of the attack and writes the hostile contract. The proof refused them without one.

| Warm call | Rattle gas | Solidity gas |
| --- | ---: | ---: |
| deposit | 6,106 | 6,205 |
| transfer | 1,789 | 1,742 |
| redeem | 5,942 | 6,094 |

The measurement includes the call from the test contract and the test's token. It is not comparable with the table for the first vault.

## What is not shown

* **The world around the vault is a model.** The shared World.antt.in is handwritten, like the machine. It assumes that only the vault's own code changes its storage, that a call that reverts takes back all that happened in it, and that the vault is never its own caller, which holds if its token is another contract. Replies are taken to be shorter than 2^64 bytes.
* A request has to be the last step of a function. The [vault with a lock](../lockvault/README.md) goes on working after the reply.
* Some tokens return nothing from a transfer. Both versions refuse them, as Solidity's plain interface does.
* Nothing sets the token's address. The theorems start from a storage that has it in slot 3.
* **No single kernel run holds both proofs.** Rattle's build checks one and AnTT's kernels the other. What joins them is that both compile the same two files. The host replaces the import of Rattle's prelude by the same names from the standard library, and Python does that replacement.
* An address is the pair `(u128, u32)` in Rattle and one word in the runtime. `person` in Storage.antt.in fixes the translation, with the low 128 bits first. It is part of the statement.
* Python reads the signature and local types of each record. The kernels compare their bytes and check how registers are used, but not that the signature means what Python says. Only `in-step` and the `Refines` theorems depend on this.
* The function numbers in Contracts.antt are proved to be those of the contracts. Python compares them with the numbers in the exported MIR.
* The Rattle contracts say what a call leaves behind, and not when it has to succeed. The shared statement says that.
* The invariant bounds the holders' shares by the supply. It does not say that they are equal, although the Foundry histories check that for four holders.
* The limits of the [first vault](../vault/README.md#what-is-not-shown) apply here too: no events or constructor, a handwritten EVM fragment without gas, and source semantics that are not linked to Rattle's own semantics of MIR.
