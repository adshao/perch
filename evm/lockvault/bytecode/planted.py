# SPDX-License-Identifier: Apache-2.0
"""Plant source bugs in the Solidity vault. The proof must fail for each.

A failed proof alone does not show that a program is wrong. So exercise.py also
finds a concrete run for each bug, and FINE below holds correct rewrites, which
the same generator must prove.
"""

from planting import plant
from prove import SOLIDITY, claims, preamble

SOURCE = SOLIDITY.read_text()
COLLECT = "if (!token.transferFrom(msg.sender, address(this), amount)) revert();"
PAY = "        if (!token.transfer(msg.sender, paid)) revert();\n"
TOLD = "if (!Borrower(msg.sender).onLoan(amount, fee)) revert();"
BUGS = {
    "let others in while the vault waits": ("        if (entered != 0) revert();\n", ""),
    "never take the lock": ("        entered = 1;\n", ""),
    "never give the lock back": ("        entered = 0;\n", ""),
    "open the lock before the payment": (PAY, "        entered = 0;\n" + PAY),
    "round the mint up": (
        "amount * (s + 1) / (a + 1);",
        "(amount * (s + 1) + a) / (a + 1);",
    ),
    "do not check the room after the collection": (
        "            if (amount > CAP - a) revert();\n",
        "",
    ),
    "forget to burn from the supply": ("supply = s - shares;", "supply = s;"),
    "ignore a token that says no": (COLLECT, COLLECT[len("if (!") : -len(") revert();")] + ";"),
    "pay out the shares and not their value": (
        "token.transfer(msg.sender, paid)",
        "token.transfer(msg.sender, shares)",
    ),
    "let the borrower back in": (
        "function lend(uint256 amount) external guarded returns",
        "function lend(uint256 amount) external returns",
    ),
    "lend small sums for free": ("amount / 1000 + 1;", "amount / 1000;"),
    "lend more than is recorded": (
        "if (a > CAP || amount > a) revert();",
        "if (a > CAP) revert();",
    ),
    "do not check the room for the fee": ("            if (fee > CAP - a) revert();\n", ""),
    "ignore a borrower that says no": (TOLD, "Borrower(msg.sender).onLoan(amount, fee);"),
    "record a fee that is not collected": (
        "transferFrom(msg.sender, address(this), amount + fee)",
        "transferFrom(msg.sender, address(this), amount)",
    ),
}
LOAN = f"""            if (!token.transfer(msg.sender, amount)) revert();
            {TOLD}
            if (!token.transferFrom(msg.sender, address(this), amount + fee)) revert();
"""
# Behind the lock these three act as the vault does, but the statement still refuses
# them. It fixes the storage that a contract without a lock could read during the
# token call, it lets a deposit read the vault only afterwards,
# and a loan reads the token's address again for the collection.
STRICT = {
    "pay before the burn": (
        """            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
        }
"""
        + PAY,
        """            if (!token.transfer(msg.sender, paid)) revert();
            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
        }
""",
    ),
    "read the vault before the collection": (
        "        " + COLLECT + "\n        uint256 a = assets;\n",
        "        uint256 a = assets;\n        " + COLLECT + "\n",
    ),
    "read the token's address once for a loan": (
        LOAN,
        LOAN.replace("token.", "t.").replace(
            "            if", "            Token t = token;\n            if", 1
        ),
    ),
}
FINE = {
    "keep the token's answer in a variable": (
        COLLECT,
        "bool ok = token.transferFrom(msg.sender, address(this), amount);\n        if (!ok) revert();",
    ),
    "test the lock against its taken value too": (
        "if (entered != 0) revert();",
        "if (entered > 0) revert();",
    ),
    "check the supply before the assets": (
        "if (a > CAP || s > CAP || h > s) revert();",
        "if (s > CAP || a > CAP || h > s) revert();",
    ),
    "work out what is owed first": (
        LOAN,
        "            uint256 due = amount + fee;\n" + LOAN.replace("amount + fee", "due"),
    ),
}

if __name__ == "__main__":
    plant(SOURCE, BUGS | STRICT, FINE, preamble(), lambda code: claims("solidity", code)[0])
