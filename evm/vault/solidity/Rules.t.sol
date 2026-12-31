// SPDX-License-Identifier: Apache-2.0
pragma solidity 0.8.30;
import "./Vault.sol";

interface Vm {
    function load(address,bytes32) external view returns (bytes32);
    function store(address,bytes32,bytes32) external;
}

/// The rules of specs/Lib.antt as executable checks. `subject` can be any
/// implementation with the same storage layout.
abstract contract Rules {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    uint256 constant CAP = type(uint64).max;

    function subject() internal virtual returns (address);

    function put(address v, uint256 a, uint256 s, uint256 h) internal {
        vm.store(v, 0, bytes32(a));
        vm.store(v, bytes32(uint256(1)), bytes32(s));
        vm.store(v, bytes32(uint256(2)), bytes32(h));
    }
    function get(address v) internal view returns (uint256, uint256, uint256) {
        return (uint256(vm.load(v, 0)), uint256(vm.load(v, bytes32(uint256(1)))), uint256(vm.load(v, bytes32(uint256(2)))));
    }

    function check(bool minting, uint256 a, uint256 s, uint256 h, uint256 n) internal returns (bool ok) {
        address v = subject();
        put(v, a, s, h);
        bytes memory ret;
        (ok, ret) = v.call(abi.encodeWithSelector(minting ? Vault.deposit.selector : Vault.redeem.selector, n));
        (uint256 a1, uint256 s1, uint256 h1) = get(v);
        if (!ok) {
            require(ret.length == 0 && a1 == a && s1 == s && h1 == h, "rejection changed state");
            return ok;
        }
        require(abi.decode(ret, (bool)), "result");
        require((a + 1) * (s1 + 1) <= (a1 + 1) * (s + 1), "share price fell");
        (uint256 got, uint256 top, uint256 bottom) = minting ? (s1 - s, s, a) : (a - a1, a, s);
        require(n * (top + 1) < (got + 1) * (bottom + 1), "caller shorted");
        require(got > 0, "nothing received");
        require(a1 <= CAP && s1 <= CAP && h1 <= s1, "vault left unusable");
        require(minting ? a1 == a + n && h1 == h + got : s1 + n == s && h1 + n == h, "accounting");
    }

    function testFuzzDeposit(uint64 a, uint64 s, uint64 h, uint64 n) external {
        s = uint64(bound(s, CAP / 2));
        a = uint64(bound(a, CAP / 2));
        // Amounts straddle the remaining capacity.
        check(true, a, s, bound(h, s), bound(n, 2 * (CAP - a)));
    }
    function testFuzzRedeem(uint64 a, uint64 s, uint64 h, uint64 n) external {
        uint256 held = bound(h, s);
        check(false, a, s, held, bound(n, held));
    }
    function testFuzzAnyState(uint256 a, uint256 s, uint256 h, uint256 n, bool minting) external {
        bool ok = check(minting, a, s, h, n);
        require(!ok || (a <= CAP && s <= CAP && h <= s), "accepted a bad state");
    }
    function bound(uint256 x, uint256 top) internal pure returns (uint256) { return x % (top + 1); }
}

contract SolidityRules is Rules {
    function subject() internal override returns (address) { return address(new Vault()); }
    function testExamples() external {
        require(check(true, 0, 0, 0, 10));
        require(check(true, 20, 10, 10, 10));
        require(!check(true, 30, 15, 15, 1));
        require(check(false, 30, 15, 15, 15));
        require(!check(true, CAP, CAP, CAP, 1));
        require(!check(false, 5, 1, 2, 1));
    }
}
