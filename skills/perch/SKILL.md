---
name: perch
description: Formal verification of smart contracts for the EVM with Perch. Write down rules and prove that no call can break them, write contracts, and analyse those that exist. Use for the perch command, perch.toml, contracts in Rattle (.rt) that become EVM bytecode, questions such as who can send a contract's ether, and AnTT proofs about bytecode, also of Solidity contracts.
license: Apache-2.0
---

# Perch

Perch is a language and a prover for EVM smart contracts. You write the code and the proof, and people read the rule. It proves rules about Solidity contracts too. You write down the rules that a contract must keep, and prove that its EVM bytecode keeps them in every call. Two kernels check each proof, so nobody has to trust the compiler or the scripts. Paths here start at the root of Perch's repository.

Choose by what you have:

| Task | Do | Needs Rattle's compiler |
|---|---|---|
| Look at any contract, also one in Solidity | `perch rules ARTIFACT` | no |
| Ask who may change one word of storage | `perch writers ARTIFACT WORD` | no |
| Write a new contract | `perch new`, `build`, `forge test` | yes |
| Prove a rule about it | `perch explain`, then `perch prove` | yes |
| Prove a rule about deployed bytecode | `perch prove FOLDER --of runtime.hex` | no |

## Set up

```sh
git clone https://github.com/adshao/perch && cd perch
make tools                      # gets AnTT and builds it: some fifteen minutes
export PATH="$PWD/bin:$PATH"
docker ps -a                    # is there a container with Rattle's compiler already?
```

You need rustup, Python 3.11 or later, and Foundry. Only `make image` gives Rattle's compiler. It takes hours and 16 GiB of memory, so **ask before you start it**. If a container has it under another name or in another folder, set `RATTLE_CONTAINER` and `RATTLE_DIR`.

## Look at a contract

```sh
forge build
perch rules out/Bank.sol/Bank.json             # [--word N] [--jobs N] [--out FOLDER]
```

The artifact is what Foundry or Hardhat writes. With only bytecode, `{"deployedBytecode": "0x…"}` will do. Give the implementation's code and not the proxy's.

Read the report like this:

- `nobody by any other call: proved` is a theorem about every call but those named above it.
- `maybe anybody: f(…)` is not a flaw. It means that a person has to read `f`. Many good functions are named.
- `The sum of all entries in the mapping at word N changes as the ether …` with `maybe not in: f(…)` often matters most: see whether `f` pays before it writes, forgets a side, or counts twice.
- A line that is missing says nothing. The tool found no such books, and doesn't claim that there are none.
- It asks only these questions. It knows nothing of prices, debts or what the contract is for. Never report "safe" because the report is clean.

It takes seconds for a small contract and up to half an hour for one like Uniswap's. It leaves processors and memory free by itself: all commands that run at the same time share one limit on large proofs, one for each 16 GiB. `--jobs` sets how many searches run at once.

## Write a contract

`perch new counter` makes a project that builds, passes its tests and has a proof. Change it in this order:

1. `interface/*.sol`: functions, events and errors, in Solidity. Update `interface` and `contract` in `perch.toml`.
2. `src/contract.rt`: `pub struct State`, `create`, and one function for each in the interface, in snake case.
3. `perch build`, which also writes `src/abi.rt`. Never edit that file.
4. `test/*.t.sol`, then `forge test`.

```rattle
use crate::abi::{errors, events, reasons};
use evm::{Address, Bytes, Env, Map, Outcome, Slot, U256};

pub struct State {
    pub balances: Map<Slot>,
}

pub fn withdraw(env: &mut Env, state: &mut State, amount: U256) -> Outcome<()> {
    let who = env.caller();
    let balance = state.balances.at_mut(who.bits());
    let has = balance.get();
    if has < amount {
        return Err(errors::too_much(has, amount));
    }
    balance.set(has - amount);
    if !env.call(state, who, amount, &Bytes::new(0)) {
        return Err(reasons::not_paid());
    }
    events::withdrawn(env, who, amount);
    Ok(())
}
```

- Each function takes `env: &mut Env`, then `state`, then its arguments. `state` is `&State` for `view` and `pure`, else `&mut State`.
- `Err(…)` undoes the call. `?` passes on the error of another function.
- `+ - * / %`, `[i]` and `as` are checked and give Solidity's panics. `as` refuses what doesn't fit and never cuts off. To let numbers wrap, write `wrapping_add` and its kin.
- A function pays no attention to ether unless the interface says `payable`; the others refuse it.
- Write storage before `env.call`: whoever is called can call back.

[references/library.md](references/library.md) has the types, storage, calls and `perch.toml`. [examples/safe](../../examples/safe) is the whole of this example, [evm/token](../../evm/token) an ERC-20, and [evm/tool/test](../../evm/tool/test/src/contract.rt) and [evm/tool/lists](../../evm/tool/lists/src/contract.rt) use every feature.

## Prove a rule

1. Say the rule in one sentence about any call: "no call makes the count smaller". Ask the user if you aren't sure that this is what they need.
2. `perch explain FOLDER`, and read `out/tree.txt`. It shows every way that a call can take. A mistake is often plain to see there.
3. Write `proofs/src/Rules.antt`. Start from what `perch new` made, or from [the token's proofs](../../evm/token/proofs/src).
4. `perch prove FOLDER`, until it says `Both kernels accept …`.
5. Plant a mistake in the contract that breaks the rule, and see that the proof refuses it. Then take it out. Do this every time: a rule may be too weak to say anything.

[references/proofs.md](references/proofs.md) says how these proofs are built and what the messages mean. Read [skills/antt/SKILL.md](../antt/SKILL.md) before you write AnTT, since habits from Lean or Agda give wrong text.

**Never get a pass by weakening the rule**, by asking for more beforehand, or with `axiom`. If a rule can't be proved, say which part is open and why.

## What to tell the user

- Keep apart what is proved, what was tested, and what you read in the code.
- Say what the proof takes for granted: the hand-written model of the EVM, no gas, and hashes that don't collide in the ways that the theorem names. It doesn't say that a call goes through when it should.
- A proof is about the bytecode that it was given. To speak of a deployed contract, get its code from the chain and use `--of`.
- If you find a flaw in a contract that is in use, tell only the user. Publish nothing and send no transactions, and suggest that they tell the team in private.
