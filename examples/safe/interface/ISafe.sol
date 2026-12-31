// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.20;

interface ISafe {
    event Deposited(address indexed who, uint256 amount);
    event Withdrawn(address indexed who, uint256 amount);
    error TooMuch(uint256 has, uint256 wants);

    function balanceOf(address who) external view returns (uint256);
    function deposit() external payable;
    function withdraw(uint256 amount) external;
}
