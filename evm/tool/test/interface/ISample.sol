// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

interface IOther {
    function twice(uint256 x) external pure returns (uint256);
    function join(string calldata a, bytes calldata b) external view returns (string memory, uint8);
    function poke(int24 x) external;
    function pay(address[] calldata to) external payable returns (bool);
    function relabel(uint256 x, ISample.Label calldata label) external view returns (ISample.Label memory, uint256);
}

/// One function for each thing that the tool has to get right.
interface ISample {
    struct Point {
        int24 x;
        uint128 y;
        bool on;
    }

    /// Structs with parts of any length, also inside each other.
    struct Label {
        uint16 a;
        string text;
        address b;
    }

    struct Deep {
        uint256 x;
        Label label;
        Point point;
        uint256[] list;
    }

    enum Mode {
        None,
        First,
        Second
    }

    event Labelled(uint8 indexed id, Label label);
    event Numbers(uint8 indexed a, int64 indexed b, bytes4 indexed c, uint256 d);
    event Texts(string indexed a, string b, uint256[] c, bytes d);
    event Nothing();
    event Hidden(uint256 a) anonymous;
    error Wrong(string why, uint256 code);
    error Empty();

    receive() external payable;

    function name() external view returns (bytes32, uint256);
    function numbers(uint8 a, int64 b, bytes4 c, uint256 d) external returns (uint8, int64, bytes4, uint256);
    function wide(int256 a, int128 b, uint128 c, uint24 d) external pure returns (int256, int128, uint128, uint24);
    function point(Point calldata p, uint256 by) external pure returns (Point memory);
    function echo(string calldata a, uint256[] calldata b, bytes calldata c)
        external
        returns (string memory, uint256[] memory, bytes memory);
    function people(address[] calldata who) external pure returns (address, uint256);
    function fail(string calldata why, uint256 code) external pure;
    function failEmpty() external pure;
    function order(uint256 a, uint256 b, int128 c, int128 d) external pure returns (uint256);
    function arithmetic(uint256 kind, uint32 a, uint32 b, int64 c, int64 d) external pure returns (uint256, int256);
    function push(uint256 x) external;
    function pop() external returns (uint256);
    function item(uint256 i) external view returns (uint256);
    function note(uint256 i, uint256 a, uint256 b) external;
    function noted(uint256 i) external view returns (uint256, uint256);
    function block_() external view returns (uint256, uint256, uint256, uint256);
    function greeting() external pure returns (string memory);
    function calls(address other, uint256 x, string calldata a, bytes calldata b)
        external
        returns (uint256, string memory, uint8);
    function pokes(address other, int24 x) external;
    function pays(address other, address[] calldata to) external payable returns (bool);
    function make(bytes calldata code, bytes32 salt) external returns (address, address);
    function lend(address code, bytes calldata data) external returns (bytes memory);
    function signs(int24[] calldata a, uint32[] calldata b) external pure returns (int56[] memory, uint32[] memory);
    function place(uint256 i, uint256 a, uint256 b) external;
    function placed(uint256 i) external view returns (uint256, uint256);
    function pack(uint24 a, int56 b, bool c) external returns (uint24, int56, bool, uint256);
    function setLabel(uint8 id, Label calldata label) external;
    function labelOf(uint8 id) external view returns (Label memory);
    function deep(uint256 x, Deep calldata d) external view returns (uint256, Deep memory, bytes32);
    function relabels(address other, uint256 x, Label calldata label) external view returns (Label memory, uint256);
    function mode(uint256 kind) external payable returns (uint256, address, uint256);
    function echoed(string calldata a, uint256[] calldata b) external returns (string memory, uint256[] memory);
    function limits() external view returns (uint256, address);
    function limitsHere() external view returns (uint256, address);
    function spread(uint256 a, uint256 b) external pure returns (uint256);
    function pointed(uint256 a, uint256 b) external pure returns (uint256, uint256);
    function chain(uint256 number, address who) external view returns (uint256[] memory);
    function codeOf(address who) external view returns (bytes memory);
    function power(uint256 a, uint256 b) external pure returns (uint256);
    function bits(uint256 a, uint256 b) external pure returns (uint256, uint256, uint256);
    function limited(uint256 kind, uint256 gas_, address other, bytes calldata data) external payable returns (bool, bytes memory);
    function finish(address to) external payable;
    function same(uint256 a) external pure returns (uint256);
    function same(address a) external pure returns (address);
}
