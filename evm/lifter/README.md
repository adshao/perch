# The lifter

It turns bytecode into a program without a stack, with a proof that both do the same. The compiler isn't trusted: each time it makes code, AnTT checks what that code does.

```sh
perch build --certify evm/token
```

This writes `out/program.txt`, such as

```text
function 21668(v0, v1)
  v2 = MUL(32, v1)
  v3 = GT(v2, 0xffffffff)
  if v3 goto 21701(v2)
```

and `out/certificate`, whose theorem `faithful` both kernels check: if that program ends, the bytecode ends in the same way. Uniswap v4's 21,848 bytes take 4 seconds.

| File | Contents |
|---|---|
| `src/Machine.antt` | How the EVM reads code, moves words on the stack and jumps |
| `src/Shapes.antt` | How many words each instruction takes and gives |
| `src/Program.antt` | Programs without a stack, how they run, and `lift`, which makes them |
| `src/Sound.antt` | The proof that a program and its bytecode do the same |
| `src/Bytes.antt` | The proof that the blocks are what the bytes say |
| `src/World.antt` | What the other instructions do. Hashes, other contracts and the chain are parameters |
| `src/Terms.antt`, `src/Places.antt`, `src/Halves.antt`, `src/Memory.antt`, `src/Walk.antt` | `explore`, which runs a program on unknown words and gives a tree of conditions |
| `src/Facts.antt`, `src/Copies.antt`, `src/Follow.antt` | The proof that each run follows this tree |
| `src/Outcome.antt` | How a run ends, read off the tree |
| `src/Cases.antt`, `src/Rule.antt` | From a check of the tree to a rule about every run |
| `src/Flow.antt`, `src/Clean.antt` | `trace`, which does what `explore` does for the bytecode of any compiler, and the proof that each run follows its tree |
| `src/Blame.antt` | Says where and why `trace` gives up. No proof uses it |
| `src/Stretch.antt`, `src/Reach.antt` | What a stretch of bytecode can do at all, found in one look at each of its blocks |
| `src/Trail.antt` | `trail`, which does what `trace` does and jumps over such stretches |
| `src/Legs.antt` | Runs cut into legs, so that loops and many branches are no problem: what is checked of each leg is true of every run |
| `src/Kept.antt` | A rule for every contract: which calls can't change a word of storage |
| `src/Entries.antt` | Which key of storage is the entry of an address in a mapping, and which isn't |
| `src/Guard.antt` | A rule for every contract: who can send its ether, make others act, choose whom it calls, or change who is let |
| `src/Ledger.antt` | A rule for every contract: that everybody's entries add up to what there is, over all addresses |
| `src/Sight.antt` | Finds what `rules.py` asks those two for. No proof uses it |
| `src/Least.antt` | Whether a word is at least some number |
| `src/Paces.antt` | How far off a place in memory can be that a loop moves on by a word each time |
| `src/Fronts.antt` | What the first bytes of a stretch of memory are, when nobody knows how long it is |
| `src/Scout.antt` | Says in few words how each leg ends, for `legs.py`. No proof uses it |
| `src/Course.antt` | Rules for each stretch of a contract's own writes between calls to others, and how they join |
| `src/Sums.antt` | Checks of sums, products and differences that don't go around, and of what adds up to the same |
| `src/History.antt` | The calls to others that led to a state, and what is known of the chain between them |
| `src/Fields.antt` | The bits of a word that a compiler put together from parts, and whether two terms, rows of bytes or hashes are the same, however they are cut up |
| `reading/` | What a proof about a contract starts from, in the same words for each compiler |
| `explain.py` | Prints the tree |
| `legs.py` | Finds where to cut. If it's wrong, the check of a leg fails |
| `writers.py` | Names the functions that may change a word of storage, and proves that no other call does |
| `rules.py` | Says who has which power in any contract and which books add up, and proves the rest |
| `score.py` | How many functions of given contracts can be followed to the end |
| `test/` | A contract with loops, and others with a hidden way to change its owner, to try `writers.py` on, a bank with mistakes for `rules.py` to find, and mistakes in the model for `official.py` to notice |
| `compare.py` | Runs random bytecode on Foundry's EVM, and has AnTT prove that the model gives the same |
| `official.py` | Has AnTT prove that the model gives the same as Ethereum's official tests |
| `reference.py` | An EVM that counts gas, which `official.py` uses to look into those tests |
| `lift.py` | The same steps as `lift`, to show the program and find the room that each block needs |
| `certify.py` | Writes a contract's certificate and has it checked |
| `mutate.py` | Changes bytes at random, and sees that AnTT refuses each |

## From a program to rules

`perch explain` runs the program on unknown words, one function after the other, and writes what any call does to `out/tree.txt`:

```text
transfer(address,uint256):
  ...
  if (storage[hash(caller, 1)] < input[36]):
    revert 0xdb42144d:4, caller, storage[hash(caller, 1)], input[36]
```

`explore-is` proves that every run follows this tree, once for all contracts. So a proof about a contract only has to compare the tree with a model that people can read. [The token](../token/proofs/src) does this: `Model.antt` says what the token does, `Link.antt` proves that its bytecode does just that, and `Rules.antt` proves what holders can rely on.

Where a model would be too long, a proof can check the tree itself. `Cases.antt` proves that each run goes one way through it, however many other contracts it calls. So what a check finds of every way is true of every run, and `Rule.antt` has parts for such checks: what was asked on the way, what is stored by the end, and what a lock keeps while others are called. [Uniswap v2's pair](https://github.com/adshao/perch-protocols/blob/main/uniswap-v2/README.md#what-is-proved) is done like this. Where a contract has no lock, as [Morpho](https://github.com/adshao/perch-protocols/blob/main/morpho/README.md#what-is-proved), the rules are for each stretch between such calls.

## Bytecode of other compilers

```sh
perch prove path/to/perch-protocols/morpho --of runtime.hex
```

This checks a project's proofs for the bytecode in a file, whatever compiler made it. Nothing has to be known of its functions: `trace` in `Flow.antt` follows each run with its whole stack, so an address to return to is a number like any other. The certificate still proves that the blocks are what the bytes say, and `every-flow` that every run follows the tree.

A proof imports `tree` and `every` from `reading`, which has one version for our compiler and one for all others. So the same proof holds for both, if its checks accept how both compilers write the same thing. [The original Morpho Blue](https://github.com/adshao/perch-protocols/blob/main/morpho/README.md#the-same-rules-for-the-original), compiled by Solidity with all optimizations, is proved like this. What that took:

* Addresses in memory that depend on how long a reply is, and masks that round them.
* Choices without a jump, such as `x * (x > y)`. The tree has a fork for each.
* Other ways to ask whether a number went over its limit, and masks around each address read from storage.

[The original pair of Uniswap v2](https://github.com/adshao/perch-protocols/blob/main/uniswap-v2/README.md#the-same-rules-for-the-original), compiled by solc 0.5.16 without `via_ir`, took some more: INVALID, copies of the contract's own code, products and quotients in place of shifts, replies shorter than a word, and a loop.

[The original pool of Uniswap v3](https://github.com/adshao/perch-protocols/blob/main/uniswap-v3/README.md#the-same-rules-for-the-original), by solc 0.7.6, took what `Fields.antt` does. It keeps up to seven values in one word of storage, and puts the bytes for a call together with masks, shifts and quotients.

Only code that Solidity's compiler made was tried so far, no Vyper.

## Legs

A tree has no loops, and where many ways join and part again there are too many of them for one. `Legs.antt` cuts the runs at posts instead: places in the bytecode, each with what is known whenever a run comes there. From each post a tree is followed until the call ends or the run is at a post again, where what that one says has to be so. `every-run` proves that whatever is checked of each leg is true of every run, however often a loop goes round. `legs.py` finds the posts, for any contract. Nobody has to trust it. If runs come to one place both when all went well and when it didn't, and a word there says which, `legs.py` can give each kind a post of its own. Each function has posts of its own, and `each-call` in `Kept.antt` joins what is proved of them: a call is to one of the functions, or to none, or too short to say.

A term can also get too long, such as the square of a square of a square. In a leg, a word that takes more than 200 parts gets a name, and the proof knows that it is that word.

A post may say more than what is known: that a word on the stack is a number or one with something, that a word of memory still is what it was, or that a word in storage is no less than when the call began. What it says of a word may be relative to what was there when the leg began, so it holds in a loop too. Where memory begins at a place that no number says, as behind a list from the call, a post says how far off that place may be, and the proof tells from it which writes leave which words alone.

Since a hash can't be proved to have no collisions, a word read from storage may be any of those written before, and each is a way of its own. A graph of the jumps doesn't show these. So `legs.py` cuts a leg again when AnTT finds it too much.

```sh
perch writers out/Payroll.json 0
```

This is a rule that needs nothing but the bytecode: which functions may change this word of storage, such as the owner's address, and a proof that no other call does. The proof covers loops, calls to others and calls back from them, and both kernels check it. The tool is careful: a function that it can't tell anything about is named too. Where the word can only be changed through a hash that is almost the word's number, the theorem says that the run gives an example of one, since nobody can prove that there is none.

`score.py` counts how general all this is, with contracts that nobody looked at before. Of 258 functions in 16 contracts, from flash loans and prediction markets to WETH, all can. One tree for each function, without legs, did it for 183. The list of these contracts isn't here, since not all are public.

Of the 114 functions of Uniswap v4's `PoolManager`, v3's pool, v2's pair and Morpho Blue, as Solidity compiled them, all can too. And `perch writers` proves for that `PoolManager`, in three minutes, that no call changes its owner but one of `transferOwnership`, `initialize`, `modifyLiquidity`, `swap` and `donate`. Of these only the first is meant to. The others write to places that they compute from a hash, and the tool can't tell that these are never the owner's.

A post says little so far: which words on the stack are always the same, and where free memory begins. So a function that is followed to the end this way isn't proved right. It means that a rule about it can be checked. A rule about sums over a loop needs posts that say more, written by hand.

## Calls that break a rule

A proof that fails doesn't say whether the rule is broken. [witness](witness) looks for calls that break it. It follows the bytecode from the start of a call, with inputs that `z3` chooses. All other contracts, and whoever calls, are played by actors: each may give any answer, and may call the contract again while it is called. It starts from a new contract, with up to three calls, and looks further for a way to end the whole transaction with the rule broken. Only then does it start from any state that the rule allows, and it says so, because nobody has shown that such a state can be reached.

What it finds counts only once it is replayed, by `reference.py` and by Foundry. It writes the test for Foundry, with contracts that do what the actors did.

A rule is a small class in Python that says what holds before a call and after it, such as [the one for v4](https://github.com/adshao/perch-protocols/blob/main/v4/settling_rule.py). It is written by hand next to the rule in AnTT, and nothing checks that the two say the same. [attack.py](https://github.com/adshao/perch-protocols/blob/main/v4/attack.py) uses it on v4's original with planted mistakes.

**That nothing is found proves nothing.** Loops are cut after 24 passes, arguments of any length are taken to be empty, and `DELEGATECALL`, `CREATE` and what the contract calls of itself aren't followed. Functions as long as v4's `swap` are too much for it. The search says what it tried and what it left out. `python3 witness/test_terms.py` compares its arithmetic with `reference.py` and with `z3`.

## Rules for any contract

```sh
perch rules out/Bank.json
```

This asks what an auditor asks first, of any contract's bytecode, and nobody has to say anything about it. Of [a small bank](test/Bank.sol) it says:

```text
Whom it lets do what others can't:
  B  the address in word 0

Who can send ether:
  maybe anybody: take(uint256)
  nobody by any other call: proved

Who can change who is let:
  only B: hand_over(address)
  nobody by any other call: proved

Who can choose whom it calls:
  by itself it calls only: the caller
  nobody by any other call: proved

Who can set what it keeps as they like:
  what some call sets to what it says: word 2
  only B: close(bool)
  nobody by any other call: proved

The sum of all entries in the mapping at word 3 changes as the ether of the contract does, and never grows by more:
  in any other call: proved
```

**Who can do what.** There are five powers to begin with: to send ether, to make others act (any call that may change something), to run the code of others with DELEGATECALL, to destroy the contract, and to change who is let. `--word N` adds one, to change that word. `rules.py` finds whom a contract lets by whose address it compares with the caller's, and which mappings it asks about the caller. `guard-rule` in `Guard.antt` then says of every call but those to the functions named as open: the caller is one of those who are let, or once the call ends these words are as before and nothing was asked of others that the rule forbids. Where a mapping says who is let, such as a wallet's owners, the same is so of everybody's entry in it.

**Who may be sent back.** That only a certain contract may call a function says little if this contract calls that one itself, as with a pool that lends and calls back in the middle of it: whoever starts the loan has the pool call. So if someone who is let is told something by a function that anybody can call, the report says that they may call back for anybody, and names what only they can call as "maybe anybody through" them. The proof is the same as before. That they may call back is a hint. It can't be seen in the bytecode if the pool calls this contract for someone who went to the pool first.

**Who can set what it keeps.** Some words of storage are neither whom a contract lets nor whom it calls, and still much depends on them, such as a limit, a price, or the root of a list of who gets how much. `rules.py` takes the words that some function sets to what the call says, or to some bits of it, and `guard-rule` says of every call but those to the functions named that these words are as before, or that the caller is let. For the functions named it says whether they set such a word to what the call says or change it in another way, which is a hint. Words whose number may be a hash aren't looked at, and neither are mappings.

**Whom it trusts.** Much ether was lost since a contract believed another one that the caller had named. So `rules.py` also asks who can choose whom the contract calls for more than to look. It finds the addresses that the contract has by itself: numbers in the code, words of storage, and the caller. The same `guard-rule` then says of every call but those to the functions named: each CALL, DELEGATECALL and CALLCODE was to one of these addresses, as they were when the call began, and none of these words has changed. A function that sets such a word chooses whom the contract calls later, so it is named too. An address often goes through a helper with a loop, such as Solidity's code that moves a token. So a post can say which words on the stack are such addresses, and each leg that comes there has to bring them. For the functions that are named, the tool says where the address seems to come from: the call, another contract's answer, storage, or a sum. That part is a hint and isn't proved. Many good contracts let the caller name whom they call, as Uniswap v2's `swap` does. An address that is only asked by STATICCALL, such as that of a price, isn't looked at.

**Whether the books add up.** For each mapping from addresses, `rules.py` finds what the sum of its entries moves with: a word such as the total supply, the contract's ether, or nothing. `books-rule` in `Ledger.antt` says of every call but those to the functions named: the sum over all 2^160 addresses changed by as much as that did, and it never grew by more, not even by going over 2^256. Nobody has to say who has an entry. A mapping may hold several numbers for each address, such as when they came, what they put in and what they took. Each of them has a sum of its own, and the report says which slot of the entry it is. Where some function keeps the sum but for what goes over 2^256, both are said: the functions that are named only by the stricter one are those where a number may go over its limit. A mapping for which nothing of the kind was found is listed with the functions that write it.

The artifact needs no `abi`. Then the functions are those whose selectors the bytecode compares, and `signatures` may give a list of names. So a contract can be looked at of which only the bytecode is known. Contracts of Solidity's first years, which don't look whether a call has four bytes, are followed too.

What it proves of the originals of four protocols, as Solidity compiled them, without a word from anybody:

| | Time | |
| --- | --- | --- |
| Uniswap v2's pair, the bytecode on Ethereum | 12 minutes | The shares of all holders change by as much as the total supply, in every call. Only `burn`, `skim` and `swap` can make others act, and only `swap` calls whom the caller names |
| Uniswap v3's pool | 32 minutes | Only `collect`, `collectProtocol`, `flash`, `mint` and `swap` can make others act, and whatever anybody does, the pool only ever calls its two tokens and the caller |
| Morpho Blue | 21 minutes | Only the owner can call `setOwner`, or make others act by `setFee` |
| Uniswap v4's `PoolManager` | 18 minutes | Only `take` and `collectProtocolFees` can send ether, and the latter only for the controller of the fees |

None of them can run the code of others or destroy itself, and none of the first three can send ether. In v4 the tool can't rule out that `swap` and three more change who the owner is, and in Morpho Blue `withdraw`: they write to places that depend on a hash or on more than the tool follows. The times are from a very busy computer with 10 cores, and were a half or a third of that when it was less busy. What the tool gives up on depends on the number of steps, not on the time, so a report is the same on every computer unless it says that a step took over an hour.

A function that is named isn't wrong. It's where to look: the tool can't prove it, and says "maybe". The functions that are named are what a person still has to read.

What a proof takes for granted, or leaves open:

* It is about one call. Others may do anything, but if they call this contract while it waits for them, those calls have to keep the rule too, which is what is proved of each. Of the books, of the mappings under "Who is let" and of the rules for [Polymarket](https://github.com/adshao/perch-protocols/blob/main/polymarket/README.md), [Uniswap v4](https://github.com/adshao/perch-protocols/blob/main/v4/README.md) and [PancakeSwap Infinity](https://github.com/adshao/perch-protocols/blob/main/pancake-infinity/README.md) this asks a little more of the calls in between than is proved: that they keep the rule outright, where each call is only proved to keep it or to give an example of strange hashes among the inputs of its own run.
* The books against ether assume that ether only comes and goes with calls. Others can force ether on a contract without one, and then it has more than it owes.
* No one can prove that hashes don't collide. So some theorems end in "or there is a hash that is almost the number of a word in use". If a contract keeps its owner at the hash of a name, such a hash is known, and the tool says so.
* **Where a theorem also allows two hashes that are the same or almost the same, it matters whose inputs these are.** That there are two such inputs somewhere (`Clash` in `Entries.antt`) is always so, as there are more inputs than hashes. A theorem that allowed that would hold of any code, right or wrong. So the theorems say in their words where the inputs come from: `Odd_in` in `Entries.antt` and `Rare_in` in `Kept.antt`. One input of a clash is of `From`: a datum that the proof lists, with the value that it has where this very run comes, or an entry that the compiler worked out. The other is of `From` too, or, where a rule speaks of a sum or of everybody's entry, of `Any`: the entry of any of the 2^160 addresses in the rule's mappings. A hash near a number is of an input of either. So it is in the books, under "Who is let", in `writers` and in the rules for [Polymarket](https://github.com/adshao/perch-protocols/blob/main/polymarket/README.md), [MonoCooler](https://github.com/adshao/perch-protocols/blob/main/monocooler/README.md), [PancakeSwap v3](https://github.com/adshao/perch-protocols/blob/main/pancake-v3/README.md), [Uniswap v4](https://github.com/adshao/perch-protocols/blob/main/v4/README.md), [PancakeSwap Infinity](https://github.com/adshao/perch-protocols/blob/main/pancake-infinity/README.md) and [Aave's shares](https://github.com/adshao/perch-protocols/blob/main/aave-v3/README.md), where `From` also has what is hashed by those whom the contract calls. For a hash that behaves like a random function, a run with R such inputs has about R·2^-31 pairs that nearly clash with an entry of `Any`, as `Entries.antt` works out; that is an estimate, not a proof. Two inputs that are both of `Any` aren't allowed, since among 2^160 entries there are about 2^128 pairs that nearly clash, and they do no harm: two entries that the run doesn't touch both stay. `addresses-apart`, `balanced1`, `obeys1`, `kept0` and `rises0` prove of example worlds that the way out is closed there, so the theorems say something.
  Rules that allow only a hash near a given number say more than it seems, even without that. Of Keccak there surely is such a hash too, though nobody can prove it. But the theorem is about every function that could stand for the hash. Take one that agrees with Keccak on what the run hashes, and elsewhere gives nothing near those numbers. The run is the same with it, and there the theorem's other side has to hold, unless the run itself hashes something to such a number. This argument isn't part of the proof. With two equal hashes it fails, since every function has them. Rules that ask beforehand that certain hashes lie apart, such as Morpho's, don't have this gap.
* A power that is given by another way than those two is one for anybody, such as a signature, a proof, or a question to another contract.
* Entries are found where Solidity puts them, as whole words. The books of Vyper, of Solady's tokens, of proxies that keep all at a hash, of mappings in mappings, and of numbers that share a word with others aren't seen. If two mappings are both paid from the same ether, the books of each are off by what the other one does.
* Sums over a loop aren't followed, so a function that pays many is named. If a place in storage is kept on the stack through a loop, as Solidity does with a reference to a struct, the tool doesn't know whose it is, and the books that need it aren't found.
* A compiler may have worked out where the entry of a known address is, such as that of the address zero. AnTT can't compute Keccak, so the theorem takes such numbers as given, and the tool prints them.

### Contracts with known flaws

Twelve contracts from Ethereum with a flaw that is public now, most of them because it cost someone money. The tool was given the bytecode from the chain and the names of the functions, nothing else.

| Contract | The flaw | What the tool says |
| --- | --- | --- |
| BeautyChain, `0xC5d1…793D` | `batchTransfer` multiplies without a check | The books: only `batchTransfer` |
| SmartMesh, `0x55F9…e081` | `transferProxy` adds the fee to the amount without a check | The books: only `transferProxy` |
| Hexagon, `0xB533…cEBA` | `_transfer` adds a fee without a check | The books: only `transfer` and `transferFrom`, which both use it |
| UselessEthereumToken, `0x27f7…3DD6` | `transferFrom` compares the balance the wrong way round | The books: `transferFrom`, and the purchase by a plain payment |
| Umbrella's `StakingRewards`, `0xB3FB…85dE` | `withdraw` subtracts without a check | The books: `withdraw`, `exit`, which calls it, and `stake`, which adds without a check |
| Rubixi, `0xe827…20be` | The constructor kept an older name, so anybody can call it | Who is let: anybody by `DynamicPyramid`, or by a call to no function, which is a false alarm |
| Punk's `CompoundModel`, `0x3BC6…f5fb` | `initialize` can be called again | Who is let: only `initialize` |
| Parity's wallet library of July 2017, `0xa657…8bc3` | Anybody can call `initWallet` | Who is let: anybody by `initWallet` and `initMultiowned`. Three more are false alarms, since they ask several owners |
| Parity's wallet library of November 2017, `0x863D…07b4` | Nobody had called `initWallet` on the library itself, so someone did and destroyed it | The same functions. The code now asks whether there are owners already, so for a wallet that has some these two are false alarms too. The tool knows nothing of the state of a contract |
| SushiSwap's `RouteProcessor2`, `0x044b…7357` | `processRoute` trusts the pool that the caller names | Who is let: the callbacks obey the address in word 0, and anybody can change that by `processRoute`. A sound router may do so too |
| TempleDAO's `StaxLPStaking`, `0xd286…7941` | `migrateStake` believes any contract that the caller names | Whom it trusts: the call gives the address in `migrateStake` and in `getReward`, where the contract looks elsewhere whether it owes any of that token |
| Poly Network's `EthCrossChainManager`, `0x838b…8270` | `verifyHeaderAndExecuteTx` calls whatever the message says | Whom it trusts: only this function calls an address that isn't the one in word 1. It is worked out from the message |

So each of these flaws is in a function that is named for a reason that leads to it. For the last two that is so only since the tool asks whom a contract trusts, and that question was added because it had missed them: without it, each was one of several functions by which anybody can make others act.

This was no blind test. What was expected of each was written down before the first run, but the tool was changed on the way: at first it crashed on Parity's wallets, named every function of Rubixi, and dropped or missed what it now says of SmartMesh, Hexagon, TempleDAO and Poly Network. What was changed holds for any contract: how old compilers begin and give up, mappings that say who is let, entries at places that a compiler worked out, more ways to ask whether a sum goes over, and whom a contract trusts. And a flaw that is known is easier to see in a report than one that isn't.

The [blind test](BLIND.md) shows what that is worth. Of ten contracts drawn by a hash from a public list of incidents, with the tool frozen before and the answers written down first, it found two, both by the rule about whom a contract trusts. Five were named among too many or for a reason that doesn't lead to the flaw, and three not at all.

Three of those that weren't found should have been. Since then the tool asks who can set what the contract keeps, looks whether someone who is let may call back for anybody, and adds up each of several numbers that an address has. With that it names SuperRare's `updateMerkleRoot` as the one that sets a word to what the call says, and Dough Finance's `executeOperation` as one by which anybody can have it call an address that they give. The third still isn't found: AutoPooledTradingBot goes through a loop while it keeps on the stack where someone's numbers are, and the tool loses whose they are.

As these three changes were made for these three contracts, [ten more](BLIND.md#the-second-blind-test) were drawn afterwards. Of those the tool found none, nine it names for other reasons, and one not at all. Only one of the ten had a flaw that its questions could lead to. The others are wrong by what a price, an allowance or a debt means in that contract. So a good report here doesn't say that a contract is safe. It says who can do what, and that is proved. Whether that is what the contract should do has to be [stated and proved for each contract](#from-a-program-to-rules).

`test/try_rules.py` plants 21 mistakes in the bank, such as a transfer to oneself that pays twice, a sum that goes over its limit, a number that makes one the owner, ether that wasn't taken, a list of trusted people that anybody can add to, a number that makes the bank call another token, or a payment that isn't written down. It looks whether each is named, and nothing else. `rules.py` itself doesn't have to be trusted for what is proved: if it calls a bad function good, the kernels refuse the proof.

## Limits of the tree

A single tree has no loops: `explore` follows each run through at most so many blocks, and says `NOT KNOWN` where it stops. Nor does it follow a jump that depends on the call. A function with a loop can get a name instead, and a proof of its own of what it gives. The certificate lists these functions in `loops`, for each compiler.

A project puts such proofs into `proofs/loops`, which has `rattle.antt` for our compiler, `other.antt` for others, and what both share. Each gives `cuts`, the functions with a name, and `cut-right`, the proof. Without that folder no loop has a name. `Short` in `Flow.antt` says what has to be proved of a loop in foreign bytecode: that it goes back to where it was called from, with its value on top of a stack that it otherwise leaves alone.

Bytes may be as many as the call or another contract says. An address in memory is then a number and some words below 2^32, such as `164 + padded(length)`, and `Places.antt` proves which of two addresses comes first. The bytes themselves stay one piece, `answer0[0 for length0]`. This works for bytes that are passed on, as in a callback or a revert, but not for a loop over them.

## Parts

A function may have no loop and still be too much to follow each time it's called. The original's `flash` in Uniswap v3 divides products of 512 bits four times, so its tree had 7,056 ways to return. Such a function can be a part, with a proof of its own, once. The tree then only says that it was called, `result1 = f3(...)`, and has 144.

`Part` in `Flow.antt` says what a part is: a function of some words that either can't, or gives one word, and what the bytecode does next in both cases. `Fits` is what has to be proved of it. [Uniswap v3's](https://github.com/adshao/perch-protocols/blob/main/uniswap-v3/pool/proofs/loops) are an example: `Full.antt` has the numbers, and the two files for the compilers prove that their blocks compute them. A line such as `-- at MUL_DIV: dest ∷ dup 1 ∷ …` there finds the first block that begins so. If it's the wrong one, the proof fails.

A part can't change the storage or the memory that others read, nor call another contract. A stretch can do the first two. If a project has parts for our own compiler's bytecode, `perch prove` reads that in the same way as any other's.

## Stretches

`mint`, `burn` and `swap` in Uniswap v3 have too many ways through them for a tree, and `swap` a loop. Most of that is arithmetic, which changes the storage and the memory in between. Such a stretch of the bytecode, from one block to another, can be jumped over. The proof's tree then says which words it gave, and that the storage is what it left. `perch explain` doesn't know the stretches of a project, so such functions are too much for it.

`Stretch.antt` checks what the tree has to know: that the stretch calls no other contract, that it only ends where it should or undoes the call, that it leaves the stack below it alone, and between which bounds the words are that it leaves. It goes over each block once, with bounds for each word on the stack and in the memory that hold however the block is reached, so loops are no problem. A project names a stretch, its bounds and what it keeps of the memory in `proofs/loops`. If they are wrong, the check fails.

It isn't said that a stretch ends, nor what it computes. So a theorem about such a tree, `Keeps`, is about each run that ends, within fewer than 2^23 - 1 instructions.

## What it says

* It holds for any meaning of the other instructions: memory, storage, calls to other contracts. `World.antt` has the one of the EVM of Cancun with CLZ: every instruction.
* `compare.py` found no difference between that model and Foundry's EVM in 12,600 random programs. They have no hashes, and call no contract but the one that gives back its input.
* [Ethereum's official tests](#ethereums-official-tests) agree with it.
* It covers the limit of 1,024 words on the stack, and that a jump only lands on a real `JUMPDEST`.
* It doesn't count gas. A run that has too little of it reverts instead. Only two things that no gas pays for are in the model, and they undo the call: to write a word to memory at 2^43 or further off, and to copy 2^43 bytes or more of the input or of memory. Gas is counted in 64 bits, and so much memory costs 2^67. Without that, a word might be written so far off that its place goes around and hits another one.
* An instruction that isn't allowed, such as a write in a call that may only read, undoes the call and gives no data back. Only its caller could see that all gas is gone too.
* It says nothing about a program that gets stuck, such as at an instruction that the model doesn't have. `rules.py` names each of these that a call may reach, and proves nothing of such calls. None of the contracts here has a block that is stuck.
* The tree assumes what is in `Fair` in `Terms.antt`: that words are below 2^256 and addresses below 2^160, that nobody sends or gives back 4 GiB, that the call may write, and that STATICCALL changes nothing.
* It doesn't say that the program is what the source means. A model says what the contract is meant to do, and the proof leaves out the source and the compiler.

To trust it, read `Machine.antt`, `Shapes.antt`, `World.antt` and the theorem. `lift.py` and the notes of the compiler can only make a certificate fail.

## Ethereum's official tests

```sh
python3 evm/lifter/official.py FOLDER
```

The folder has the unpacked `fixtures_general_state_tests.tgz` of [ethereum/tests](https://github.com/ethereum/tests/releases/tag/v17.0), which isn't here. Each test is a transaction, with the state before and after it. The model is about one call of one contract, and leaves other contracts, hashes and gas to its parameters. So the comparison takes two steps:

1. `reference.py` runs the transaction with gas and all contracts. The state after it has to be the official one, with each balance and each log. That's so for all 18,803 that it runs, those with pairings of points on a curve too.
2. For each call of a contract in there, AnTT proves that the model comes to the same, if others answer what they did there: the stack, up to 4,096 bytes of memory and of the last reply, storage, logs, what is asked of others, and how the call ends. It was asked of 205,006 calls that differ from each other. For 205,001 the model gives the same, for none it doesn't, and 5 take AnTT too long, from the tests `Call10`, `static_Call10`, `Call50000` and `Callcode50000`. What is too long at first is asked again with 40 times the limit. What is still too long is now asked in pieces: each is about the whole run, but compares the bytes given to others for only some of the requests, and together they compare all. The numbers here are from before that. All of it took 35 minutes with 7 jobs. `--part 0/40` asks for a fortieth of the calls, and `--only NAME` for some tests.

No proof rests on `reference.py`. If it were wrong, the first step or the second would fail.

`test/plant_official.py` plants 15 mistakes in the model, and the tests notice each. They don't notice one in how SIGNEXTEND treats byte 30, which none of them has. `compare.py` tries that more often now.

What this leaves out, and so isn't known to be right:

* Of each test, all but 4,000 calls. Some make nearly the same call 50,000 times, and 298,644 calls are left out for that. `--most` changes it.
* 243 calls with more than 20,000 instructions, and 1,004 with more than 2 MB of code, memory and data.
* 5 transactions. Two would go through a loop about 10^76 times, and three ask for a hash with billions of rounds.
* 1,013 transactions that aren't valid.

Curves, pairings and hashes are contracts or parameters to the model, so no proof depends on how `reference.py` does them. Where a call runs out of gas, the model is compared up to there.
