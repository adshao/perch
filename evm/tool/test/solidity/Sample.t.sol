// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

import {IOther, ISample} from "../interface/ISample.sol";
import {Sample} from "./Sample.sol";

struct Log {
    bytes32[] topics;
    bytes data;
    address emitter;
}

interface Vm {
    function getCode(string calldata) external view returns (bytes memory);
    function envString(string calldata) external view returns (string memory);
    function deal(address, uint256) external;
    function warp(uint256) external;
    function roll(uint256) external;
    function fee(uint256) external;
    function coinbase(address) external;
    function prevrandao(uint256) external;
    function txGasPrice(uint256) external;
    function blobBaseFee(uint256) external;
    function blobhashes(bytes32[] calldata) external;
    function record() external;
    function accesses(address) external returns (bytes32[] memory reads, bytes32[] memory writes);
    function recordLogs() external;
    function getRecordedLogs() external returns (Log[] memory);
    function load(address, bytes32) external view returns (bytes32);
    function readFile(string calldata) external view returns (string memory);
    function parseJsonString(string calldata, string calldata) external pure returns (string memory);
    function parseJsonUint(string calldata, string calldata) external pure returns (uint256);
    function parseBytes(string calldata) external pure returns (bytes memory);
    function toString(address) external pure returns (string memory);
}

/// Another contract, which sometimes refuses.
contract Other is IOther {
    uint256 public poked;

    error Refused(uint256 x);

    function twice(uint256 x) external pure returns (uint256) {
        if (x % 7 == 0) revert Refused(x);
        return x * 2;
    }

    function join(string calldata a, bytes calldata b) external pure returns (string memory, uint8) {
        return (string.concat(a, string(b)), uint8(b.length));
    }

    function poke(int24 x) external {
        require(x != 3, "three");
        poked = uint24(x);
    }

    function pay(address[] calldata to) external payable returns (bool) {
        return to.length % 2 == 0 && msg.value % 3 != 1;
    }

    function relabel(uint256 x, ISample.Label calldata label) external pure returns (ISample.Label memory, uint256) {
        if (x % 7 == 0) revert Refused(x);
        return (ISample.Label(label.a, string.concat(label.text, "!"), label.b), x);
    }
}

/// Answers every call with something that doesn't fit what was asked.
contract Liar {
    fallback() external payable {
        uint256 r = uint256(keccak256(msg.data));
        bytes memory out = abi.encode(r % 3 == 0 ? r : r % 100, r % 5 == 0 ? r : 64, r % 40, r, r);
        assembly {
            return(add(out, 32), mod(shr(20, r), 161))
        }
    }

    receive() external payable {}
}

/// Runs in the storage of whoever lends itself to it.
contract Lent {
    uint256 a;

    function change(uint256 x) external returns (uint256, address) {
        require(x != 5);
        a = x;
        return (x, address(this));
    }
}

contract SampleTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    address solidity;
    address perch;
    address far;
    address further;
    address[4] others;
    uint256 seed;

    event Which(bytes call);
    event Different(bytes solidity, bytes perch);
    event Gas(string what, uint256 solidity, uint256 perch);

    function create(bytes memory code, bytes memory arguments) internal returns (address made) {
        code = abi.encodePacked(code, arguments);
        assembly {
            made := create(0, add(code, 32), mload(code))
        }
    }

    /// The contract's code with the addresses of its parts, which Foundry puts in by itself if it compiles the contract.
    function linked() internal view returns (bytes memory code) {
        string memory text = vm.readFile(vm.envString("ARTIFACT"));
        code = bytes(vm.parseJsonString(text, ".bytecode.object"));
        string memory places = ".bytecode.linkReferences['src/contract.rt']";
        for (uint256 i; i < 2; ++i) {
            bytes memory name = bytes(vm.toString(i == 0 ? far : further));
            uint256 at = vm.parseJsonUint(text, string.concat(places, i == 0 ? ".Far[0].start" : ".Further[0].start"));
            for (uint256 j; j < 40; ++j) code[2 + 2 * at + j] = name[2 + j];
        }
        return vm.parseBytes(string(code));
    }

    /// A part only runs for the contract: its own address would let anybody say what the constructor kept.
    function testPartsAlone() public {
        for (uint256 i; i < 2; ++i) {
            address part = i == 0 ? far : further;
            (bool ok, bytes memory out) = part.call(abi.encode(1, 2, ISample.limits.selector));
            require(!ok && out.length == 0, "a part runs alone");
            (ok,) = part.staticcall(abi.encodePacked(abi.encode(1, 2), ISample.limits.selector));
            require(!ok, "a part runs alone");
        }
    }

    function setUp() public {
        address[] memory friends = new address[](3);
        bytes memory arguments = abi.encode("A name", uint64(40), friends);
        solidity = create(type(Sample).creationCode, arguments);
        far = create(vm.getCode("out/ISampleFar.json"), "");
        further = create(vm.getCode("out/ISampleFurther.json"), "");
        perch = create(linked(), arguments);
        require(perch != address(0), "not created");
        others = [address(new Other()), address(new Liar()), address(0x1234), address(new Lent())];
        vm.deal(address(this), 1e30);
    }

    function next(uint256 below) internal returns (uint256) {
        seed = uint256(keccak256(abi.encode(seed)));
        return seed % below;
    }

    /// Foundry puts a message of its own in place of an empty error, if there is no contract at an address.
    function plain(bytes memory out) internal pure returns (bytes memory) {
        if (out.length < 96) return out;
        bytes32 text;
        assembly {
            text := mload(add(out, 96))
        }
        bool none = bytes28(text) == bytes28("call to non-contract address")
            || bytes28(text) == bytes28("delegatecall to non-contract");
        return none ? bytes("") : out;
    }

    function both(bytes memory call, uint256 value) internal returns (bool ok) {
        vm.record();
        vm.recordLogs();
        bytes memory a;
        bytes memory b;
        bool fine;
        (ok, a) = solidity.call{value: value, gas: 100000000}(call);
        (fine, b) = perch.call{value: value, gas: 100000000}(call);
        if (!ok) a = plain(a);
        if (!fine) b = plain(b);
        // Solidity has a panic for a length that no memory has, where it copies a struct of the input.
        if (!ok && !fine && b.length == 0 && keccak256(a) == keccak256(abi.encodeWithSignature("Panic(uint256)", 0x41))) {
            a = "";
        }
        if (ok && fine && bytes4(call) == ISample.make.selector) {
            // The addresses depend on who creates, and have to have the same code.
            (address c, address d) = abi.decode(a, (address, address));
            (address e, address f) = abi.decode(b, (address, address));
            require(c.codehash == e.codehash && d.codehash == f.codehash, "different contracts");
        } else if (ok && fine && bytes4(call) == ISample.limited.selector) {
            // What Lent gives back has the address of whoever it runs for.
            (bool c, bytes memory d) = abi.decode(a, (bool, bytes));
            (bool e, bytes memory f) = abi.decode(b, (bool, bytes));
            (d, f) = (c ? d : plain(d), e ? f : plain(f));
            (bytes32 g, bytes32 h) = (keccak256(d), keccak256(f));
            if (c && d.length == 64) (g, h) = (bytes32(d), bytes32(f));
            require(c == e && d.length == f.length && g == h, "different answers with a limit on gas");
        } else if (ok != fine || (keccak256(a) != keccak256(b) && bytes4(call) != ISample.lend.selector)) {
            emit Which(call);
            emit Different(a, b);
            require(false, "different answers");
        }
        Log[] memory logs = vm.getRecordedLogs();
        bytes32 x;
        bytes32 y;
        for (uint256 i; i < logs.length; ++i) {
            bytes32 h = keccak256(abi.encode(logs[i].topics, logs[i].data));
            if (logs[i].emitter == solidity) x = keccak256(abi.encode(x, h));
            if (logs[i].emitter == perch) y = keccak256(abi.encode(y, h));
        }
        require(x == y, "different logs");
        (, bytes32[] memory p) = vm.accesses(solidity);
        (, bytes32[] memory q) = vm.accesses(perch);
        for (uint256 i; i < p.length; ++i) require(vm.load(solidity, p[i]) == vm.load(perch, p[i]), "different storage");
        for (uint256 i; i < q.length; ++i) require(vm.load(solidity, q[i]) == vm.load(perch, q[i]), "different storage");
    }

    function number() internal returns (uint256) {
        uint256 kind = next(6);
        if (kind == 0) return next(type(uint256).max) >> next(256);
        if (kind == 1) return uint256(-int256(next(300)));
        if (kind == 2) return uint256(1) << next(256);
        if (kind == 3) return (uint256(1) << next(256)) - 1;
        return next(12);
    }

    function text() internal returns (bytes memory out) {
        out = new bytes(next(3) == 0 ? next(200) : next(5) * 16);
        for (uint256 i; i < out.length; ++i) out[i] = bytes1(uint8(seed >> (i % 240)));
    }

    function list(uint256 bits) internal returns (uint256[] memory out) {
        out = new uint256[](next(7));
        for (uint256 i; i < out.length; ++i) out[i] = number() >> (next(30) == 0 ? 0 : 256 - bits);
    }

    function label() internal returns (ISample.Label memory) {
        return ISample.Label(uint16(number()), string(text()), address(uint160(number())));
    }

    function some() internal returns (bytes memory) {
        uint256 kind = next(48);
        address other = others[next(12) < 8 ? 0 : 1 + next(3)];
        uint256 near = next(3) == 0 ? uint256(3) : next(5);
        if (kind == 0) return abi.encodeWithSelector(ISample.numbers.selector, number(), number(), number(), number());
        if (kind == 1) {
            return abi.encodeWithSelector(
                ISample.numbers.selector, uint8(number()), int64(int256(number())), bytes4(uint32(number())), number()
            );
        }
        if (kind == 2) return abi.encodeWithSelector(ISample.wide.selector, number(), number(), number(), number());
        if (kind == 3) {
            return abi.encodeWithSelector(ISample.wide.selector, number(), int128(int256(number())), uint128(number()), uint24(number()));
        }
        if (kind == 4) return abi.encodeWithSelector(ISample.point.selector, number(), number(), next(3), number());
        if (kind == 5) return abi.encodeWithSelector(ISample.point.selector, int24(int256(number())), uint128(number()), next(2), number() >> 1);
        if (kind < 8) return abi.encodeWithSelector(ISample.echo.selector, text(), list(256), text());
        if (kind == 8) return abi.encodeWithSelector(ISample.people.selector, list(160));
        if (kind == 9) return abi.encodeWithSelector(ISample.fail.selector, text(), number());
        if (kind == 10) return abi.encodeWithSelector(ISample.failEmpty.selector);
        if (kind == 11) {
            uint256 a = number();
            return abi.encodeWithSelector(ISample.order.selector, a, next(3) == 0 ? a : number(), int128(int256(number())), int128(int256(near)));
        }
        if (kind == 12) return abi.encodeWithSelector(ISample.push.selector, number());
        if (kind == 13) return abi.encodeWithSelector(ISample.pop.selector);
        if (kind == 14) return abi.encodeWithSelector(ISample.item.selector, next(9) == 0 ? number() : near);
        if (kind == 15) return abi.encodeWithSelector(ISample.note.selector, next(9) == 0 ? number() : near, number(), number());
        if (kind == 16) return abi.encodeWithSelector(ISample.noted.selector, near);
        if (kind == 17) return abi.encodeWithSelector(next(2) == 0 ? ISample.block_.selector : ISample.greeting.selector);
        if (kind == 18) return abi.encodeWithSelector(ISample.calls.selector, other, number(), text(), text());
        if (kind == 19) return abi.encodeWithSelector(ISample.pokes.selector, other, int24(int256(number())));
        if (kind == 20) return abi.encodeWithSelector(ISample.pays.selector, other, list(160));
        if (kind == 21) {
            // Code that fails without using all gas, or none, or a contract.
            uint256 which = next(4);
            bytes memory code = which == 0 ? bytes(hex"60006000fd") : which == 1 ? bytes("") : type(Lent).creationCode;
            return abi.encodeWithSelector(ISample.make.selector, code, number());
        }
        if (kind == 22) {
            bytes memory data = next(4) == 0 ? text() : abi.encodeWithSelector(Lent.change.selector, next(9));
            return abi.encodeWithSelector(ISample.lend.selector, others[3], data);
        }
        if (kind == 30) {
            uint256[] memory a = list(256);
            for (uint256 i; i < a.length; ++i) if (next(30) != 0) a[i] = uint256(int256(int24(int256(a[i]))));
            return abi.encodeWithSelector(ISample.signs.selector, a, list(32));
        }
        if (kind == 31) return abi.encodeWithSelector(ISample.place.selector, next(9) == 0 ? number() : near, number(), number());
        if (kind == 32) return abi.encodeWithSelector(ISample.placed.selector, next(9) == 0 ? number() : near);
        if (kind == 34 || kind == 35) return abi.encodeWithSelector(ISample.setLabel.selector, next(3), label());
        if (kind == 36) return abi.encodeWithSelector(ISample.labelOf.selector, next(3));
        if (kind == 37) {
            ISample.Point memory p = ISample.Point(int24(int256(number())), uint128(number()), next(2) == 0);
            return abi.encodeWithSelector(ISample.deep.selector, number(), ISample.Deep(number(), label(), p, list(256)));
        }
        if (kind == 38) return abi.encodeWithSelector(ISample.relabels.selector, other, number(), label());
        if (kind == 39) return abi.encodeWithSelector(ISample.mode.selector, next(9) == 0 ? number() : near);
        if (kind == 40) return abi.encodeWithSelector(ISample.echoed.selector, text(), list(256));
        if (kind == 41) return abi.encodeWithSelector(next(2) == 0 ? ISample.limits.selector : ISample.limitsHere.selector);
        if (kind == 42) return abi.encodeWithSelector(next(2) == 0 ? ISample.spread.selector : ISample.pointed.selector, number(), number());
        if (kind == 33) {
            return abi.encodeWithSelector(ISample.pack.selector, uint24(number()), int56(int256(next(5) == 0 ? 7 : number())), next(2) == 0);
        }
        if (kind == 43) {
            // One of the last blocks, one of the blobs, or none.
            uint256 which = next(3) == 0 ? number() : next(2) == 0 ? near : block.number - next(block.number < 300 ? block.number + 1 : 300);
            return abi.encodeWithSelector(ISample.chain.selector, which, next(9) == 0 ? address(uint160(number())) : other);
        }
        if (kind == 44) return abi.encodeWithSelector(ISample.codeOf.selector, next(9) == 0 ? address(uint160(number())) : other);
        if (kind == 45) {
            uint256 base = next(3) == 0 ? number() : next(2) == 0 ? next(310) : next(1 << (1 + next(130)));
            return abi.encodeWithSelector(ISample.power.selector, base, next(5) == 0 ? number() : next(next(2) == 0 ? 80 : 6));
        }
        if (kind == 46) return abi.encodeWithSelector(ISample.bits.selector, number(), number());
        if (kind == 47) {
            // Too little gas, just enough, or all. What is asked costs the same for both.
            if (next(3) == 0) {
                bytes memory change = abi.encodeWithSelector(Lent.change.selector, next(9));
                return abi.encodeWithSelector(ISample.limited.selector, 2, next(2) == 0 ? next(100) : 200000, others[3], change);
            }
            uint256 limit = next(4) == 0 ? number() : next(1500);
            return abi.encodeWithSelector(ISample.limited.selector, next(2), limit, others[0], abi.encodeWithSelector(IOther.twice.selector, number()));
        }
        if (kind > 24) {
            (uint256 a, uint256 b) = (number(), next(3) == 0 ? number() : next(40));
            (uint256 c, uint256 d) = (next(5) == 0 ? 1 << 63 : number(), next(5) == 0 ? type(uint256).max : number());
            return abi.encodeWithSelector(
                ISample.arithmetic.selector, next(16), uint32(a), uint32(b), int64(int256(c)), int64(int256(d))
            );
        }
        if (kind == 23) return abi.encodeWithSelector(next(2) == 0 ? bytes4(uint32(seed)) : ISample.name.selector, number());
        return next(2) == 0 ? abi.encodeWithSignature("same(uint256)", number()) : abi.encodeWithSignature("same(address)", number() >> 90);
    }

    uint256 works;

    /// forge-config: default.fuzz.runs = 3000
    function testFuzzCalls(uint256 s) public {
        seed = s;
        vm.warp(next(1 << 40));
        vm.roll(next(1 << 40));
        vm.fee(next(1 << 40));
        vm.coinbase(address(uint160(next(1 << 160))));
        vm.prevrandao(next(1 << 255));
        vm.txGasPrice((1 << 41) + next(1 << 40));
        vm.blobBaseFee(1 + next(1 << 40));
        bytes32[] memory blobs = new bytes32[](next(4));
        for (uint256 i; i < blobs.length; ++i) blobs[i] = bytes32((uint256(1) << 248) | (next(1 << 247)));
        vm.blobhashes(blobs);
        for (uint256 i; i < 20; ++i) {
            bytes memory data = some();
            uint256 damage = next(12);
            if (damage == 0) {
                uint256 cut = next(data.length + 1);
                assembly {
                    mstore(data, cut)
                }
            } else if (damage == 1) {
                uint256 at = next(data.length);
                data[at] = bytes1(uint8(data[at]) ^ uint8(1 << next(8)));
            } else if (damage == 2) {
                data = abi.encodePacked(data, text());
            }
            bool pays = bytes4(data) == ISample.pays.selector || bytes4(data) == ISample.mode.selector || bytes4(data) == ISample.limited.selector || data.length == 0;
            if (both(data, next(pays ? 2 : 15) == 0 ? next(100) : 0)) ++works;
        }
    }

    function testFuzzConstructor(string calldata named, uint64 start, address[] calldata friends, uint256 cut) public {
        bytes memory arguments = abi.encode(named, start, friends);
        if (cut % 3 == 0) {
            uint256 at = (cut >> 9) % arguments.length;
            arguments[at] = bytes1(uint8(cut >> 200));
        }
        address a = create(type(Sample).creationCode, arguments);
        address b = create(linked(), arguments);
        require((a == address(0)) == (b == address(0)), "only one was created");
        if (a == address(0)) return;
        for (uint256 i; i < 2; ++i) require(vm.load(a, bytes32(i)) == vm.load(b, bytes32(i)), "different storage");
    }

    /// Each of these is what was set, so no two were mixed up, and none is only right because it is zero.
    function testChain() public {
        ISample made = ISample(payable(perch));
        vm.roll(1000);
        vm.coinbase(address(11));
        vm.prevrandao(uint256(12));
        vm.txGasPrice(13);
        bytes32[] memory blobs = new bytes32[](2);
        blobs[1] = bytes32(uint256(15) | (uint256(1) << 248));
        vm.blobhashes(blobs);
        uint256[] memory a = made.chain(999, others[0]);
        require(a[0] == uint160(tx.origin) && tx.origin != address(this) && a[1] == 13 && a[2] == 11 && a[3] == 12, "chain");
        require(a[4] == block.gaslimit && a[4] != 0 && a[5] == block.blobbasefee && a[5] != 0 && a[6] == uint256(blockhash(999)) && a[6] != 0, "chain");
        require(a[7] == 0 && a[8] == uint256(others[0].codehash) && a[8] != 0, "chain");
        require(made.chain(1, others[0])[7] == uint256(blobs[1]), "chain");
        require(keccak256(made.codeOf(others[0])) == others[0].codehash, "code");
        require(made.power(10, 77) == 10 ** 77 && made.power(2, 255) == 1 << 255, "power");
        (bool fits,) = perch.staticcall(abi.encodeCall(ISample.power, (10, 78)));
        require(!fits && made.power(306, 31) == 306 ** 31 && made.power(0, 0) == 1, "power");
        (uint256 p, uint256 zeros, uint256 folded) = made.bits(3, 300);
        unchecked {
            require(p == uint256(3) ** zeros * uint256(3) ** 46 && zeros == 254 && folded == 10 ** 18 + 255, "bits");
        }
    }

    /// All the ether goes to the address without a call, what was written stays, and so does the contract.
    function testFuzzFinish(uint256 before, uint256 value, address to) public {
        (before, value) = (before % 1000, value % 1000);
        vm.deal(solidity, before);
        vm.deal(perch, before);
        if (to == solidity || to == perch || to == address(this)) to = address(0x1234);
        uint256 had = to.balance;
        require(both(abi.encodeCall(ISample.finish, (to)), value), "it failed");
        require(to.balance == had + 2 * (before + value), "other ether");
        require(solidity.balance == 0 && perch.balance == 0 && perch.code.length != 0, "not finished");
        require(both(abi.encodeWithSelector(ISample.pack.selector, 1, 2, true), 0), "it is gone");
    }

    /// Most random calls have to work, or the test above tests little.
    function testRate() public {
        for (uint256 s = 1; s <= 100; ++s) testFuzzCalls(s);
        require(works > 1000, "too few calls work");
    }

    function gas(address to, bytes memory call) internal returns (uint256) {
        (bool ok,) = to.call(call);
        uint256 before = gasleft();
        (ok,) = to.call(call);
        return before - gasleft();
    }

    function testGas() public {
        bytes memory call = abi.encodeCall(ISample.push, (5));
        emit Gas("push", gas(solidity, call), gas(perch, call));
        call = abi.encodeCall(ISample.echo, ("some text", new uint256[](5), "more"));
        emit Gas("echo", gas(solidity, call), gas(perch, call));
        call = abi.encodeCall(ISample.greeting, ());
        emit Gas("greeting", gas(solidity, call), gas(perch, call));
        call = abi.encodeWithSignature("same(uint256)", 5);
        emit Gas("same", gas(solidity, call), gas(perch, call));
    }

    receive() external payable {}
}
