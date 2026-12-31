// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

/// A bank that anyone can put ether in, for `try_rules.py`: its books add up, and only the owner has power.
contract Bank {
    address public owner = msg.sender;
    uint256 public total;
    bool public closed;
    mapping(address => uint256) public balance;
    mapping(address => mapping(address => uint256)) public allowance;

    modifier only_owner() {
        require(msg.sender == owner, "not the owner");
        _;
    }

    function put() public payable {
        require(!closed, "closed");
        balance[msg.sender] += msg.value;
        total += msg.value;
    }

    function take(uint256 value) external {
        balance[msg.sender] -= value;
        total -= value;
        (bool done, ) = msg.sender.call{value: value}("");
        require(done, "not taken");
    }

    function give(address to, uint256 value) external {
        balance[msg.sender] -= value;
        balance[to] += value;
    }

    function allow(address who, uint256 value) external {
        allowance[msg.sender][who] = value;
    }

    function give_for(address from, address to, uint256 value) external {
        allowance[from][msg.sender] -= value;
        balance[from] -= value;
        balance[to] += value;
    }

    function close(bool so) external only_owner {
        closed = so;
    }

    function hand_over(address to) external only_owner {
        owner = to;
    }

    receive() external payable {
        put();
    }
}
