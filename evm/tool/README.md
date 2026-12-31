# The perch command

Write a contract in Rattle, and get a file that Foundry, ethers and other Solidity tools can deploy and call.

```sh
perch new counter
perch build counter
cd counter && forge test
```

The command is [bin/perch](../../bin/perch): put that folder on your PATH. It needs Python 3.11 or later, Foundry or solc, and Rattle's compiler in a container, which `make image` builds. If yours has another name than `perch`, or keeps the compiler elsewhere than in `/work/rattle`, say so in `RATTLE_CONTAINER` and `RATTLE_DIR`.

## A project

| File | Contents |
|---|---|
| `perch.toml` | The project's name, and the settings below |
| `interface/*.sol` | The functions, events and errors, as Solidity interfaces |
| `src/contract.rt` | The contract: `State`, `create`, and a function for each one in the interface |
| `src/abi.rt` | Made by the tool: finds the function that a call asks for, and encodes and decodes everything |
| `proofs/src/*.antt` | What is proved of the bytecode. `new` makes a small example |
| `out/NAME.json` | The ABI and the bytecode, in the format of Foundry's artifacts |

`perch.toml` has these settings:

| Setting | Meaning |
|---|---|
| `perch` | The version that the project is for, such as `"0.1"`. [Another one refuses it](../../VERSIONS.md), since its bytecode may differ |
| `interface` | The Solidity file, or a list of them |
| `contract` | The interface that the contract has |
| `constructor` | What the constructor takes, such as `"(address owner, uint256 supply) payable"` |
| `calls` | Interfaces of other contracts. Each gets a module: `src/i_other.rt` has a function for each one in `IOther` |
| `texts` | Fixed strings. `name = "A token"` gives `texts::name()` |
| `reasons` | Strings that a call reverts with, as Solidity's `require` does. `not_owner = "not owner"` gives `reasons::not_owner()` |
| `creates` | Other projects, built before, whose contracts this one can create. `pair = "../pair"` gives `codes::pair(env)` for `env.create` |
| `loose` | `true` to ignore surplus bits in arguments and answers, as Solidity did before 0.8. Otherwise the call is refused |
| `kept` | How many words `create` leaves after the code, for values that never change. `env.attached(i)` reads them, the last one first |
| `parts` | A contract for each part of a contract that is too large: see below |
| `remappings` | As in Foundry |

[The token](../token/src/contract.rt) is an ERC-20 with approval by signature. Two samples use everything that the tool supports: [one for lists](lists/src/contract.rt), and [one for the rest](test/src/contract.rt).

## Contracts in parts

Ethereum allows 24,576 bytes for a contract. A larger one can leave some of its functions to parts, which are contracts of their own and run on its storage, as Solidity's libraries do:

```toml
[parts]
supplying = ["supply", "withdraw"]
borrowing = ["borrow", "repay"]
```

The source stays one contract. `build` makes a file for each part, such as `out/NAMESupplying.json`. Deploy the parts first. The contract's code has a gap for each address, listed as Foundry lists those of libraries. This fills them, and writes `out/NAME.linked.json`:

```sh
perch link pool supplying=0x… borrowing=0x…
```

A part refuses to run at its own address. [Aave's pool](https://github.com/adshao/perch-protocols/blob/main/aave-v3/README.md) has four.

## Checks at run time

Rattle has no checks at run time, because its proofs make them needless. A contract without a proof would go on with a wrong number. So the compiler for the EVM checks that numbers fit, that no divisor is zero, and that indices are inside, and gives the same panics as Solidity. This includes `x as u32`, which Solidity cuts off without a word.

## Proofs

```sh
perch explain evm/token
perch prove evm/token
```

`explain` writes [what the contract does with any call](../lifter/README.md#from-a-program-to-rules) to `out/tree.txt`, whatever the compiler did. `prove` checks a project's own proofs in `proofs/src` about the bytecode that it has just made. They import `code` and `table` from `contract`, or `tree` and `every` from `reading`. [A loop](../lifter/README.md#limits-of-the-tree) needs a proof of its own in `proofs/loops`. With `--of FILE` it checks them for the bytecode in that file instead, [whatever compiler made it](../lifter/README.md#bytecode-of-other-compilers). Both kernels check them, along with all that they rest on.

[The token's rules](../token/proofs/src/Rules.antt) say what holds after any call, whoever makes it:

* The supply stays the same, and the balances of the accounts at hand add up to the same.
* A balance only goes down if its holder makes the call, or has allowed the caller that much.
* Balances, allowances and nonces that the call doesn't name stay as they are.

They assume that the places in storage of the accounts at hand differ, since a hash can't be proved to have no collisions. `python3 evm/token/plant.py` plants twelve mistakes in the token, and the proofs refuse each.

## Contracts of others

```sh
perch writers out/Payroll.json 0
```

This takes what Foundry or Hardhat writes for any contract. It names the functions that may change the word with this number in storage, and proves [that no other call does](../lifter/README.md#legs). `forge inspect NAME storage` has the numbers.

```sh
perch rules out/Payroll.json
```

This says who can send the contract's ether, make others act, run the code of others, destroy the contract, choose whom it calls, set what it keeps, or change who is let. It says too whether everybody's balances add up to the total or to the ether. It names the functions to look at, and proves [that no other call does](../lifter/README.md#rules-for-any-contract). With only the bytecode of a contract, `{"deployedBytecode": "0x…"}` will do. [Twelve contracts with known flaws](../lifter/README.md#contracts-with-known-flaws) show what it finds and what it doesn't.

## What isn't supported yet

* In an interface: functions as values, and an event's indexed structs and lists if they have parts of any length, such as `string[] indexed`. With `loose`, also lists of `bool` and of `bytes4` and its kin. The tool names the first one that it meets.
* In storage, a list takes at least a slot for each item. Solidity puts several small ones in a slot, so a `uint8[]` is laid out differently.
* Lists of strings, structs or lists cost more gas than Solidity's: up to 2.2 times as much in the samples.
* Verified source on block explorers, and a debugger that shows Rattle's lines.
* Proofs that start from the source. They start from the bytecode instead, as below.

## Tests

`bash evm/tool/check.sh` builds the samples twice, with and without optimization, and compares them with the same contracts in Solidity ([1](test/solidity/Sample.sol), [2](lists/solidity/Lists.sol)) on random calls, some of them damaged. `refused.py` sees that mistakes in a contract's types are refused, and `bytes.py` that [this version's bytecode](../../VERSIONS.md) hasn't changed.
