// SPDX-License-Identifier: Apache-2.0
pragma solidity 0.8.30;

interface Token {
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

/// Independent Solidity version of ../src/main.rt.
contract Vault {
    uint256 internal assets;
    uint256 internal supply;
    mapping(address => uint256) internal held;
    Token internal token;
    uint256 internal constant CAP = type(uint64).max;

    function deposit(uint256 amount) external returns (bool) {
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
        if (!token.transferFrom(msg.sender, address(this), amount)) revert();
        return true;
    }

    function redeem(uint256 shares) external returns (bool) {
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

    /// Unlike the Rattle version, this debits first and has no case for
    /// sending to oneself.
    function transfer(address to, uint256 shares) external returns (bool) {
        uint256 s = supply;
        uint256 h = held[msg.sender];
        if (s > CAP || h > s || shares > h) revert();
        unchecked {
            held[msg.sender] = h - shares;
            uint256 t = held[to];
            if (t > s - shares) revert();
            held[to] = t + shares;
        }
        return true;
    }
}
