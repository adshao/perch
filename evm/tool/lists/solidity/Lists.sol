// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

import {ILists, IMirror} from "../interface/ILists.sol";

/// The same contract as src/contract.rt.
contract Lists {
    struct Kept {
        uint64 a;
        uint128 b;
        uint256 c;
        uint64 d;
    }

    event Seen(uint256[] indexed list, ILists.Point indexed point, uint256[2] indexed pair, bool[] flags);
    event Filled(uint256 indexed id, ILists.Order[] orders, uint8[3][2] grid);

    error Bad(string[] why, ILists.Point[2] corners);

    uint256 made;
    address owner;
    uint24 fee;
    bool paused;
    int56 delta;
    mapping(uint256 => Kept) entries;
    uint256 last;

    constructor(ILists.Point[] memory p, uint256[2] memory pair, string[] memory names) {
        unchecked {
            uint256 sum = pair[0] + pair[1];
            for (uint256 i; i < p.length; ++i) sum = sum * 31 + p[i].y;
            for (uint256 i; i < names.length; ++i) sum ^= uint256(keccak256(bytes(names[i])));
            made = sum;
        }
    }

    function multicall(bytes[] memory calls) external returns (bytes[] memory out) {
        out = new bytes[](calls.length);
        for (uint256 i; i < calls.length; ++i) {
            (bool ok, bytes memory data) = address(this).delegatecall(calls[i]);
            if (!ok) {
                assembly {
                    revert(add(data, 32), mload(data))
                }
            }
            out[i] = data;
        }
    }

    function strings(string[] memory a, uint256 i)
        external
        pure
        returns (string[] memory, string memory, uint256 total)
    {
        for (uint256 j; j < a.length; ++j) total += bytes(a[j]).length;
        return (a, a[i], total);
    }

    function points(ILists.Point[] memory a, uint128 by) external pure returns (ILists.Point[] memory) {
        for (uint256 i; i < a.length; ++i) a[i].y += by;
        return a;
    }

    function orders(uint256 id, ILists.Order[] memory a) external returns (ILists.Order[] memory, uint256 total) {
        for (uint256 i; i < a.length; ++i) {
            total += a[i].amount;
            for (uint256 j; j < a[i].fees.length; ++j) total += a[i].fees[j];
        }
        last = total;
        emit Filled(id, a, [[1, 2, 3], [4, 5, uint8(a.length)]]);
        return (a, total);
    }

    function fixedLists(uint256[2] memory a, uint8[3][2] memory b, uint256 i)
        external
        pure
        returns (uint256[2] memory, uint8[3][2] memory, uint256)
    {
        return ([a[1], a[0]], [b[1], b[0]], uint256(b[1][i]) + b[0][i]);
    }

    function nested(uint256[][] memory a, uint256[2][] memory b, uint256[][2] memory c, int8[][][] memory d)
        external
        pure
        returns (uint256[][] memory, uint256[2][] memory, uint256[][2] memory, int8[][][] memory)
    {
        return (a, b, c, d);
    }

    function flags(bool[] memory a, bytes4[] memory b, bytes32[] memory c)
        external
        pure
        returns (bool[] memory, bytes4[] memory, bytes32[] memory, uint256 count)
    {
        for (uint256 i; i < a.length; ++i) if (a[i]) ++count;
        return (a, b, c, count);
    }

    function batch(ILists.Batch memory a) external pure returns (ILists.Batch memory) {
        return a;
    }

    function batches(ILists.Batch[] memory a) external pure returns (ILists.Batch[] memory, uint256 sum) {
        unchecked {
            for (uint256 i; i < a.length; ++i) {
                sum = sum + a[i].id + a[i].corners[1].y;
                sum ^= uint256(keccak256(bytes(a[i].names[1])));
            }
        }
        return (a, sum);
    }

    function seen(uint256[] memory a, ILists.Point memory b, uint256[2] memory c, bool[] memory d) external {
        emit Seen(a, b, c, d);
    }

    function bad(string[] memory why, ILists.Point[2] memory corners) external pure {
        revert Bad(why, corners);
    }

    function turns(address other, ILists.Order[] memory a, uint256[2] memory b)
        external
        returns (ILists.Order[] memory, uint256[2] memory)
    {
        return IMirror(other).turn(a, b);
    }

    function looks(address other, bytes[] memory a) external view returns (string[] memory, ILists.Point[] memory) {
        return IMirror(other).look(a);
    }

    function many(uint256[20] memory a) external pure returns (uint256[20] memory b) {
        for (uint256 i; i < 20; ++i) b[i] = a[19 - i];
    }

    function fill(uint32 room, uint32 count) external pure returns (uint256[2][] memory out) {
        out = new uint256[2][](room);
        for (uint256 i; i < count; ++i) {
            out[i] = [i, 1];
            out[i / 2][1] = count;
        }
        // Rattle's list has as many as were put there.
        if (count < room) {
            assembly {
                mstore(out, count)
            }
        }
    }

    function keep(address o, uint256 f, bool p, int256 d) external {
        owner = o;
        paused = p;
        if (f >> 24 != 0) over();
        fee = uint24(f);
        if (d != int56(d)) over();
        delta = int56(d);
    }

    function kept() external view returns (address, uint24, bool, int56) {
        return (owner, fee, paused, delta);
    }

    function keepFor(uint256 id, uint256 a, uint256 b, uint256 c) external {
        if (a >> 64 != 0 || b >> 128 != 0) over();
        entries[id] = Kept(uint64(a), uint128(b), c, uint64(a));
    }

    function keptFor(uint256 id) external view returns (uint64, uint128, uint256, uint64, uint256) {
        Kept memory k = entries[id];
        return (k.a, k.b, k.c, k.d, last);
    }

    /// The panic of an overflow.
    function over() internal pure {
        uint256 most = type(uint256).max;
        most + 1;
        assembly {
            mstore(0, shl(224, 0x4e487b71))
            mstore(4, 0x11)
            revert(0, 36)
        }
    }
}
