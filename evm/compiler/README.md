# The compiler for the EVM

It turns the MIR of any Rattle program into a contract, given a function that takes `&mut Env` and `&mut` the contract's state. It is tested, not proved, but [the lifter](../lifter/README.md) proves what each contract's bytecode does.

To write a contract, use [the perch tool](../tool/README.md), which calls this compiler.

| File | Does |
|---|---|
| `mir.sh` | Runs Rattle's compiler, in its container, as far as MIR |
| `records.py` | Reads MIR |
| `lower.py` | Turns it into a small language whose only values are the EVM's words |
| `primitives.py` | Gives the instructions for the functions of `../library`. Each of those says the same in its source, after `EVM:` |
| `improve.py` | Makes the small language's code shorter and faster. It is optional |
| `emit.py` | The simple backend: one template for each statement, with every register in memory |
| `stack.py` | The other backend: registers are on the stack, so the code is about half as long |
| `build.py` | Puts these together: `python3 evm/compiler/build.py v4::manager::main core.rtm evm.rtm v4.rtm --creates v4::manager::create --output FILE` |

## What it can't compile

Recursion, trait objects, function pointers, statics that the code reads at run time, floats, structs that mix storage with plain values, and lists of values that do something when they are dropped. Each of these stops it with a message.

## Checks

`lower.py` adds checks for everything that Rattle leaves to a proof: that a result or a cast fits its type, that no divisor is zero, and that indices are inside an array or a string. They end the call with Solidity's panics. `improve.py` drops those that can't fail. `--unchecked` leaves all of them out, which is only safe with a proof.

`Unreachable` is trusted. Rattle's front end puts it after a `match` that covers every case. `unsafe` code isn't checked.

## Costs

Memory is taken and never given back, as in Solidity.
