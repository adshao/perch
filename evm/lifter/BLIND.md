# A blind test of the rules

Perch was called Crotal at the time. The text below is as it was committed then, in a private repository. This repository has a new history, so the commits that are named here aren't in it, and a reader can't check the order of events from it.

This was written and committed before anybody looked at which contracts would be drawn. What was found is at the end.

## What is tested

`crotal rules` as it is in the commit `7b6901d70`. Nothing of the tool changes until all contracts were run and scored. It gets the bytecode from the chain and the names of the functions, nothing else.

## How the contracts are drawn

* The list is that of the incidents in the public repository DeFiHackLabs, all years. Each is known by its date and its name as they are written there.
* The order is by the SHA-256 of `7b6901d70`, a space, the date as eight digits, a space, and the name. So nobody can choose it.
* From the top of that order, the first ten are taken that are on Ethereum's main chain, and whose cause is in the code of a contract that can still be read there. An incident is passed over if its cause is a stolen key, a website or a compiler, if the contract is one of the twelve that the tool was tried on before, or if the address of the contract can't be found. Each that is passed over is listed with the reason.
* A flaw that this tool can't be expected to find, such as a price that can be moved, is no reason to pass one over.
* If the code is behind a proxy, it is the code behind it at the time of the incident that is run.

## How they are scored

Before a contract is run, this is written down and committed: its address, the function with the flaw, and what the flaw is.

| | |
| --- | --- |
| Found | The function with the flaw is named by a question whose answer leads to the flaw, and under that question and reason no more than three functions are named for anybody |
| Weak | It is named, but among more than three, or for a reason that doesn't lead to the flaw |
| Missed | It isn't named, or what is proved of it says nothing of the flaw |
| Not run | The tool crashes, finds no certificate, or takes more than an hour |

If in doubt, the lower one counts.

## What was drawn, and what is wrong in each

This part was written and committed before any of them was run. All that had been asked of their code was how long it is. The first ten on Ethereum's main chain are at places 1 to 15 of the order. Passed over were only 3 FutureSwap and 11 dForce (Arbitrum), 4 ZABU Finance (Avalanche), and 6 Unverified_8490 and 7 Transit Swap (BNB Chain).

The last column says which answer leads to the flaw. If there is none, the best that the contract can get is Weak.

| | Contract with the flaw | Function | What is wrong | What counts |
| --- | --- | --- | --- | --- |
| 1 | Bancor's `BancorNetwork`, `0x5f58058C0eC971492166763c8C22632B583F667f` | `safeTransferFrom(address,address,address,uint256)` | Anybody can have the contract move the tokens of those who approved it. If `safeTransfer` and `safeApprove` are open too, that is the same flaw and counts as one | Whom it calls: the call gives the address |
| 2 | Edel's price of wrapped xStocks, `0x4C2c9DF4559d80E0a7aA3C7F281704A7992f4CE2` | `latestAnswer()`, `latestRoundData()` | The price follows a rate that anybody can raise by a gift | None |
| 5 | The owner of the token JAKE, `0x237d59bF98Ec4f4F013bc35D66f22d2Bc9504b3F` | `burn(uint256)`, and buying by a plain payment | Selling gives back more ether than buying took | None |
| 8 | Dough Finance's `ConnectorDeleverageParaswap`, `0x9f54e8eAa9658316Bb8006E03FFF1cb191AafBE6` | `executeOperation(address[],uint256[],uint256[],address,bytes)`, or `flashloanReq(bool,address[],uint256[],uint256[],address[],uint256[],bytes[])`, where that data comes in | Calls any address with any data that the caller gives | Whom it calls: the call gives the address, or it is worked out |
| 9 | TrustedVolumes' order contract, `0x88eb28009351Fb414A5746F5d8CA91cdc02760d8`, behind `0xeEeEEe53033F7227d488ae83a27Bc9A9D5051756` | The one with selector `0x4112e1c2`, and `registerAllowedOrderSigner(address,bool)` | Whether a signer may sign is asked of one address, and the tokens are taken from another | None |
| 10 | Conic's `CurveLPOracleV2`, `0x7b528B4Fd3E9f6b1701817C83f2CcB16496Ba03e` | `getUSDPrice(address)` | Accepts a pool whose price was moved by up to 2% | None |
| 12 | AutoPooledTradingBot, `0x879e993e2E37DE3b47F38C13858e1f337D51448B` | `withdrawInvestment(uint256)` | Pays, but leaves the caller's shares as they were | The books: of the shares or of what was put in |
| 13 | SuperRare's staking, `0xfFB512B9176D527C5D32189c3e310Ed4aB2Bb9eC` | `updateMerkleRoot(bytes32)` | The test of who calls is always true, so anybody can say who gets how much | Who is let, or any answer that says that anybody can change that word |
| 14 | UwU Lend's `sUSDePriceProviderBUniCatch`, `0xd252953818bDf8507643c237877020398FA4B2E8` | `getPrice()` | Takes the median of prices of which half can be moved within one transaction | None |
| 15 | GoodDollar's `GoodFundManager`, `0x4a37a8d7cdb43d89b4dbd7ecfaeaf9bd39e24929`, behind `0x0c6C80D2061afA35E160F3799411d83BDEEA0a5A` | `collectInterest(address[],bool)` | Believes any contract that the caller names | Whom it calls: the call gives the address, or it is worked out |

So at most five of ten can be found. The other five are wrong by what a price or a number means, and this tool asks nothing about that.

## What was found

Two of ten found, five weak, three missed. All ten ran to the end, in 1.7 to 19 minutes each on a busy machine with ten cores.

| | | Score | What the report says |
| --- | --- | --- | --- |
| 1 | Bancor | Found | `safeTransferFrom`, `safeTransfer`, `safeApprove` and `0x89f9cc61` call an address that is given with the call. The first three are the flaw. In all, 19 functions are named for anybody by one question or another |
| 2 | Edel | Missed | Nobody can do anything: proved, and no help |
| 5 | JAKE | Weak | `burn` can send ether, and so can 19 others |
| 8 | Dough Finance | Weak | `flashloanReq` can make others act, as can two others. That any address can be called with any data isn't said: `executeOperation` does that, and it is said to be only for Aave's pool |
| 9 | TrustedVolumes | Weak | `0x4112e1c2` is the only one that can send ether, make others act, or call an address that is given. It is where the flaw is, but no answer says what is wrong. `registerAllowedOrderSigner` isn't named |
| 10 | Conic | Missed | As Edel |
| 12 | AutoPooledTradingBot | Weak | `withdrawInvestment` can send ether, as can three others. No books were found, so nothing says that the shares stay as they were |
| 13 | SuperRare | Weak | `updateMerkleRoot` is one of two named under one reason, but the reason is wrong. It is said to change an address that is called, in word 2. That word counts the rounds and nobody is called there. What is wrong is that anybody can change word 0, and no question asks that |
| 14 | UwU Lend | Missed | As Edel |
| 15 | GoodDollar | Found | `collectInterest` and `0x4f1ef286` call an address that is given with the call |

Both that were found were found by the rule about whom a contract calls, the newest one. Of the five that could be found at all, three weren't.

Ten contracts are few: with two of ten, the true rate may well be anything from 3% to 56%. And where a report says that something is proved, that held: none of the ten flaws is a way to do what the report says nobody can.

What would have found the other three:

* **SuperRare.** A question that isn't asked: who can set a word of storage to a value of their own.
* **Dough Finance.** A test that the caller is one fixed contract isn't a test of who is let, if that contract calls back for anybody. The report should say so of such a caller, and still name the function.
* **AutoPooledTradingBot.** Books where a person has more than one number, and the total is kept in another unit.

The other five are wrong by what a price or a number means. That takes a statement about the one contract, written by somebody who knows what it is for. No question that is the same for all contracts finds it.

These ten are used up now. Whatever is changed because of them has to be tried on contracts drawn anew.

# The second blind test

This too was written and committed before anybody looked at which contracts would be drawn. All is as in the first one, but for this:

* The tool is `crotal rules` as it is in the last commit before the one that adds this text. Its number, as nine digits, takes the place of `7b6901d70` in the order.
* The ten contracts of the first test are passed over too, as the tool was changed because of them.
* What counts is written down with the answers, before anything is run. These answers may lead to a flaw now that didn't then: that a word is set to what the call says, that someone who is let may call back for anybody, and that one of several numbers of an address doesn't add up. What is named as "maybe anybody through" someone is named for anybody.

## What was drawn the second time, and what is wrong in each

This part was written and committed before any of them was run. All that had been asked of their code was how long it is, and what two proxies pointed to at the time. The seed is `ee19554f1`. The first ten on Ethereum's main chain are at places 1 to 24 of the order. Passed over were 2 BscInitcodeToken, 4 Spartan, 5 Poolz, 7 BabyBurn, 8 ORAC, 10 TCH, 16 ABCCApp, 18 FourMeme, 21 ULME and 23 DHC (BNB Chain), 13 PolterFinance (Fantom), 17 MidasCapital (Polygon) and 20 XocolatlLiquidator (Base). So was 6 AdsharesBridge: there the bridge's own account asked for tokens that nothing stood behind, and the contract does what that account says, as it should.

| | Contract with the flaw | Function | What is wrong | What counts |
| --- | --- | --- | --- | --- |
| 1 | Schnoodle's `SchnoodleV9`, `0xeac2a259f3ebb8fd1097aeccaa62e73b6e43d5bf`, behind `0xD45740aB9ec920bEdBD9BAb2E863519E59731941` | `transferFrom(address,address,uint256)` | What it takes from the allowance is divided by so much that it is zero, so anybody can move anybody's tokens | None |
| 3 | NFT Trader's `BatchSwap`, `0xC310e760778ECBca4C65B6C559874757A4c4Ece0` | `closeSwapIntent(address,uint256)`, `editCounterPart(uint256,address)` | The one who gets the first half of a swap can name another one in their place before the second half is taken | None |
| 9 | `KolanHook`, `0x0136feCf49E0217BFd2D9551E8e7b05f174Ba8eC` | `accept(uint256)` | Puts the ether of others where the price is now, which can be moved within one transaction | None |
| 11 | Harvest Finance's `CRVStrategyStableMainnet`, `0xD55aDA00494D96CE1029C201425249F9dFD216cc` | `investedUnderlyingBalance()`, `depositArbCheck()` | Values what it has at a price that can be moved, and accepts up to 3% | None |
| 12 | `DeezNutz`, `0xb57E874082417b66877429481473CF9FCd8e0b8a` | `transfer(address,uint256)`, `transferFrom(address,address,uint256)` | Who sends to themself gets more | The books: of the balances |
| 14 | Unifund, `0x152ad66bd57da8d539abaaf98d7c378621c36227` | `swapExactTokensForTokens(uint64,uint256,uint256,address[],uint256)` | If the last token is the first one too, what was spent isn't taken from what was gained | None. The books are of groups, not of addresses |
| 15 | `Hoppy`, `0xE5c6F5fEF89B64f36BfcCb063962820136bAc42F` | `transfer(address,uint256)`, `transferFrom(address,address,uint256)` | Anybody can have the contract sell its own tokens at any price. No report says so, it is what the example of the attack does | None |
| 19 | Bao's market, `0xDb3401beF8f66E7f6CD95984026c26a4F47eEe84`, behind `0xb0f8Fe96b4880adBdEDE0dDF446bd1e7EF122C4e` | `redeemUnderlying(uint256)` | A gift raises the rate, and what is taken for a payment is rounded down | None |
| 22 | Popsicle's `SorbettoFragola`, `0xc4ff55a4329f84f9Bf0F5619998aB570481EBB48` | `collectFees(uint256,uint256)`, `transfer(address,uint256)` | What fees one is owed isn't settled when shares are sent on, so the same shares earn them again | None |
| 24 | `USM`, `0x2a7FFf44C19f39468064ab5e5c304De01D591675` | `defund(address,uint256,uint256)` | Many small sales pay more than one large one | None |

So at most one of ten can be found. The first draw had five, this one has more that is wrong by what a number means.

One address was wrong at first. For 14 Unifund this said `0x489176b37cb9da4149940707ce39135adc41cec5`, since the example of the attack names that as the code for swaps. It is a library, which was run before this was noticed, and it doesn't have the function with the flaw. The contract itself has, and was run after this was corrected and committed. What is wrong and what counts stayed as they were.

## What was found the second time

None of ten found, nine weak, one missed. All ten ran to the end, in 4 to 59 minutes each on a computer that was very busy with other things.

| | | Score | What the report says |
| --- | --- | --- | --- |
| 1 | Schnoodle | Weak | `transferFrom` can make others act, and so can ten others. Nothing is said about allowances |
| 3 | NFT Trader | Weak | `closeSwapIntent` calls an address that is in storage, and `editCounterPart` changes a word that says whom the contract calls. That the one can be called in the middle of the other isn't said |
| 9 | KolanHook | Weak | `accept` can make others act, as can three others |
| 11 | Harvest Finance | Missed | Neither function is named. They only look |
| 12 | DeezNutz | Weak | `transfer` can make others act. No books were found for the balances, which share their word with other numbers. This was the only one of the ten that could have been found, and that limit was known |
| 14 | Unifund | Weak | The swap can send ether and run the code of others, as can some 15 others |
| 15 | Hoppy | Weak | Only `transfer` and `transferFrom` can send ether for anybody. That they sell at any price isn't said |
| 19 | Bao | Weak | `redeemUnderlying` can make others act, and so can ten others |
| 22 | Popsicle | Weak | `collectFees` can send ether, as can `deposit`. That what is owed isn't settled in a transfer isn't said |
| 24 | USM | Weak | `defund` can send ether, as can four others. The balances add up: proved |

Weak is worth little: in most of these contracts so many functions are named that the right one is likely to be among them. The three questions that were added after the first test found nothing here. Two answers were false alarms: in Bao's market the report says that maybe anybody can set two words, by `0xf2b3abbd` and `0xfca7820b`, and the code lets only the owner.

## What both say

Of 20 contracts that nobody chose, two were found. Six had a flaw that some question of this tool could lead to. The other 14 are wrong by what a price, a rate, an allowance or a debt means in that contract, and no question that is the same for all contracts asks about that. Somebody has to say what has to hold, such as that nobody takes out more than they put in, and that has to be proved of the contract. More rules of this kind wouldn't change much.
