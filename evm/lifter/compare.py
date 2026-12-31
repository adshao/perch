# SPDX-License-Identifier: Apache-2.0
"""Run random bytecode on Foundry's EVM, and have AnTT prove that the model gives the same.

python3 evm/lifter/compare.py [COUNT] [SEED]
"""

import json
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "prover"), str(HERE.parent / "compiler")]
sys.set_int_max_str_digits(0)

from core import ROOT, TOOLS  # noqa: E402
from emit import CODES, push  # noqa: E402
from lift import VALUED  # noqa: E402

W = 1 << 256
PURE = [n for n in VALUED if n in CODES and (CODES[n] <= 0x1E)]
# A program ends by leaving so many words of the stack in memory, and giving back this much of it.
KEPT, SEEN = 6, 0x140
# The address and the code of a contract that programs look at.
OTHER, LOOKED = 0xBEEF, bytes(range(1, 90))

TEST = """// SPDX-License-Identifier: Apache-2.0
pragma solidity ^0.8.20;

interface Vm {
    struct Log { bytes32[] topics; bytes data; address emitter; }
    function readFile(string calldata) external view returns (string memory);
    function writeLine(string calldata, string calldata) external;
    function parseJsonBytesArray(string calldata, string calldata) external pure returns (bytes[] memory);
    function toString(bytes calldata) external pure returns (string memory);
    function etch(address, bytes calldata) external;
    function load(address, bytes32) external view returns (bytes32);
    function store(address, bytes32, bytes32) external;
    function recordLogs() external;
    function getRecordedLogs() external returns (Log[] memory);
    function deal(address, uint256) external;
}

contract RunTest {
    Vm constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    function testRun() public {
        string memory all = vm.readFile("programs.json");
        bytes[] memory codes = vm.parseJsonBytesArray(all, ".codes");
        bytes[] memory inputs = vm.parseJsonBytesArray(all, ".inputs");
        vm.deal(address(this), 1000000);
        vm.etch(address(OTHER), hex"BYTES");
        for (uint256 i; i < codes.length; ++i) {
            address to = address(uint160(0xc0de0000 + i));
            vm.etch(to, codes[i]);
            vm.store(to, 0, bytes32(uint256(77)));
            vm.recordLogs();
            (bool ok, bytes memory data) = to.call{value: i % 3, gas: 3000000}(inputs[i]);
            Vm.Log[] memory logs = vm.getRecordedLogs();
            bytes memory seen = abi.encodePacked(ok, uint256(data.length), data);
            if (ok) {
                for (uint256 k; k < 4; ++k) seen = abi.encodePacked(seen, vm.load(to, bytes32(k)));
                for (uint256 k = logs.length; k > 0; --k) {
                    seen = abi.encodePacked(seen, uint256(logs[k - 1].topics.length), logs[k - 1].topics, uint256(logs[k - 1].data.length), logs[k - 1].data);
                }
            }
            vm.writeLine("results.txt", vm.toString(seen));
        }
    }
}
"""

HEAD = """from Prim.Native.Nat use ℕ, zero, suc, ◌*◌, ◌+◌, ◌-◌, ◌/◌, ◌%◌, ◌^◌
from lifter.Machine use Code, State, at, ended, failed, run
from lifter.World use
    Answer, Bytes, Call, Chain, Ending, Log, Outside, Request, W, World, begun, binary, copy, evm, fetch, gives_back, power, reverts, store, unary, write
from native.Bool use eqb, ltb
from std.Bool use Bool, cond, false, true
from std.List use List, [], ◌++◌, ◌∷◌
from std.Path use refl, ◌≡◌

bytes_of : ℕ → ℕ → Bytes
bytes_of n x i = cond (ltb i n) (x / 256 ^ (n - suc i) % 256) 0

-- The only other contracts are the one at address 4, which gives back what it gets, and one that is only there to be
-- looked at. A new contract gets no code.
calls : Request → Chain ℕ → Answer ℕ
calls r c = record { result = 1; size = r.size; bytes = bytes_of r.size r.input; chain = c }

outside : Outside ℕ
outside = record { hash = λ n x. 0; calls = calls; asks = λ o a k c.
    cond (eqb o 60) (cond (eqb (a % 2 ^ 160) OTHER) (bytes_of SIZE BYTES (a / W)) 0) (cond (eqb o 59) (cond (eqb (a % 2 ^ 160) OTHER) SIZE 0) 0) }

seen_logs : List Log → List ℕ
seen_logs [] = []
seen_logs (l ∷ ls) = count l.topics ∷ (l.topics ++ (l.size ∷ l.bytes ∷ seen_logs ls))
  where
    count : List ℕ → ℕ
    count [] = 0
    count (x ∷ xs) = suc (count xs)

see : State (World ℕ) (Ending ℕ) → List ℕ
see (ended (gives_back n x c)) = 1 ∷ n ∷ x ∷ c.storage 0 ∷ c.storage 1 ∷ c.storage 2 ∷ c.storage 3 ∷ seen_logs c.logs
see (ended (reverts n x)) = 0 ∷ n ∷ x ∷ []
see failed = 0 ∷ 0 ∷ 0 ∷ []
see (at pc st w) = 9 ∷ []

start : Chain ℕ
start = record { storage = write (λ i. 0) 0 77; transient = λ i. 0; logs = []; rest = 0 }

ran : (size bytes input_size input index : ℕ) → List ℕ
ran size bytes n x index =
  let call : Call = record { size = n; input = bytes_of n x; caller = CALLER; value = index % 3; self = 3235774464 + index;
    code_size = size; code = bytes_of size bytes; reads = false } in
  see (run (evm outside call) (record { size = size; bytes = bytes }) 400 (at 0 [] (begun outside call start)))
"""

OPEN = "unfolding binary bytes_of calls copy fetch outside power ran see seen_logs start store unary write\n"


class Maker:
    def __init__(self, pick):
        self.pick, self.code, self.height = pick, b"", 0

    def word(self):
        p = self.pick
        n = p.choice([0, 1, 2, 31, 32, 255, 256, W - 1, W // 2, W // 2 - 1, W // 2 + 1, 1 << 128, p.getrandbits(256),
                      p.getrandbits(256), p.getrandbits(8), p.getrandbits(64), W - p.getrandbits(8) - 1, 1 << p.randrange(256)])  # fmt: skip
        return n % W

    def number(self, n):
        self.code += push(n)
        self.height += 1

    def op(self, name, takes, gives):
        self.code += bytes([CODES[name]])
        self.height += gives - takes

    def small(self, high=0xE0):
        self.number(self.pick.randrange(high))

    def statement(self, deep=True):
        p = self.pick
        k = p.randrange(24)
        if k < 9:
            name = p.choice(PURE)
            n = VALUED[name]
            for _ in range(n if self.height < n or p.random() < 0.6 else 0):
                self.number(self.word())
            if name in ("SIGNEXTEND", "BYTE"):
                # The number of a byte, which is seldom one of a word otherwise. Ethereum's tests don't have all of them.
                self.number(p.choice([0, 29, 30, 30, 31, 32, p.randrange(34)]))
            self.op(name, n, 1)
        elif k == 9 and self.height:
            i = p.randrange(min(16, self.height))
            self.code += bytes([0x80 + i])
            self.height += 1
        elif k == 10 and self.height > 1:
            self.code += bytes([0x90 + p.randrange(min(16, self.height - 1))])
        elif k == 11:
            self.number(self.word())
            self.small()
            self.op(p.choice(["MSTORE", "MSTORE8"]), 2, 0)
        elif k == 12:
            self.small()
            self.op("MLOAD", 1, 1)
        elif k == 13:
            for _ in range(3):
                self.small(0x60)
            self.op(p.choice(["MCOPY", "CALLDATACOPY", "CODECOPY"]), 3, 0)
        elif k == 14:
            self.number(self.word())
            self.small(4)
            self.op(p.choice(["SSTORE", "TSTORE"]), 2, 0)
        elif k == 15:
            self.small(4)
            self.op(p.choice(["SLOAD", "TLOAD", "CALLDATALOAD"]), 1, 1)
        elif k == 16:
            self.op(p.choice(["CALLER", "ADDRESS", "CALLVALUE", "CALLDATASIZE", "CODESIZE", "RETURNDATASIZE"]), 0, 1)
        elif k == 17:
            n = p.randrange(5)
            for _ in range(n):
                self.number(self.word())
            self.small(0x50)
            self.small()
            self.op(f"LOG{n}", n + 2, 0)
        elif k == 18:
            # A call to the contract that gives back its input, and then a part of that.
            name = p.choice(["CALL", "CALLCODE", "STATICCALL", "DELEGATECALL"])
            for _ in range(4):
                self.small(0x50)
            if name.startswith("CALL"):
                self.number(0)
            self.number(4 + (p.getrandbits(90) << 160))
            self.number(100000)
            self.op(name, 6 + name.startswith("CALL"), 1)
            self.small(0x18)
            self.small(0x18)
            self.small()
            self.op("RETURNDATACOPY", 3, 0)
        elif k == 19:
            self.op("PC", 0, 1)
        elif k == 20:
            # What these give isn't known, so only that they work is compared.
            self.op(p.choice(["GAS", "MSIZE"]), 0, 1)
            self.op("POP", 1, 0)
        elif k == 21:
            other = p.choice([4, OTHER, OTHER, OTHER + (p.getrandbits(90) << 160)])
            self.small(0x80)
            self.small(0x80)
            self.small()
            self.number(other)
            self.op("EXTCODECOPY", 4, 0)
            self.number(other)
            self.op("EXTCODESIZE", 1, 1)
        elif k == 22:
            name = p.choice(["CREATE", "CREATE2"])
            if name == "CREATE2":
                self.number(p.getrandbits(256))
            self.number(0)
            self.small()
            self.number(0)
            self.op(name, 3 + (name == "CREATE2"), 1)
            self.op("ISZERO", 1, 1)
            self.op("RETURNDATASIZE", 0, 1)
        elif deep:
            # A jump over some statements, or not, which leave the stack as they found it.
            if not self.height:
                self.number(self.word())
            inner = Maker(p)
            for _ in range(p.randrange(1, 4)):
                inner.statement(False)
            inner.code += bytes([CODES["POP"]]) * inner.height
            self.height -= 1
            to = len(self.code) + 4 + len(inner.code)
            if p.random() < 0.03:
                to += p.choice([-1, 1])
            self.code += b"\x61" + to.to_bytes(2, "big") + b"\x57" + inner.code + b"\x5b"

    def make(self):
        for _ in range(self.pick.randrange(4, 30)):
            self.statement()
        for i in range(min(KEPT, self.height)):
            self.number(0x100 + 32 * i)
            self.op("MSTORE", 2, 0)
        self.number(0x100 + 32 * KEPT if self.pick.random() < 0.9 else SEEN)
        self.number(0)
        if self.pick.random() < 0.03:
            self.code += b"\xfe"
        self.op(self.pick.choice(["RETURN"] * 17 + ["REVERT"] * 2 + ["SELFDESTRUCT"]), 2, 0)
        return self.code


def on_foundry(folder, codes, inputs):
    (folder / "test").mkdir()
    (folder / "test/Run.t.sol").write_text(TEST.replace("OTHER", hex(OTHER)).replace("BYTES", LOOKED.hex()))
    (folder / "foundry.toml").write_text(
        '[profile.default]\nevm_version = "osaka"\ngas_limit = 9000000000000\nmemory_limit = 4000000000\n'
        'fs_permissions = [{ access = "read-write", path = "./" }]\n'
    )
    (folder / "programs.json").write_text(
        json.dumps({"codes": ["0x" + c.hex() for c in codes], "inputs": ["0x" + c.hex() for c in inputs]})
    )
    p = subprocess.run(["forge", "test", "--offline"], cwd=folder, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit((p.stdout + p.stderr)[-3000:])
    return [bytes.fromhex(x[2:]) for x in (folder / "results.txt").read_text().split()]


def expected(raw):
    """The numbers of `see` in the test's bytes."""

    def number(n):
        nonlocal raw
        x, raw = int.from_bytes(raw[:n], "big"), raw[n:]
        return x

    out = [number(1), number(32)]
    out.append(number(out[1]))
    while raw:
        if len(out) < 7:
            out.append(number(32))
            continue
        n = number(32)
        out += [n, *(number(32) for _ in range(n))]
        size = number(32)
        out += [size, number(size)]
    return out


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    pick = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    codes = [Maker(pick).make() for _ in range(count)]
    inputs = [pick.randbytes(pick.randrange(100)) for _ in range(count)]
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder).resolve()
        results = on_foundry(folder, codes, inputs)
        caller = "0x7FA9385bE102ac3EAc297483Dd6233D62b3e1496"
        head = HEAD.replace("CALLER", str(int(caller, 16))).replace("OTHER", str(OTHER))
        head = head.replace("SIZE", str(len(LOOKED))).replace("BYTES", str(int.from_bytes(LOOKED, "big")))
        lib = ROOT / "antt/lib"
        project = {
            "mounts": {"std": str(lib), "native": str(lib / "native"), "lifter": str(HERE)},
            "native-extensions": ["nat"],
        }

        def part(k):
            work = folder / f"part{k}"
            (work / "src").mkdir(parents=True)
            (work / "antt-project.json").write_text(json.dumps({"name": f"part{k}", **project}))
            tests = []
            for i in range(k, count, 6):
                want = " ∷ ".join(map(str, expected(results[i])))
                args = (
                    len(codes[i]),
                    int.from_bytes(codes[i], "big"),
                    len(inputs[i]),
                    int.from_bytes(inputs[i], "big"),
                    i,
                )
                tests.append(f"\ntest{i} : ran {' '.join(map(str, args))} ≡ {want} ∷ []\n{OPEN}test{i} = refl\n")
            (work / "src/Lib.antt").write_text(head + "".join(tests))
            p = subprocess.run([TOOLS / "antt", "check", "--no-cache", "src"], cwd=work, capture_output=True, text=True)
            said = p.stdout + p.stderr
            failed = [i for i in range(k, count, 6) if f"in `test{i}`" in said]
            return failed, "" if p.returncode == 0 or failed else said[:3000]

        with ThreadPoolExecutor(6) as pool:
            parts = list(pool.map(part, range(6)))
    failed = sorted(i for f, _ in parts for i in f)
    for _, said in parts:
        if said:
            print(said)
    ended = sum(r[0] for r in results)
    print(json.dumps({"programs": count, "succeed": ended, "revert or fail": count - ended, "differ": len(failed)}))
    for i in failed[:5]:
        print(i, codes[i].hex(), inputs[i].hex(), expected(results[i]))
    return bool(failed) or any(said for _, said in parts)


if __name__ == "__main__":
    sys.exit(main())
