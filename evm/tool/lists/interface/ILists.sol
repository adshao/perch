// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

interface IMirror {
    function turn(ILists.Order[] calldata orders, uint256[2] calldata pair)
        external
        returns (ILists.Order[] memory, uint256[2] memory);
    function look(bytes[] calldata data) external view returns (string[] memory, ILists.Point[] memory);
}

/// Lists of everything, lists of fixed length, and small numbers that share a slot.
interface ILists {
    struct Point {
        int24 x;
        uint128 y;
    }

    struct Order {
        address maker;
        uint96 amount;
        bytes data;
        uint16[] fees;
    }

    struct Batch {
        uint256 id;
        Order[] orders;
        Point[2] corners;
        string[2] names;
        uint8[3][] codes;
    }

    event Seen(uint256[] indexed list, Point indexed point, uint256[2] indexed pair, bool[] flags);
    event Filled(uint256 indexed id, Order[] orders, uint8[3][2] grid);
    error Bad(string[] why, Point[2] corners);

    function multicall(bytes[] calldata calls) external returns (bytes[] memory);
    function strings(string[] calldata a, uint256 i) external pure returns (string[] memory, string memory, uint256);
    function points(Point[] calldata a, uint128 by) external pure returns (Point[] memory);
    function orders(uint256 id, Order[] calldata a) external returns (Order[] memory, uint256);
    function fixedLists(uint256[2] calldata a, uint8[3][2] calldata b, uint256 i)
        external
        pure
        returns (uint256[2] memory, uint8[3][2] memory, uint256);
    function nested(uint256[][] calldata a, uint256[2][] calldata b, uint256[][2] calldata c, int8[][][] calldata d)
        external
        pure
        returns (uint256[][] memory, uint256[2][] memory, uint256[][2] memory, int8[][][] memory);
    function flags(bool[] calldata a, bytes4[] calldata b, bytes32[] calldata c)
        external
        pure
        returns (bool[] memory, bytes4[] memory, bytes32[] memory, uint256);
    function batch(Batch calldata a) external pure returns (Batch memory);
    function batches(Batch[] calldata a) external pure returns (Batch[] memory, uint256);
    function seen(uint256[] calldata a, Point calldata b, uint256[2] calldata c, bool[] calldata d) external;
    function bad(string[] calldata why, Point[2] calldata corners) external pure;
    function turns(address other, Order[] calldata a, uint256[2] calldata b)
        external
        returns (Order[] memory, uint256[2] memory);
    function looks(address other, bytes[] calldata a) external view returns (string[] memory, Point[] memory);
    function many(uint256[20] calldata a) external pure returns (uint256[20] memory);
    function fill(uint32 room, uint32 count) external pure returns (uint256[2][] memory);
    function keep(address owner, uint256 fee, bool paused, int256 delta) external;
    function kept() external view returns (address, uint24, bool, int56);
    function keepFor(uint256 id, uint256 a, uint256 b, uint256 c) external;
    function keptFor(uint256 id) external view returns (uint64, uint128, uint256, uint64, uint256);
}
