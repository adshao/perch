// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

import {IToken} from "../interface/IToken.sol";

interface Vm {
    function getCode(string calldata) external view returns (bytes memory);
    function addr(uint256) external pure returns (address);
    function sign(uint256, bytes32) external pure returns (uint8, bytes32, bytes32);
    function prank(address) external;
    function warp(uint256) external;
    function assume(bool) external pure;
    function expectRevert(bytes calldata) external;
}

/// Ordinary Foundry tests: nothing here knows that the token isn't from Solidity.
contract TokenTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    IToken token;

    function setUp() public {
        bytes memory code = abi.encodePacked(vm.getCode("out/IToken.json"), abi.encode(address(this), 1e24));
        address made;
        assembly {
            made := create(0, add(code, 32), mload(code))
        }
        token = IToken(made);
    }

    function testStart() public view {
        require(keccak256(bytes(token.name())) == keccak256("Perch Token"));
        require(keccak256(bytes(token.symbol())) == keccak256("PRCH"));
        require(token.decimals() == 18 && token.totalSupply() == 1e24 && token.balanceOf(address(this)) == 1e24);
        require(
            token.DOMAIN_SEPARATOR()
                == keccak256(
                    abi.encode(
                        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
                        keccak256("Perch Token"),
                        keccak256("1"),
                        block.chainid,
                        address(token)
                    )
                )
        );
    }

    function testFuzzTransfer(address to, uint256 value) public {
        vm.assume(to != address(0) && to != address(this));
        if (value > 1e24) {
            vm.expectRevert(abi.encodeWithSelector(IToken.InsufficientBalance.selector, address(this), 1e24, value));
            token.transfer(to, value);
            return;
        }
        require(token.transfer(to, value));
        require(token.balanceOf(to) == value && token.balanceOf(address(this)) == 1e24 - value);
    }

    function testToSelf() public {
        token.transfer(address(this), 5);
        require(token.balanceOf(address(this)) == 1e24);
    }

    function testFuzzAllowance(address spender, uint256 allowed, uint256 value) public {
        value %= 1e24 + 1;
        token.approve(spender, allowed);
        if (allowed < value) {
            vm.expectRevert(abi.encodeWithSelector(IToken.InsufficientAllowance.selector, spender, allowed, value));
        }
        vm.prank(spender);
        token.transferFrom(address(this), address(9), value);
        if (allowed < value) return;
        uint256 left = allowed == type(uint256).max ? allowed : allowed - value;
        require(token.allowance(address(this), spender) == left && token.balanceOf(address(9)) == value);
    }

    function testFuzzPermit(uint256 key, address spender, uint256 value, bool wrong, uint32 late) public {
        key = key % 1e60 + 1;
        address holder = vm.addr(key);
        vm.warp(1000);
        uint256 deadline = 2000 - late % 2000;
        bytes32 inner = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                holder, spender, value, 0, deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked(hex"1901", token.DOMAIN_SEPARATOR(), inner));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, digest);
        if (deadline < 1000) vm.expectRevert(abi.encodeWithSelector(IToken.Expired.selector, deadline));
        else if (wrong) vm.expectRevert(abi.encodeWithSelector(IToken.WrongSigner.selector));
        token.permit(holder, spender, wrong ? value ^ 1 : value, deadline, v, r, s);
        if (deadline < 1000 || wrong) return;
        require(token.allowance(holder, spender) == value && token.nonces(holder) == 1);
        // No signature is good twice.
        vm.expectRevert(abi.encodeWithSelector(IToken.WrongSigner.selector));
        token.permit(holder, spender, value, deadline, v, r, s);
    }
}
