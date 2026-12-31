// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

import {ILists, IMirror} from "../interface/ILists.sol";
import {Lists} from "./Lists.sol";

struct Log {
    bytes32[] topics;
    bytes data;
    address emitter;
}

interface Vm {
    function getCode(string calldata) external view returns (bytes memory);
    function envString(string calldata) external view returns (string memory);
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
contract Mirror is IMirror {
    error Refused(uint256[2] pair);

    function turn(ILists.Order[] calldata a, uint256[2] calldata pair)
        external
        pure
        returns (ILists.Order[] memory out, uint256[2] memory)
    {
        if (pair[0] % 7 == 0) revert Refused(pair);
        out = new ILists.Order[](a.length);
        for (uint256 i; i < a.length; ++i) out[i] = a[a.length - 1 - i];
        return (out, [pair[1], pair[0]]);
    }

    function look(bytes[] calldata a) external pure returns (string[] memory b, ILists.Point[] memory c) {
        b = new string[](a.length);
        c = new ILists.Point[](a.length);
        for (uint256 i; i < a.length; ++i) {
            b[i] = string.concat(string(a[i]), "!");
            c[i] = ILists.Point(-int24(uint24(i)), uint128(a[i].length));
        }
    }
}

/// Answers with lists that are sometimes damaged.
contract Liar {
    fallback() external {
        uint256 r = uint256(keccak256(msg.data));
        string[] memory b = new string[](r % 3);
        for (uint256 i; i < b.length; ++i) b[i] = string(new bytes((r >> 8) % 70));
        bytes memory out = abi.encode(b, new ILists.Point[]((r >> 16) % 3));
        uint256 at = (r >> 24) % out.length;
        if (r % 5 != 0) out[at] = bytes1(uint8(r >> 40));
        assembly {
            return(add(out, 32), mload(out))
        }
    }
}

contract ListsTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    address solidity;
    address perch;
    address far;
    address further;
    address[3] others;
    uint256 seed;
    uint256 works;
    uint256[32] tried;
    uint256[32] worked;

    event Which(bytes call);
    event Different(bytes solidity, bytes perch);
    event Gas(string what, uint256 solidity, uint256 perch);
    event Rate(uint256 kind, uint256 tried, uint256 worked);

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

    function setUp() public {
        bytes memory arguments = abi.encode(new ILists.Point[](2), [uint256(1), 2], new string[](1));
        solidity = create(type(Lists).creationCode, arguments);
        far = create(vm.getCode("out/IListsFar.json"), "");
        further = create(vm.getCode("out/IListsFurther.json"), "");
        perch = create(linked(), arguments);
        require(perch != address(0), "not created");
        others = [address(new Mirror()), address(new Liar()), address(0x1234)];
    }

    function next(uint256 below) internal returns (uint256) {
        seed = uint256(keccak256(abi.encode(seed)));
        return seed % below;
    }

    /// Foundry puts a message of its own in place of an empty error, if there is no contract at an address.
    function plain(bytes memory out) internal pure returns (bytes memory) {
        if (out.length < 96) return out;
        bytes32 start;
        assembly {
            start := mload(add(out, 96))
        }
        bool none = bytes28(start) == bytes28("call to non-contract address")
            || bytes28(start) == bytes28("delegatecall to non-contract");
        return none ? bytes("") : out;
    }

    function both(bytes memory call) internal returns (bool ok) {
        vm.record();
        vm.recordLogs();
        bytes memory a;
        bytes memory b;
        bool fine;
        (ok, a) = solidity.call{gas: 100000000}(call);
        (fine, b) = perch.call{gas: 100000000}(call);
        if (!ok) a = plain(a);
        if (!fine) b = plain(b);
        // Solidity has a panic for a length that no memory has, where it copies a list of the input.
        if (!ok && !fine && b.length == 0 && keccak256(a) == keccak256(abi.encodeWithSignature("Panic(uint256)", 0x41))) {
            a = "";
        }
        if (ok != fine || keccak256(a) != keccak256(b)) {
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
        // Foundry also has the logs of what was undone. Solidity reads the calls one by one, and may stop later.
        require(!ok || x == y, "different logs");
        (, bytes32[] memory p) = vm.accesses(solidity);
        (, bytes32[] memory q) = vm.accesses(perch);
        for (uint256 i; i < p.length; ++i) require(vm.load(solidity, p[i]) == vm.load(perch, p[i]), "different storage");
        for (uint256 i; i < q.length; ++i) require(vm.load(solidity, q[i]) == vm.load(perch, q[i]), "different storage");
    }

    function number() internal returns (uint256) {
        uint256 kind = next(5);
        if (kind == 0) return next(type(uint256).max) >> next(256);
        if (kind == 1) return uint256(-int256(next(300)));
        if (kind == 2) return uint256(1) << next(256);
        return next(12);
    }

    function text() internal returns (bytes memory out) {
        out = new bytes(next(3) == 0 ? next(100) : next(4) * 16);
        for (uint256 i; i < out.length; ++i) out[i] = bytes1(uint8(seed >> (i % 240)));
    }

    function texts() internal returns (bytes[] memory out) {
        out = new bytes[](next(5));
        for (uint256 i; i < out.length; ++i) out[i] = text();
    }

    /// Numbers of this many bits, but now and then a longer one.
    function list(uint256 bits) internal returns (uint256[] memory out) {
        out = new uint256[](next(5));
        for (uint256 i; i < out.length; ++i) out[i] = number() & (next(60) == 0 ? type(uint256).max : type(uint256).max >> (256 - bits));
    }

    function pair() internal returns (uint256[2] memory) {
        return [number(), number()];
    }

    function point() internal returns (ILists.Point memory) {
        return ILists.Point(int24(int256(number())), uint128(number()));
    }

    function somePoints() internal returns (ILists.Point[] memory out) {
        out = new ILists.Point[](next(5));
        for (uint256 i; i < out.length; ++i) out[i] = point();
    }

    function someOrders() internal returns (ILists.Order[] memory out) {
        out = new ILists.Order[](next(4));
        for (uint256 i; i < out.length; ++i) {
            uint16[] memory fees = new uint16[](next(4));
            for (uint256 j; j < fees.length; ++j) fees[j] = uint16(number());
            out[i] = ILists.Order(address(uint160(number())), uint96(number()), text(), fees);
        }
    }

    function someBatch() internal returns (ILists.Batch memory out) {
        out.id = number();
        out.orders = someOrders();
        out.corners = [point(), point()];
        out.names = [string(text()), string(text())];
        out.codes = new uint8[3][](next(4));
        for (uint256 i; i < out.codes.length; ++i) out.codes[i] = [uint8(number()), uint8(number()), 7];
    }

    function some(uint256 kind) internal returns (bytes memory) {
        if (kind == 0) return abi.encodeWithSelector(ILists.strings.selector, texts(), next(3));
        if (kind == 1) return abi.encodeWithSelector(ILists.points.selector, somePoints(), uint128(number()));
        if (kind == 2) return abi.encodeWithSelector(ILists.orders.selector, number(), someOrders());
        if (kind == 3) {
            uint256[3][2] memory b;
            for (uint256 i; i < 6; ++i) b[i / 3][i % 3] = next(30) == 0 ? number() : next(256);
            return abi.encodeWithSelector(ILists.fixedLists.selector, pair(), b, next(4));
        }
        if (kind == 4) {
            uint256[][] memory a = new uint256[][](next(4));
            for (uint256 i; i < a.length; ++i) a[i] = list(256);
            uint256[2][] memory b = new uint256[2][](next(4));
            for (uint256 i; i < b.length; ++i) b[i] = pair();
            uint256[][][] memory d = new uint256[][][](next(3));
            for (uint256 i; i < d.length; ++i) {
                d[i] = new uint256[][](next(3));
                for (uint256 j; j < d[i].length; ++j) d[i][j] = list(7);
            }
            return abi.encodeWithSelector(ILists.nested.selector, a, b, [list(256), list(256)], d);
        }
        if (kind == 5) {
            uint256[] memory b = list(32);
            for (uint256 i; i < b.length; ++i) b[i] = next(60) == 0 ? b[i] : b[i] << 224;
            return abi.encodeWithSelector(ILists.flags.selector, list(1), b, list(256));
        }
        if (kind == 6) return abi.encodeWithSelector(ILists.batch.selector, someBatch());
        if (kind == 7) {
            ILists.Batch[] memory a = new ILists.Batch[](next(3));
            for (uint256 i; i < a.length; ++i) a[i] = someBatch();
            return abi.encodeWithSelector(ILists.batches.selector, a);
        }
        if (kind == 8) return abi.encodeWithSelector(ILists.seen.selector, list(256), point(), pair(), list(1));
        if (kind == 9) return abi.encodeWithSelector(ILists.bad.selector, texts(), point(), point());
        address other = others[next(4) < 3 ? 0 : 1 + next(2)];
        if (kind == 10) return abi.encodeWithSelector(ILists.turns.selector, other, someOrders(), pair());
        if (kind == 11) return abi.encodeWithSelector(ILists.looks.selector, others[next(4) == 0 ? 2 : next(2)], texts());
        if (kind == 12) {
            uint256[20] memory a;
            for (uint256 i; i < 20; ++i) a[i] = number();
            return abi.encodeWithSelector(ILists.many.selector, a);
        }
        if (kind == 13) return abi.encodeWithSelector(ILists.fill.selector, next(6), next(6));
        if (kind == 14) {
            uint256 fee = next(5) == 0 ? number() : next(1 << 24);
            int256 delta = next(5) == 0 ? int256(number()) : int56(int256(number()));
            return abi.encodeWithSelector(ILists.keep.selector, address(uint160(number())), fee, next(2), delta);
        }
        if (kind == 15) return abi.encodeWithSelector(ILists.kept.selector);
        if (kind == 16) {
            (uint256 a, uint256 b) = (number() >> 192, number() >> 128);
            return abi.encodeWithSelector(ILists.keepFor.selector, next(3), next(9) == 0 ? number() : a, b, number());
        }
        if (kind == 17) return abi.encodeWithSelector(ILists.keptFor.selector, next(3));
        bytes[] memory calls = new bytes[](next(4));
        for (uint256 i; i < calls.length; ++i) calls[i] = some(next(18));
        return abi.encodeWithSelector(ILists.multicall.selector, calls);
    }

    function testFuzzCalls(uint256 s) public {
        seed = s;
        for (uint256 i; i < 20; ++i) {
            uint256 kind = next(20) < 18 ? next(18) : 18;
            bytes memory data = some(kind);
            uint256 damage = next(10);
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
            } else if (damage == 3 && data.length > 36) {
                // An offset or a length that points somewhere else.
                uint256 at = 4 + 32 * next((data.length - 4) / 32);
                uint256 word = next(4) == 0 ? number() : 32 * next(20);
                assembly {
                    mstore(add(add(data, 32), at), word)
                }
            }
            ++tried[kind];
            if (both(data)) (++works, ++worked[kind]);
        }
    }

    function testFuzzConstructor(uint256 s) public {
        seed = s;
        bytes memory arguments = abi.encode(somePoints(), pair(), texts());
        if (next(3) == 0) arguments[next(arguments.length)] = bytes1(uint8(next(256)));
        address a = create(type(Lists).creationCode, arguments);
        address b = create(linked(), arguments);
        require((a == address(0)) == (b == address(0)), "only one was created");
        if (a != address(0)) require(vm.load(a, 0) == vm.load(b, 0), "different storage");
    }

    /// Most random calls have to work, and some of each kind, or the test above tests little.
    function testRate() public {
        for (uint256 s = 1; s <= 100; ++s) testFuzzCalls(s);
        for (uint256 i; i < 19; ++i) {
            emit Rate(i, tried[i], worked[i]);
            // One function always fails.
            require(i == 9 || worked[i] * 4 > tried[i], "too few calls of a kind work");
        }
        require(works > 1000, "too few calls work");
    }

    function gas(address to, bytes memory call) internal returns (uint256) {
        (bool ok,) = to.call(call);
        uint256 before = gasleft();
        (ok,) = to.call(call);
        before -= gasleft();
        require(ok, "it fails");
        return before;
    }

    function measure(string memory name, bytes memory call) internal {
        emit Gas(name, gas(solidity, call), gas(perch, call));
    }

    function testGas() public {
        bytes[] memory calls = new bytes[](3);
        for (uint256 i; i < 3; ++i) calls[i] = abi.encodeCall(ILists.kept, ());
        measure("multicall", abi.encodeCall(ILists.multicall, (calls)));
        measure("strings", abi.encodeCall(ILists.strings, (new string[](5), 1)));
        measure("points", abi.encodeCall(ILists.points, (new ILists.Point[](5), 1)));
        measure("orders", abi.encodeCall(ILists.orders, (1, new ILists.Order[](5))));
        measure("keep", abi.encodeCall(ILists.keep, (address(1), 2, true, 3)));
        measure("keepFor", abi.encodeCall(ILists.keepFor, (1, 2, 3, 4)));
    }
}
