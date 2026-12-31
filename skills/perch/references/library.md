# Types, storage, calls and settings

## Types

| Solidity | Rattle |
|---|---|
| `uint8` to `uint32`, `uint64`, `uint128`, larger | `u32`, `u64`, `u128`, `U256`: the smallest that has room |
| `int8` to `int32`, `int64`, `int128`, larger | `i32`, `i64`, `i128`, `I256` |
| `address` | `Address`. `a.bits()` is its `U256`, and `Address::of(word)` the way back |
| `bool` | `bool` |
| `bytes4`, `bytes32` | `U256`, with the bytes at the top, as in the EVM |
| `string`, `bytes` | `Bytes` |
| `uint256[]`, `address[]`, `bytes32[]` | `Words`: `len`, `get(i)`, `set(i, x)`, `Words::new(count)` |
| `enum` | The number, of the smallest type with room (`u32`) |
| `struct Point` | `crate::abi::Point`, with fields in snake case |
| Several results | A tuple: `Outcome<(U256, Address)>` |

Overloaded functions have their types in the name: `same_uint256`, `same_address`. A Rust keyword gets a `_` at the end.

`U256::from(5)` takes a `u128`. `U256::new(high, low)` takes two of them. There are `U256::ZERO`, `ONE` and `MAX`, `x.low()` and `x.high()`, and `&`, `|`, `^`, `!`, `<<` and `>>`. `x.mul_mod(y, n)` and `x.add_mod(y, n)` don't overflow in between.

## Storage

The fields of `State` take slots in order, as in Solidity.

| Type | Use |
|---|---|
| `Slot` | One word: `get()`, `set(x)` |
| `Halves` | Two `u128` in one word: `first()`, `second()`, `set(a, b)`, `set_first(a)`, `set_second(b)` |
| `Map<V>` | `at(key)` to read, `at_mut(key)` to write. The key is a `U256`: `who.bits()`. `Map<Map<Slot>>` works |
| `List<V>` | `len()`, `at(i)`, `at_mut(i)`, `push()`, and `pop()` for words |
| `Row<V, N>` | Solidity's `V[N]`: `at(i)`, `at_mut(i)` |
| `Text` | A string: `get()`, `set(&bytes)`, `len()` |
| A struct of these | Needs `impl evm::Stored`, with `empty()` for each field |

Pack smaller values by hand, in a `Slot`: `word.part(at, bits)` and `word.with_part(at, bits, x)`, where `at` counts bits from the lowest.

## What a contract can ask

| | |
|---|---|
| The call | `env.caller()`, `env.value()`, `env.this()` |
| The block | `env.time()`, `env.block_number()`, `env.chain()`, `env.base_fee()` |
| Ether | `env.balance(address)`, `env.own_balance()` |
| Storage for one transaction | `env.temporary(slot)`, `env.set_temporary(slot, word)` |
| Hashes | `bytes.hash()`, Keccak-256 |

Build bytes with `Bytes::new(len)`, `set_word(at, word)` and `put(at, &other)`.

## Calls to others

Name the interface in `calls = ["IERC20"]` of `perch.toml`, and give its file in `interface`. This makes `src/ierc20.rt`, with a function for each one there. Add `pub mod ierc20;` to `src/lib.rt`. The module has the interface's name in snake case, so `IOldToken` becomes `i_old_token`.

```rattle
use crate::ierc20;

let paid = ierc20::transfer(env, state, token, to, amount)?;
if !paid {
    return Err(reasons::not_paid());
}
```

- `?` passes on the other contract's reason. A payable function takes the ether after the address.
- These calls refuse an address without code, and answers that are too short. A token that gives no answer, such as USDT, needs an interface whose `transfer` returns nothing.
- `env.call(state, to, value, &input)`, `env.look(state, to, &input)` (STATICCALL) and `env.delegate(state, to, &input)` give a `bool`. Then `env.answer()` has the bytes.
- `env.create(state, value, &code)` and `env.create_at(state, value, &code, salt)` give the new address, or zero.
- A call takes `state` as `&mut`, since the other side may call back and change it. So take no reference into `state` across a call.

## `perch.toml`

| Setting | Meaning |
|---|---|
| `name`, `interface`, `contract` | The crate's name, the Solidity file or files, and which interface the contract has |
| `constructor` | `"(address owner, uint256 supply) payable"`. `create` gets these arguments |
| `calls` | Interfaces of other contracts |
| `[texts]` | `name = "A token"` gives `texts::name()` |
| `[reasons]` | `not_owner = "not owner"` gives `reasons::not_owner()`, as Solidity's `require` does |
| `creates` | Other projects, built before, that this one can create |
| `kept` | How many words `create` returns to be kept in the code, like `immutable`. `env.attached(0)` is the last |
| `[parts]` | Splits a contract that is over 24,576 bytes |
| `loose` | `true` to ignore surplus bits in arguments, as Solidity did before 0.8 |
| `remappings` | As in Foundry |

## What doesn't work

Recursion, trait objects, function pointers, floats, lists of structs or of strings, and lists of a fixed length in an interface. `perch build` stops with a message that names the first one.
