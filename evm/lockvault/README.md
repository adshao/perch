# Vault with flash loans, from Rattle and from Solidity

In the [vault with many holders](../multivault/README.md) a call to the token has to be a function's last step. Uniswap v4 and Aave cannot work that way: they call other code, and then check and record what it did. This vault does the same on a small scale. A deposit collects the tokens first, and only then reads the vault and mints shares. A redemption burns, pays, and then gives a lock back. A flash loan makes three calls in a row: `lend` pays the caller, tells it what it owes, and collects the loan with a fee.

The [Rattle version](src/main.rt) compiles to 1,438 bytes and the [Solidity version](solidity/Vault.sol) to 1,335 bytes with solc 0.8.30. One [statement](bytecode/Rules.antt.in) is proved of both and leaves a single outcome for each call. Run `make check-lockvault` to repeat the proof and the tests, and `make check-rattle` to check the Rattle source again.

## Why there is a lock

Rattle's `deposit` borrows the vault as `&mut Vault`. Its contract may rely on nobody else changing the vault while the function runs. On a blockchain that is false by default: during the call to the token, any code can call the vault again.

The lock in slot 4 makes it true. Each function refuses if the lock is taken, takes it, and gives it back at the end. The theorem `rattleShut` says what this achieves: **while the vault is locked, nothing that other code does changes its storage**, however often it calls and however deep those calls nest. So the vault finds after the call what it left before it, and Rattle's contracts, which know nothing of reentrancy, hold of the deployed bytecode.

Rattle checks that the lock is used. The functions that call others, `pull`, `pay` and `tell`, have `requires { v.old.lock ≡ 1 }`, so a function that calls out without the lock does not compile.

## The flash loan

The borrower gets the assets and is then called, so it can do anything with them, also call the vault. The usual attack is to pay the loan back as a deposit of one's own: the vault has its money again, and the attacker has shares for it. Here the lock refuses every such call. `lend` uses the total from before the loan, plus the fee, and `rattleShut` is why that number is still right after three calls to unknown code.

The caller has to be a contract with `onLoan(uint256,uint256)` that returns true, and it has to let the vault collect. The fee is a thousandth of the loan, rounded down, plus one. It goes to the holders, so a loan raises the price of a share.

## What is proved

| Theorem | Meaning |
| --- | --- |
| `rattleMeets`, `solidityMeets` | Each runtime does what the statement says, for every call, every storage state, any reply to each call and any storage found after it |
| `equivalent` | Both runtimes give the same outcome for each call |
| `rattleShut`, `solidityShut` | A locked vault's storage stays exactly as it is |
| `rattleSerial`, `soliditySerial` | Calls that overlap leave only storage that ordinary calls leave, one after another |
| `rattleSteady`, `soliditySteady` | Whenever other code can look, also during any of the three calls of a loan, holders own no more than exists, if they did at the start, and the assets per share have not fallen |
| `rattleFunded`, `solidityFunded` | With an honest token, the vault has at least the assets that it records whenever no call is open, if it did at the start. So a loan cannot leave it short |
| `depositRefines`, `redeemRefines`, `lendRefines` | The Rattle runtime does what its decoded source does |
| `in-step`, `depositFollowed`, `redeemFollowed`, `lendFollowed` | Reading and writing storage gives the same outcome as reading and writing the vault, also in the steps after a call |
| `logged` | The log that the Rattle functions keep grows by exactly the requests that go out, in their order |
| `rattleMirrored`, `solidityMirrored` | However calls overlap, storage then holds a vault that the functions in [Ledger.antt](proofs/Ledger.antt) leave, call by call |
| `rattleRuns`, `solidityRuns` | Every run with calls that overlap around one runtime is also one around the other |

Both AnTT kernels accept the 2,275 exported items. An honest token is one that does what it agrees to, and whose balance for the vault nothing else lowers, whoever is told of a loan. The other assumptions on the token, the hash and the world around the vault are those of the [vault with many holders](../multivault/README.md#calls-to-the-token). The files with those models are [shared](../prover/World.antt.in).

[Contracts.antt](proofs/Contracts.antt) proves that what Ledger.antt says of each function meets its contract in main.rt. A function that returns false after the call may leave the lock taken in Rattle's memory. The runtime then undoes the whole call instead, with the token's transfer, so storage is as it was.

## Checks on the proof

* All 494 single changes to instructions and record bytes are refused by both kernels at the expected theorem.
* The proof fails for fifteen bugs planted in the Solidity source. Foundry finds a concrete wrong result for each.
* The generator proves four correct rewrites of the Solidity source.
* Twenty mistakes are planted in the model, the code and contracts of main.rt and the function numbers. Three of them call others without the lock. The Rattle crate refuses all of them. The storage proof refuses the twelve that [mistakes.json](mistakes.json) names a theorem for.
* Foundry runs both runtimes through 4,096 random histories of 24 calls by four holders, the same again with an attacker that calls back during token calls, 4,096 random replies of the token, the same of a borrower, and 4,096 raw calls. In the test `testAttack` a borrower deposits, redeems and borrows again during its loan.

Random histories without calls back missed eight of the fifteen planted bugs.

| Planted bug | Random histories | Found by |
| --- | --- | --- |
| Let others in while the vault waits | Missed | An attacker that calls back |
| Never take the lock | Missed | An attacker that calls back |
| Open the lock before the payment | Missed | An attacker that calls back |
| Let a borrower back in during its loan | Missed | An attacker that calls back |
| Ignore a token that returns false | Missed | Random replies |
| Ignore a borrower that returns false | Missed | Random replies |
| Do not check the room after the collection | Missed | An example written for it |
| Do not check the room for the fee | Missed | An example written for it |
| The other seven | Found | |

| Warm call | Rattle gas | Solidity gas |
| --- | ---: | ---: |
| deposit | 26,409 | 26,469 |
| redeem | 26,158 | 26,266 |
| lend | 30,342 | 30,849 |

Most of this is the lock, which goes from 0 to 1 and back in storage. Transient storage would be cheaper, but the machine does not know those instructions yet.

## What is not shown

* **The number of calls is fixed.** `lend` always makes three. Uniswap v4 lets its caller make any number of swaps inside one `unlock` and then checks that all debts are settled. That needs loops or a statement about unfinished business between calls.
* A borrower cannot use the vault during its loan. Aave allows that. It would need a statement of what may change meanwhile, instead of a lock on everything.
* The statement is stricter than it has to be. It refuses three programs that behave the same because of the lock: one that pays before it burns, one that reads the vault before it collects, and one that reads the token's address only once for a loan. The first would show other contracts a wrong price if the vault let them read it during the call.
* The lock covers the vault's own functions. A second contract that shares its state would need the same lock.
* A vault that another contract finds locked refuses it, so nobody can deposit from within a callback. That is the price of this design.
* The limits of the [vault with many holders](../multivault/README.md#what-is-not-shown) apply here too, except for the one on the last step.
