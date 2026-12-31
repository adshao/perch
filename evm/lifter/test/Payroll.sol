// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

// Loops whose length nobody knows, calls of others in one of them, and data of any length: what `writers.py` is tried on.
contract Payroll {
    address public owner;
    uint256 public paid;
    mapping(address => uint256) public wages;
    address[] public staff;
    string public motto;

    event Paid(address indexed who, uint256 amount);

    constructor() {
        owner = msg.sender;
    }

    receive() external payable {}

    function hand_over(address to) external {
        require(msg.sender == owner, "owner");
        owner = to;
    }

    function hire(address[] calldata who, uint256[] calldata wage) external {
        require(msg.sender == owner, "owner");
        require(who.length == wage.length, "length");
        for (uint256 i; i < who.length; i++) {
            if (wages[who[i]] == 0) staff.push(who[i]);
            wages[who[i]] = wage[i];
        }
    }

    function pay() external {
        uint256 sum;
        for (uint256 i; i < staff.length; i++) {
            uint256 wage = wages[staff[i]];
            (bool done, ) = staff[i].call{value: wage}("");
            if (!done) continue;
            sum += wage;
            emit Paid(staff[i], wage);
        }
        paid += sum;
    }

    function rename(string calldata to) external {
        require(msg.sender == owner, "owner");
        motto = to;
    }

    function total() external view returns (uint256 sum) {
        for (uint256 i; i < staff.length; i++) sum += wages[staff[i]];
    }
}
