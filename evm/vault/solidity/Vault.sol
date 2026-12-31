// SPDX-License-Identifier: Apache-2.0
pragma solidity 0.8.30;

/// Independent Solidity version of ../src/main.rt. Slots 0, 1 and
/// 2 hold total assets, total shares and the shares of a single holder.
contract Vault {
    uint256 internal assets;
    uint256 internal supply;
    uint256 internal held;
    uint256 internal constant CAP = type(uint64).max;

    function deposit(uint256 amount) external returns (bool) {
        uint256 a = assets;
        uint256 s = supply;
        uint256 h = held;
        if (a > CAP || s > CAP || h > s) revert();
        unchecked {
            if (amount > CAP - a) revert();
            uint256 minted = amount * (s + 1) / (a + 1);
            if (minted == 0 || minted > CAP - s) revert();
            assets = a + amount;
            supply = s + minted;
            held = h + minted;
        }
        return true;
    }

    function redeem(uint256 shares) external returns (bool) {
        uint256 a = assets;
        uint256 s = supply;
        uint256 h = held;
        if (a > CAP || s > CAP || h > s || shares > h) revert();
        unchecked {
            uint256 paid = shares * (a + 1) / (s + 1);
            if (paid == 0) revert();
            assets = a - paid;
            supply = s - shares;
            held = h - shares;
        }
        return true;
    }
}
