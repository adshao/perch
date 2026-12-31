# SPDX-License-Identifier: Apache-2.0
"""Plant source bugs in the Solidity vault. The proof must fail for each.

A failed proof alone does not show that a program is wrong. So exercise.py also
finds a concrete run for each bug, and FINE below holds correct rewrites, which
the same generator must prove.
"""

from planting import plant
from prove import SOLIDITY, claims, preamble

SOURCE = SOLIDITY.read_text()
MINT = "amount * (s + 1) / (a + 1);"
MOVE = """            held[msg.sender] = h - shares;
            uint256 t = held[to];
            if (t > s - shares) revert();
"""
PAY_LATE = """            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
        }
        if (!token.transfer(msg.sender, paid)) revert();
        return true;
"""
BUGS = {
    "cache both balances, so sending to oneself mints": (
        MOVE,
        """            uint256 t = held[to];
            if (t > s - shares) revert();
            held[msg.sender] = h - shares;
""",
    ),
    "round the mint up": (MINT, "(amount * (s + 1) + a) / (a + 1);"),
    "credit the receiver one share too many": (
        "held[to] = t + shares;",
        "held[to] = t + shares + 1;",
    ),
    "debit the receiver's slot": (
        "held[msg.sender] = h - shares;\n            uint",
        "held[to] = h - shares;\n            uint",
    ),
    "skip the balance check": (
        "h > s || shares > h) revert();\n        unchecked {\n            held",
        "h > s) revert();\n        unchecked {\n            held",
    ),
    "forget to burn from the supply": ("supply = s - shares;", "supply = s;"),
    "pay out before the writes": (
        PAY_LATE,
        """            if (!token.transfer(msg.sender, paid)) revert();
            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
        }
        return true;
""",
    ),
    "ignore a token that says no": (
        "if (!token.transferFrom(msg.sender, address(this), amount)) revert();",
        "token.transferFrom(msg.sender, address(this), amount);",
    ),
    "pay out the shares and not their value": (
        "token.transfer(msg.sender, paid)",
        "token.transfer(msg.sender, shares)",
    ),
}
FINE = {
    "read both balances first, with a case for oneself": (
        MOVE,
        """            if (to == msg.sender) return true;
            uint256 t = held[to];
            if (t > s - shares) revert();
            held[msg.sender] = h - shares;
""",
    ),
    "reorder the writes of a redemption": (
        "supply = s - shares;\n            held[msg.sender] = h - shares;",
        "held[msg.sender] = h - shares;\n            supply = s - shares;",
    ),
    "keep the token's answer in a variable": (
        "if (!token.transferFrom(msg.sender, address(this), amount)) revert();",
        "bool ok = token.transferFrom(msg.sender, address(this), amount);\n        if (!ok) revert();",
    ),
    "read the token before the writes": (
        PAY_LATE,
        """            Token t = token;
            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
            if (!t.transfer(msg.sender, paid)) revert();
        }
        return true;
""",
    ),
}

if __name__ == "__main__":
    plant(SOURCE, BUGS, FINE, preamble(), lambda code: claims("solidity", code, True)[0])
