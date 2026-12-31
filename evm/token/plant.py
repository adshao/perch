# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in the token, one at a time, and see that the proofs then fail.

python3 evm/token/plant.py
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "tool"))

import refuse  # noqa: E402

MISTAKES = [
    ("a transfer takes nothing", "contract.rt", "giver.set(had - value);", "giver.set(had);"),
    ("a balance is given twice", "contract.rt", "taker.set(taker.get() + value);", "taker.set(taker.get() + value + value);"),
    ("the last token can't be sent", "contract.rt", "if had < value {", "if had <= value {"),
    ("no receiver is refused", "contract.rt", "if to.bits() == U256::ZERO {", "if false {"),
    ("an allowance isn't checked", "contract.rt", "if allowed < value {", "if false {"),
    ("an allowance isn't spent", "contract.rt", "left.set(allowed - value);", "left.set(allowed);"),
    ("the receiver's allowance is spent", "contract.rt", "at_mut(from.bits()).at_mut(spender.bits())", "at_mut(to.bits()).at_mut(spender.bits())"),
    ("a permit can be used again", "contract.rt", "set(nonce + U256::ONE)", "set(nonce)"),
    ("anybody can sign", "contract.rt", "|| found != holder", ""),
    ("a wrong signature is one of account 0", "contract.rt", "found.bits() == U256::ZERO ||", ""),
    ("a permit never ends", "contract.rt", "if env.time() > deadline {", "if false {"),
    ("the nonce isn't signed", "contract.rt", "data.set_word(128, nonce);", "data.set_word(128, value);"),
]  # fmt: skip

if __name__ == "__main__":
    sys.exit(refuse.main(HERE, MISTAKES))
