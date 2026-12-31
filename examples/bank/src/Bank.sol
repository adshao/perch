// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.20;

contract Bank {
    mapping(address => uint256) public balanceOf;

    function deposit() external payable {
        balanceOf[msg.sender] += msg.value;
    }

    function withdrawAll() external {
        uint256 amount = balanceOf[msg.sender];
        (bool paid,) = msg.sender.call{value: amount}("");
        require(paid);
        balanceOf[msg.sender] = 0;
    }
}
