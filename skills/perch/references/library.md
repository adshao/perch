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
| Lists of numbers, `address`, `bool` or `bytes32` | `Words`: `len`, `get(i)`, `set(i, x)`, `Words::new(count)`. Each item is a `U256` |
| Lists of anything else: `string[]`, `Order[]`, `uint256[][]` | `Items<Bytes>`, `Items<Order>`, `Items<Words>`: `len`, `at(i)`, `at_mut(i)`, `Items::new(room)`, `push(x)` |
| `uint256[2]`, `Point[2]` | `[U256; 2]`, `[Point; 2]` |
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
| `Packed<AT, BITS>` | A number of `BITS` bits that shares its slot, with `AT` bits below it: `get()`, `set(x)`, `get_signed()`, `set_signed(x)` |
| `Map<V>` | `at(key)` to read, `at_mut(key)` to write. The key is a `U256`: `who.bits()`. `Map<Map<Slot>>` works |
| `List<V>` | `len()`, `at(i)`, `at_mut(i)`, `push()`, and `pop()` for words |
| `Row<V, N>` | Solidity's `V[N]`: `at(i)`, `at_mut(i)` |
| `Text` | A string: `get()`, `set(&bytes)`, `len()` |
| A struct of these | Needs `impl evm::Stored`, with `empty()` for each field |

Small numbers share a slot as in Solidity, the first one lowest. The first has `AT` 0, and the others follow it in the struct:

```rattle
pub struct State {
    pub owner: Packed<0, 160>,
    pub fee: Packed<160, 24>,
    pub paused: Packed<184, 8>,
    pub total: Slot,
}

state.fee.set(U256::from(30));
let paused = state.paused.get() != U256::ZERO;
```

`set` ends the call with an overflow if the number doesn't fit. The compiler refuses numbers that overlap. A `bool` takes 8 bits, and an `address` 160. To write several at once with one SSTORE, use a `Slot` with `word.part(at, bits)` and `word.with_part(at, bits, x)`.

## Lists of strings, structs and lists

```rattle
pub fn multicall(env: &mut Env, state: &mut State, calls: Items<Bytes>) -> Outcome<Items<Bytes>> {
    let mut out = Items::new(calls.len());
    let mut i = 0;
    while i < calls.len() {
        let this = env.this();
        if !env.delegate(state, this, calls.at(i)) {
            return Err(env.answer());
        }
        out.push(env.answer());
        i += 1;
    }
    Ok(out)
}
```

`Items::new(n)` has no items yet, and room for `n`. One more `push` than that ends the call. `at(i)` gives a reference. An item can't be taken out, so copy bytes with `x.slice(0, x.len())`. Pass lists to `events`, `errors` and other contracts as `&list`.

## What a contract can ask

| | |
|---|---|
| The call | `env.caller()`, `env.value()`, `env.this()` |
| The transaction | `env.origin()`, `env.gas_price()`, `env.blob_hash(i)`, `env.gas()`. Never use `origin` to see whether somebody may do something |
| The block | `env.time()`, `env.block_number()`, `env.chain()`, `env.base_fee()`, `env.blob_base_fee()`, `env.gas_limit()`, `env.coinbase()`, `env.randao()`, `env.block_hash(number)` |
| Other accounts | `env.code_size(address)`, `env.code_hash(address)`, `env.code(address)`, which gives `Bytes` |
| Ether | `env.balance(address)`, `env.own_balance()` |
| Storage for one transaction | `env.temporary(slot)`, `env.set_temporary(slot, word)` |
| Hashes | `bytes.hash()`, Keccak-256 |
| Powers and bits | `a.pow(b)` ends the call if the result doesn't fit. `a.wrapping_pow(b)` is EXP, and cheaper. `a.leading_zeros()` is CLZ, which a chain only has since Osaka |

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
- `env.call_with_gas(state, gas, to, value, &input)`, `env.look_with_gas(state, gas, to, &input)` and `env.delegate_with_gas(state, gas, to, &input)` give the other side at most this much gas.
- `env.destroy(state, to)` is SELFDESTRUCT: it sends all ether to `to` and ends the call. Since Cancun the contract stays, unless it was made in the same transaction.
- `env.create(state, value, &code)` and `env.create_at(state, value, &code, salt)` give the new address, or zero.
- A call takes `state` as `&mut`, since the other side may call back and change it. So take no reference into `state` across a call.

## `perch.toml`

| Setting | Meaning |
|---|---|
| `perch` | The version that the project is for. If `perch build` refuses it, ask the user before you change it: the bytecode may change, and every proof has to run again |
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

Recursion, trait objects, function pointers and floats. In an interface: functions as values, and indexed structs or lists of an event that have parts of any length. `perch build` stops with a message that names the first one.
