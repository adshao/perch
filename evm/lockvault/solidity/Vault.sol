// SPDX-License-Identifier: Apache-2.0
pragma solidity 0.8.30;

interface Token {
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

interface Borrower {
    function onLoan(uint256 amount, uint256 fee) external returns (bool);
}

/// Independent Solidity version of ../src/main.rt.
contract Vault {
    uint256 internal assets;
    uint256 internal supply;
    mapping(address => uint256) internal held;
    Token internal token;
    uint256 internal entered;
    uint256 internal constant CAP = type(uint64).max;

    modifier guarded() {
        if (entered != 0) revert();
        entered = 1;
        _;
        entered = 0;
    }

    /// Reads the vault only after the token has run.
    function deposit(uint256 amount) external guarded returns (bool) {
        if (!token.transferFrom(msg.sender, address(this), amount)) revert();
        uint256 a = assets;
        uint256 s = supply;
        uint256 h = held[msg.sender];
        if (a > CAP || s > CAP || h > s) revert();
        unchecked {
            if (amount > CAP - a) revert();
            uint256 minted = amount * (s + 1) / (a + 1);
            if (minted == 0 || minted > CAP - s) revert();
            assets = a + amount;
            supply = s + minted;
            held[msg.sender] = h + minted;
        }
        return true;
    }

    function redeem(uint256 shares) external guarded returns (bool) {
        uint256 a = assets;
        uint256 s = supply;
        uint256 h = held[msg.sender];
        if (a > CAP || s > CAP || h > s || shares > h) revert();
        uint256 paid;
        unchecked {
            paid = shares * (a + 1) / (s + 1);
            if (paid == 0) revert();
            assets = a - paid;
            supply = s - shares;
            held[msg.sender] = h - shares;
        }
        if (!token.transfer(msg.sender, paid)) revert();
        return true;
    }

    /// A flash loan: the caller is paid, is told, and has to give back more.
    function lend(uint256 amount) external guarded returns (bool) {
        uint256 a = assets;
        if (a > CAP || amount > a) revert();
        unchecked {
            uint256 fee = amount / 1000 + 1;
            if (fee > CAP - a) revert();
            if (!token.transfer(msg.sender, amount)) revert();
            if (!Borrower(msg.sender).onLoan(amount, fee)) revert();
            if (!token.transferFrom(msg.sender, address(this), amount + fee)) revert();
            assets = a + fee;
        }
        return true;
    }
}
