# Proofs about bytecode

A theorem is about `run`, the bytecode in the model of the EVM. `perch prove` gives your files these modules:

| Module | Has |
|---|---|
| `contract` | `code`, the bytes. `table`, the same as blocks without a stack. `faithful`, that both do the same |
| `reading` | `tree` and `every`, which work for the bytecode of any compiler |
| `lifter.World` | `Call`, `Chain` (storage, logs, ether), `Outside` (hashes, other contracts), `Ending` |
| `lifter.Walk`, `lifter.Outcome` | `explore`, which follows a call on unknown words, and `outcome`, how it ends |
| `lifter.Rule`, `lifter.Cases` | Checks of each way through the tree |
| `lifter.Guard`, `Ledger`, `Kept`, `Legs` | What `perch rules` uses: who may, sums over all addresses, and runs with loops |

`package.proofs.NAME` is another file in the same `proofs/src`. `proofs/src/Lib.antt` has to list each file: `pub mod NAME`.

## Which way to take

| The contract | Way | Example |
|---|---|---|
| Small, no loops, from `perch build` | **A model**: write down what the contract does, prove that the tree is that, and prove the rule of the model | What `perch new` makes; [the token](../../../evm/token/proofs/src) |
| Too long for a model, or from Solidity | **A check**: a function that looks at each way through the tree, and `every`, which says that it holds of each run | [Uniswap v2's pair](https://github.com/adshao/perch-protocols/tree/main/uniswap-v2/pair/proofs/src), [Morpho](https://github.com/adshao/perch-protocols/tree/main/morpho/proofs/src) |
| With loops, or too many ways | **Legs**: the run is cut at posts that `legs.py` finds | [Polymarket](https://github.com/adshao/perch-protocols/tree/main/polymarket), and [Legs](../../../evm/lifter/README.md#legs) |

Only proofs that import `tree` and `every` from `reading` work with `--of`.

## A model, step by step

In the file that `perch new` makes:

1. `tree` follows the bytecode, once.
2. `counter` is the model. Copy its shape from `out/tree.txt`: the same tests in the same order, with `cond test yes no`. `EQ(x, y)` is `eqb x y`, `LT(x, y)` is `ltb x y`, and `GT(x, y)` is `ltb y x`.
3. `same` says that the tree is the model. Its proof is `refl`: AnTT computes both.
4. `Kept` is the rule, about the storage before and after. This is what people have to read, so keep it short.
5. `counter-kept` proves the rule of the model. `if-so` goes into both sides of a test and hands you what it said. Close numbers with `omega`.
6. `kept` puts it together: every call to the bytecode ends, and has kept the rule.

For another contract, change `add`, `counter`, `Kept` and `counter-kept`. The rest stays, but for `called`, which needs one `refl` for each call to others, as in the token's `Link.antt`.

## Details that cost time

- Numbers in the EVM wrap. A sum is `(a + b) % W`, where `W` is 2^256. Compare with what `tree.txt` shows, and prove apart that it is the sum you mean.
- `row (x ∷ y ∷ []) 0` is the bytes of two words. The front of a revert is the error's four bytes.
- A function's number is `fetch 32 C.input 0 / 2 ^ 224`, and its first argument `fetch 32 C.input 4`.
- `tree.txt` and `out/program.txt` have the numbers of events and errors.
- Storage of a map is at a hash. That two hashes differ has to be asked in the theorem, as `Separate` does in the token's `Rules.antt`. Show by an example that this can be so.
- `unfoldable` keeps a long model from being computed too early. Open it with an `unfolding` line where needed.

## Messages

| Message | Meaning |
|---|---|
| `in same: expected type outcome … ≡ counter c` | The bytecode doesn't do what the model says. Compare `tree.txt` with the model, test by test. If you didn't change the model, the contract is wrong |
| A mismatch in `counter-kept` | The model breaks the rule, or the proof of it has a gap. Read the numbers in the message |
| `Scope: … mark it pub or abbrev` | A `pub abbrev` uses a name that isn't `pub` |
| `NOT KNOWN` in `tree.txt` | `explore` gave up, mostly at a loop. Raise the number after `table`, or give the loop a proof of its own in `proofs/loops` |
| `the proofs don't hold for this bytecode` | One of the lines after it says where. Start with the first |
