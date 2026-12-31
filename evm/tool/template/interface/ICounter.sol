// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.20;

interface ICounter {
    event Counted(address indexed who, uint256 count);
    error TooFar(uint256 count);

    function count() external view returns (uint256);
    function add(uint256 by) external;
}
