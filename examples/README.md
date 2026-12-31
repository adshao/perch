# Examples

| Folder | Shows |
|---|---|
| [bank](bank) | `perch rules` on Solidity. `Bank.sol` pays before it writes that down, `Fixed.sol` the other way round. The reports differ in one line, which names `withdrawAll` |
| [safe](safe) | A contract in Rattle that keeps ether, with a map, events, an error and a payment |

```sh
cd examples/bank && forge build
perch rules out/Bank.sol/Bank.json
perch rules out/Fixed.sol/Fixed.json

perch build examples/safe && (cd examples/safe && forge test)
perch rules examples/safe/out/ISafe.json
```

`perch new` makes a third one, a counter with a proof. [The token](../evm/token) has proofs about balances and allowances.
