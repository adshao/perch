// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

import {IOther, ISample} from "../interface/ISample.sol";

/// The same contract as src/contract.rt.
contract Sample {
    struct Point {
        int24 x;
        uint128 y;
        bool on;
    }

    struct Note {
        uint256 first;
        uint256 second;
    }

    struct Packed {
        uint24 a;
        int56 b;
        bool c;
    }

    struct Kept {
        uint256 a;
        string text;
        address b;
    }

    event Labelled(uint8 indexed id, ISample.Label label);
    event Numbers(uint8 indexed a, int64 indexed b, bytes4 indexed c, uint256 d);
    event Texts(string indexed a, string b, uint256[] c, bytes d);
    event Nothing();
    event Hidden(uint256 a) anonymous;

    error Wrong(string why, uint256 code);
    error Empty();

    bytes32 named;
    uint256 start;
    uint256[] items;
    Note[] notes;
    Note[5] row;
    Packed packed;
    uint256 last;
    mapping(uint8 => Kept) labels;
    uint256 immutable began;
    address immutable maker;

    constructor(string memory n, uint64 s, address[] memory friends) payable {
        (began, maker) = (s, msg.sender);
        named = keccak256(bytes(n));
        start = uint256(s) + friends.length;
    }

    function setLabel(uint8 id, ISample.Label calldata label) external {
        labels[id] = Kept(label.a, label.text, label.b);
        emit Labelled(id, label);
    }

    function labelOf(uint8 id) external view returns (ISample.Label memory) {
        return ISample.Label(uint16(labels[id].a), labels[id].text, labels[id].b);
    }

    function deep(uint256 x, ISample.Deep calldata d) external pure returns (uint256, ISample.Deep memory, bytes32) {
        ISample.Deep memory out = d;
        out.point.on = !out.point.on;
        return (x, out, keccak256(bytes(d.label.text)));
    }

    function relabels(address other, uint256 x, ISample.Label calldata label)
        external
        view
        returns (ISample.Label memory, uint256)
    {
        return IOther(other).relabel(x, label);
    }

    function mode(uint256 kind) external payable returns (uint256, address, uint256) {
        last = uint256(ISample.Mode(kind));
        return (last, msg.sender, msg.value);
    }

    function echoed(string calldata a, uint256[] calldata b) external returns (string memory, uint256[] memory) {
        last = b[1];
        return (a, b);
    }

    function limits() public view returns (uint256, address) {
        return (began, maker);
    }

    function limitsHere() external view returns (uint256, address) {
        return limits();
    }

    /// What needs more room than the stack's instructions reach, and a constant.
    function spread(uint256 a, uint256 b) external pure returns (uint256 sum) {
        unchecked {
            uint256[12] memory x;
            for (uint256 i; i < 12; ++i) x[i] = b * (i + 1);
            x = mixed(a, x);
            x = mixed(b, x);
            for (uint256 i; i < 12; ++i) sum = sum * ((1 << 200) + 3) + x[i];
        }
    }

    function pointed(uint256 a, uint256 b) external pure returns (uint256, uint256) {
        unchecked {
            uint256 x = a % 2 == 0 ? (1 << 200) + 3 : 5;
            uint256 y = b % 2 == 0 ? (1 << 200) + 3 : 5;
            return ((x > a ? x : a) + y, (7 > y ? 7 : y) * x);
        }
    }

    function mixed(uint256 a, uint256[12] memory x) internal pure returns (uint256[12] memory y) {
        unchecked {
            for (uint256 i; i < 12; ++i) y[i] = x[11 - i] * a + x[(i + 5) % 12];
        }
    }

    receive() external payable {
        start = msg.value;
    }

    function name() external view returns (bytes32, uint256) {
        return (named, start);
    }

    function numbers(uint8 a, int64 b, bytes4 c, uint256 d) external returns (uint8, int64, bytes4, uint256) {
        emit Numbers(a, b, c, d);
        return (a, b, c, d);
    }

    function wide(int256 a, int128 b, uint128 c, uint24 d) external pure returns (int256, int128, uint128, uint24) {
        return (a, b, c, d);
    }

    function point(Point memory p, uint256 by) external pure returns (Point memory) {
        return Point(p.x, uint128(uint256(p.y) + by), !p.on);
    }

    function echo(string calldata a, uint256[] calldata b, bytes calldata c)
        external
        returns (string memory, uint256[] memory, bytes memory)
    {
        emit Texts(a, a, b, c);
        emit Nothing();
        emit Hidden(b.length);
        return (a, b, c);
    }

    function people(address[] calldata who) external pure returns (address last, uint256) {
        for (uint256 i; i < who.length; ++i) last = who[i];
        return (last, who.length);
    }

    function fail(string calldata why, uint256 code) external pure {
        revert Wrong(why, code);
    }

    function failEmpty() external pure {
        revert Empty();
    }

    function digit(bool less, bool same_) internal pure returns (uint256) {
        return less ? 1 : same_ ? 2 : 3;
    }

    function order(uint256 a, uint256 b, int128 c, int128 d) external pure returns (uint256) {
        uint256 pair = uint8(a) == uint8(b) ? digit(c < d, c == d) : digit(uint8(a) < uint8(b), false);
        return digit(a < b, a == b) + 10 * digit(int256(a) < int256(b), a == b) + 100 * digit(c < d, c == d)
            + 1000 * digit(uint32(a) < uint32(b), uint32(a) == uint32(b)) + 10000 * pair;
    }

    function arithmetic(uint256 kind, uint32 a, uint32 b, int64 c, int64 d)
        external
        pure
        returns (uint256 x, int256 y)
    {
        kind = kind & 15;
        if (kind == 0) x = a + b;
        if (kind == 1) x = a - b;
        if (kind == 2) x = a * b;
        if (kind == 3) x = a / b;
        if (kind == 4) x = a % b;
        if (kind == 5) (x, y) = (b < 32 ? a << b : over(), 0);
        if (kind == 6) (x, y) = (b < 32 ? a >> b : over(), 0);
        if (kind == 7) x = a < 256 ? a : over();
        if (kind == 8) x = [uint32(5), 6, 7][a];
        if (kind == 9) y = c + d;
        if (kind == 10) y = c - d;
        if (kind == 11) y = c * d;
        if (kind == 12) y = c / d;
        if (kind == 13) y = c % d;
        if (kind == 14) y = -c;
        if (kind == 15) x = c >= 0 && c < 1 << 32 ? uint32(uint64(c)) : over();
    }

    /// The panic of an overflow.
    function over() internal pure returns (uint32) {
        uint32 most = type(uint32).max;
        return most + 1;
    }

    function push(uint256 x) external {
        items.push(x);
    }

    function pop() external returns (uint256 x) {
        if (items.length > 0) x = items[items.length - 1];
        items.pop();
    }

    function item(uint256 i) external view returns (uint256) {
        return items[i];
    }

    function note(uint256 i, uint256 a, uint256 b) external {
        if (i == notes.length) notes.push();
        notes[i] = Note(a, b);
    }

    function noted(uint256 i) external view returns (uint256, uint256) {
        return (notes[i].first, notes[i].second);
    }

    function block_() external view returns (uint256, uint256, uint256, uint256) {
        return (block.timestamp, block.number, block.chainid, block.basefee);
    }

    function greeting() external pure returns (string memory) {
        return unicode"This text is longer than the 32 bytes of a word: ä";
    }

    function calls(address other, uint256 x, string calldata a, bytes calldata b)
        external
        returns (uint256 twice, string memory joined, uint8 count)
    {
        twice = IOther(other).twice(x);
        (joined, count) = IOther(other).join(a, b);
    }

    function pokes(address other, int24 x) external {
        IOther(other).poke(x);
    }

    function pays(address other, address[] calldata to) external payable returns (bool) {
        return IOther(other).pay{value: msg.value}(to);
    }

    function make(bytes calldata code, bytes32 salt) external returns (address first, address second) {
        bytes memory c = code;
        assembly {
            first := create(0, add(c, 32), mload(c))
            second := create2(0, add(c, 32), mload(c), salt)
        }
    }

    function lend(address code, bytes calldata data) external returns (bytes memory) {
        (bool ok, bytes memory out) = code.delegatecall(data);
        if (!ok) {
            assembly {
                revert(add(out, 32), mload(out))
            }
        }
        return out;
    }

    function signs(int24[] calldata a, uint32[] calldata b) external pure returns (int56[] memory c, uint32[] memory) {
        c = new int56[](a.length);
        for (uint256 i; i < a.length; ++i) c[i] = int56(a[i]) * 5;
        return (c, b);
    }

    function place(uint256 i, uint256 a, uint256 b) external {
        row[i] = Note(a, b);
        last = i;
    }

    function placed(uint256 i) external view returns (uint256, uint256) {
        return (row[i].first, row[i].second);
    }

    function pack(uint24 a, int56 b, bool c) external returns (uint24, int56, bool, uint256) {
        Packed memory old = packed;
        packed = Packed(a, b, c);
        if (b == 7) packed.b = -8;
        return (old.a, old.b, old.c, last);
    }

    function chain(uint256 number, address who) external view returns (uint256[] memory out) {
        out = new uint256[](9);
        out[0] = uint160(tx.origin);
        out[1] = tx.gasprice;
        out[2] = uint160(address(block.coinbase));
        out[3] = block.prevrandao;
        out[4] = block.gaslimit;
        out[5] = block.blobbasefee;
        out[6] = uint256(blockhash(number));
        out[7] = uint256(blobhash(number));
        out[8] = uint256(who.codehash);
    }

    function codeOf(address who) external view returns (bytes memory) {
        return who.code;
    }

    function power(uint256 a, uint256 b) external pure returns (uint256) {
        return a ** b;
    }

    function bits(uint256 a, uint256 b) external pure returns (uint256 p, uint256 zeros, uint256 folded) {
        unchecked {
            p = a ** b;
        }
        // This compiler doesn't know CLZ.
        zeros = 256;
        for (uint256 x = a; x != 0; x >>= 1) --zeros;
        folded = 10 ** 18 + 255;
    }

    function limited(uint256 kind, uint256 gas_, address other, bytes calldata data)
        external
        payable
        returns (bool ok, bytes memory out)
    {
        if (kind == 0) return other.call{gas: gas_, value: msg.value}(data);
        if (kind == 1) return other.staticcall{gas: gas_}(data);
        return other.delegatecall{gas: gas_}(data);
    }

    function finish(address to) external payable {
        last = 77;
        selfdestruct(payable(to));
    }

    function same(uint256 a) external pure returns (uint256) {
        return a;
    }

    function same(address a) external pure returns (address) {
        return a;
    }
}
