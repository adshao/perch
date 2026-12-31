// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.20;

import {ICounter} from "../interface/ICounter.sol";

interface Vm {
    function getCode(string calldata) external view returns (bytes memory);
    function expectRevert(bytes calldata) external;
}

contract CounterTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    ICounter counter;

    function setUp() public {
        bytes memory code = vm.getCode("out/ICounter.json");
        address made;
        assembly {
            made := create(0, add(code, 32), mload(code))
        }
        counter = ICounter(made);
    }

    function testAdd() public {
        counter.add(3);
        counter.add(4);
        require(counter.count() == 7);
    }

    function testTooFar() public {
        vm.expectRevert(abi.encodeWithSelector(ICounter.TooFar.selector, 1001));
        counter.add(1001);
    }
}
