// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.20;

import {ISafe} from "../interface/ISafe.sol";

interface Vm {
    function getCode(string calldata) external view returns (bytes memory);
    function deal(address who, uint256 amount) external;
    function expectRevert(bytes calldata) external;
}

contract SafeTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    ISafe safe;

    receive() external payable {}

    function setUp() public {
        bytes memory code = vm.getCode("out/ISafe.json");
        address made;
        assembly {
            made := create(0, add(code, 32), mload(code))
        }
        safe = ISafe(made);
        vm.deal(address(this), 10 ether);
    }

    function testInAndOut() public {
        safe.deposit{value: 3 ether}();
        safe.withdraw(1 ether);
        require(safe.balanceOf(address(this)) == 2 ether && address(this).balance == 8 ether);
    }

    function testTooMuch() public {
        vm.expectRevert(abi.encodeWithSelector(ISafe.TooMuch.selector, 0, 1));
        safe.withdraw(1);
    }
}
