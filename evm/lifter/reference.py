# SPDX-License-Identifier: Apache-2.0
"""An EVM of Cancun that counts gas, to see what Ethereum's official tests do. No proof rests on it.

`official.py` checks that it ends each test in the state that Ethereum wants. It also notes what went on in each call of a
contract, so that the model in `World.antt` can be asked for the same.
"""

import hashlib

W, HALF = 1 << 256, 1 << 255
CALLS = {0xF0, 0xF1, 0xF2, 0xF4, 0xF5, 0xFA}
DEPTH, CODE, INIT = 1024, 24576, 49152


class Halt(Exception):
    """All gas is gone: because there was too little of it, or because an instruction can't be done."""

    def __init__(self, of_gas, not_allowed=False):
        self.of_gas = of_gas
        self.not_allowed = not_allowed


class Beyond(Exception):
    """This can't be told here."""


def keccak(data):
    return hashlib.new("keccak-256", data).digest()


def number(data):
    return int.from_bytes(data, "big")


def signed(x):
    return x - W if x >= HALF else x


def words(n):
    return (n + 31) // 32


def rlp(x):
    if isinstance(x, int):
        x = x.to_bytes((x.bit_length() + 7) // 8, "big")
    if isinstance(x, bytes):
        if len(x) == 1 and x[0] < 0x80:
            return x
        base = 0x80
    else:
        x, base = b"".join(map(rlp, x)), 0xC0
    if len(x) < 56:
        return bytes([base + len(x)]) + x
    n = len(x).to_bytes((len(x).bit_length() + 7) // 8, "big")
    return bytes([base + 55 + len(n)]) + n + x


# What each instruction takes and gives, and the gas that it always costs.
TAKES, GIVES, COST = [None] * 256, [0] * 256, [0] * 256


def _op(codes, takes, gives, cost):
    for o in codes:
        TAKES[o], GIVES[o], COST[o] = takes, gives, cost


_op([0x00], 0, 0, 0)
_op([0x01, 0x03, *range(0x10, 0x15), 0x16, 0x17, 0x18, 0x1A, 0x1B, 0x1C, 0x1D], 2, 1, 3)
_op([0x02, 0x04, 0x05, 0x06, 0x07, 0x0B], 2, 1, 5)
_op([0x08, 0x09], 3, 1, 8)
_op([0x0A], 2, 1, 10)
_op([0x15, 0x19], 1, 1, 3)
_op([0x20], 2, 1, 30)
_op([0x30, 0x32, 0x33, 0x34, 0x36, 0x38, 0x3A, 0x3D, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x48, 0x4A, 0x58, 0x59, 0x5A, 0x5F], 0, 1, 2)
_op([0x31, 0x3B, 0x3F, 0x54], 1, 1, 0)
_op([0x35, 0x49, 0x51], 1, 1, 3)
_op([0x37, 0x39, 0x3E, 0x5E], 3, 0, 3)
_op([0x3C], 4, 0, 0)
_op([0x40], 1, 1, 20)
_op([0x47], 0, 1, 5)
_op([0x50], 1, 0, 2)
_op([0x52, 0x53], 2, 0, 3)
_op([0x55], 2, 0, 0)
_op([0x56], 1, 0, 8)
_op([0x57], 2, 0, 10)
_op([0x5B], 0, 0, 1)
_op([0x5C], 1, 1, 100)
_op([0x5D], 2, 0, 100)
_op(range(0x60, 0x80), 0, 1, 3)
for _i in range(16):
    _op([0x80 + _i], _i + 1, _i + 2, 3)
    _op([0x90 + _i], _i + 2, _i + 2, 3)
for _i in range(5):
    _op([0xA0 + _i], _i + 2, 0, 375 * (_i + 1))
_op([0xF0], 3, 1, 32000)
_op([0xF1, 0xF2], 7, 1, 0)
_op([0xF3, 0xFD], 2, 0, 0)
_op([0xF4, 0xFA], 6, 1, 0)
_op([0xF5], 4, 1, 32000)
_op([0xFE], 0, 0, 0)
_op([0xFF], 1, 0, 5000)


def _byte(a, b):
    return b >> 8 * (31 - a) & 255 if a < 32 else 0


def _extend(a, b):
    if a > 30:
        return b
    half = 1 << (8 * a + 7)
    low = b & (2 * half - 1)
    return (low - 2 * half) % W if low >= half else low


def _quotient(a, b):
    a, b = signed(a), signed(b)
    return 0 if b == 0 else (abs(a) // abs(b) * (-1 if (a < 0) != (b < 0) else 1)) % W


def _rest(a, b):
    a, b = signed(a), signed(b)
    return 0 if b == 0 else (abs(a) % abs(b) * (-1 if a < 0 else 1)) % W


TWO = {
    0x01: lambda a, b: (a + b) % W,
    0x02: lambda a, b: a * b % W,
    0x03: lambda a, b: (a - b) % W,
    0x04: lambda a, b: a // b if b else 0,
    0x05: _quotient,
    0x06: lambda a, b: a % b if b else 0,
    0x07: _rest,
    0x0B: _extend,
    0x10: lambda a, b: int(a < b),
    0x11: lambda a, b: int(a > b),
    0x12: lambda a, b: int(signed(a) < signed(b)),
    0x13: lambda a, b: int(signed(a) > signed(b)),
    0x14: lambda a, b: int(a == b),
    0x16: lambda a, b: a & b,
    0x17: lambda a, b: a | b,
    0x18: lambda a, b: a ^ b,
    0x1A: _byte,
    0x1B: lambda a, b: b << a & (W - 1) if a < 256 else 0,
    0x1C: lambda a, b: b >> a if a < 256 else 0,
    0x1D: lambda a, b: (signed(b) >> min(a, 256)) % W,
}


class Account:
    __slots__ = ("nonce", "balance", "code", "storage")

    def __init__(self, nonce=0, balance=0, code=b"", storage=None):
        self.nonce, self.balance, self.code, self.storage = nonce, balance, code, storage or {}

    def empty(self):
        return not (self.nonce or self.balance or self.code)


class Note:
    """What went on in one call of a contract, as the model says it: other contracts, hashes and the chain are given."""

    def __init__(self, evm, code, data, caller, value, self_, static):
        self.code, self.input, self.caller, self.value, self.self, self.static = code, data, caller, value, self_, static
        self.storage, self.transient = dict(evm.at(self_).storage), dict(evm.transient.get(self_, {}))
        self.touched, self.touched_transient = set(self.storage), set(self.transient)
        self.logs = len(evm.logs)
        self.clock = 0
        self.asked, self.codes, self.hashes, self.calls = {}, {}, {}, []
        self.stack, self.memory, self.steps, self.reply, self.size = [], bytearray(), 0, b"", len(code) + len(data)
        self.kept = True

    def fits(self, steps, size):
        """A call that is too long isn't noted, so that it doesn't fill the computer's memory."""
        if self.steps > steps or self.size + len(self.memory) > size:
            self.kept, self.asked, self.codes, self.hashes, self.calls, self.storage = False, {}, {}, {}, [], {}
            self.touched, self.touched_transient = set(), set()
        return self.kept

    def ask(self, o, a, x):
        key = o, a, self.clock, len(self.calls)
        if self.asked.setdefault(key, x) != x:
            raise ValueError(f"the model takes {key} for one thing, but it is {self.asked[key]} and {x}")


class EVM:
    def __init__(self, accounts, env, steps, noted):
        """`noted` is how many instructions and bytes a call may have to be noted."""
        self.accounts, self.env, self.steps, self.noted = accounts, env, steps, noted
        self.transient, self.logs, self.undo = {}, [], []
        self.warm, self.first, self.created, self.gone, self.refund = set(), {}, set(), set(), 0
        self.notes = []

    # The state, and how to go back to what it was.

    def at(self, a):
        return self.accounts.get(a) or Account()

    def open(self, a):
        if a not in self.accounts:
            self.accounts[a] = Account()
            self.undo.append(lambda: self.accounts.pop(a))
        return self.accounts[a]

    def put(self, a, name, x):
        account = self.open(a)
        old = getattr(account, name)
        setattr(account, name, x)
        self.undo.append(lambda: setattr(account, name, old))

    def write(self, table, k, x):
        old = table.get(k, 0)
        if x:
            table[k] = x
        else:
            table.pop(k, None)
        self.undo.append(lambda: table.__setitem__(k, old) if old else table.pop(k, None))

    def add(self, some, x):
        if x not in some:
            some.add(x)
            self.undo.append(lambda: some.discard(x))

    def repay(self, n):
        self.refund += n

        def back():
            self.refund -= n

        self.undo.append(back)

    def back_to(self, mark):
        while len(self.undo) > mark:
            self.undo.pop()()

    def move(self, a, b, value):
        if value:
            self.put(a, "balance", self.at(a).balance - value)
            self.put(b, "balance", self.at(b).balance + value)

    def reach(self, x):
        """Whether an account or a place in storage is new to this transaction."""
        new = x not in self.warm
        self.add(self.warm, x)
        return new

    # Calls.

    def call(self, code_of, self_, caller, value, moves, data, gas, static, depth):
        mark = len(self.undo)
        if moves:
            self.open(self_)
            self.move(caller, self_, value)
        try:
            if 1 <= code_of <= 10:
                out, gas = precompile(code_of, data, gas)
                return True, out, gas
            ok, out, gas = self.execute(self.at(code_of).code, data, caller, value, self_, static, gas, depth)
        except Halt:
            ok, out, gas = False, b"", 0
        if not ok:
            self.back_to(mark)
        return ok, out, gas

    def create(self, caller, value, init, gas, salt, depth, nonce):
        """The new contract's address, or none, with what came back and the gas that is left."""
        if salt is None:
            new = number(keccak(rlp([caller.to_bytes(20, "big"), nonce]))[12:])
        else:
            new = number(keccak(b"\xff" + caller.to_bytes(20, "big") + salt.to_bytes(32, "big") + keccak(init))[12:])
        self.add(self.warm, new)
        there = self.at(new)
        if there.nonce or there.code or there.storage:
            return None, b"", 0
        mark = len(self.undo)
        self.put(new, "nonce", 1)
        self.add(self.created, new)
        self.move(caller, new, value)
        try:
            ok, out, gas = self.execute(init, b"", caller, value, new, False, gas, depth)
            if ok:
                gas -= 200 * len(out)
                if gas < 0 or len(out) > CODE or out[:1] == b"\xef":
                    raise Halt(True)
                self.put(new, "code", out)
                return new, b"", gas
        except Halt:
            out, gas = b"", 0
        self.back_to(mark)
        return None, out, gas

    def execute(self, code, data, caller, value, self_, static, gas, depth):
        if not code:
            return True, b"", gas
        note = Note(self, code, data, caller, value, self_, static)
        self.notes.append(note)
        try:
            end = self.go(note, gas, depth)
            note.end = ("gave" if end[0] else "reverted"), end[1]
            return end
        except Halt as e:
            note.end = ("no gas" if e.of_gas else "not allowed" if e.not_allowed else "failed"), b""
            raise
        finally:
            # The state is still that of the last instruction, since nothing is undone yet.
            note.final = {k: self.at(self_).storage.get(k, 0) for k in note.touched}
            note.final_transient = {k: self.transient.get(self_, {}).get(k, 0) for k in note.touched_transient}
            note.said = self.logs[note.logs :][::-1]
            if not note.fits(*self.noted):
                note.memory, note.stack, note.reply, note.said, note.code, note.input = b"", [], b"", [], b"", b""

    def go(self, note, gas, depth):
        code, data, self_, static, st, mem = note.code, note.input, note.self, note.static, note.stack, note.memory
        size, env, pc, reply = len(code), self.env, 0, b""
        lands = set()
        i = 0
        while i < size:
            o = code[i]
            if o == 0x5B:
                lands.add(i)
            i += o - 0x5E if 0x60 <= o < 0x80 else 1

        def room(*parts):
            """The gas for memory up to the end of these parts."""
            most = max((a + n for a, n in parts if n), default=0)
            if most <= len(mem):
                return 0
            if most > 1 << 32:
                raise Halt(True)
            new, old = words(most), len(mem) // 32
            return 3 * new + new * new // 512 - 3 * old - old * old // 512

        def widen(*parts):
            most = max((a + n for a, n in parts if n), default=0)
            if most > len(mem):
                mem.extend(bytes(32 * words(most) - len(mem)))

        def part(source, a, n):
            return source[a : a + n].ljust(n, b"\0") if a < len(source) else bytes(n)

        def pay(n):
            nonlocal gas
            if n > gas:
                raise Halt(True)
            gas -= n

        # Nothing leaves the stack before all is paid, so that a note has it as it was before the last instruction.
        while True:
            self.steps -= 1
            if self.steps < 0:
                raise Beyond("too long")
            o = code[pc] if pc < size else 0
            note.pc, note.reply = pc, reply
            note.steps += 1
            if note.kept and note.steps > self.noted[0]:
                note.fits(*self.noted)
            takes = TAKES[o]
            if takes is None or len(st) < takes or len(st) - takes + GIVES[o] > 1024 or o == 0xFE:
                raise Halt(False)
            pay(COST[o])
            pc += 1
            if o >= 0xA0:
                pass
            elif o in TWO:
                a = st.pop()
                st[-1] = TWO[o](a, st[-1])
                continue
            elif 0x5F <= o < 0x80:
                n = o - 0x5F
                st.append(number(part(code, pc, n)))
                pc += n
                continue
            elif 0x80 <= o < 0x90:
                st.append(st[0x7F - o])
                continue
            elif o >= 0x90:
                n = 0x8E - o
                st[-1], st[n] = st[n], st[-1]
                continue
            args = st[len(st) - takes :][::-1]
            if o == 0:
                return True, b"", gas
            elif o in (0x56, 0x57):
                if o == 0x56 or args[1]:
                    if args[0] not in lands:
                        raise Halt(False)
                    pc = args[0]
                del st[-takes:]
            elif o == 0x50:
                st.pop()
            elif o == 0x5B:
                pass
            elif o in (0x15, 0x19):
                st[-1] = int(args[0] == 0) if o == 0x15 else W - 1 - args[0]
            elif o in (0x08, 0x09):
                a, b, m = args
                st[-3:] = [0 if m == 0 else (a + b if o == 0x08 else a * b) % m]
            elif o == 0x0A:
                a, b = args
                pay(50 * ((b.bit_length() + 7) // 8))
                st[-2:] = [pow(a, b, W)]
            elif o == 0x51:
                pay(room((args[0], 32)))
                widen((args[0], 32))
                st[-1] = number(mem[args[0] : args[0] + 32])
            elif o in (0x52, 0x53):
                a, x = args
                n = 32 if o == 0x52 else 1
                pay(room((a, n)))
                widen((a, n))
                mem[a : a + n] = (x % 256**n).to_bytes(n, "big")
                del st[-2:]
            elif o == 0x20:
                a, n = args
                pay(6 * words(n) + room((a, n)))
                widen((a, n))
                x = bytes(mem[a : a + n])
                h = number(keccak(x))
                if note.kept:
                    note.hashes[n, number(x)] = h
                    note.size += n
                st[-2:] = [h]
            elif o == 0x54:
                k = args[0]
                pay(2100 if self.reach((self_, k)) else 100)
                note.touched.add(k)
                st[-1] = self.at(self_).storage.get(k, 0)
            elif o == 0x55:
                k, x = args
                if static:
                    raise Halt(False, not_allowed=True)
                if gas <= 2300:
                    raise Halt(True)
                now = self.at(self_).storage.get(k, 0)
                was = self.first.get((self_, k), now)
                cost = 2100 if (self_, k) not in self.warm else 0
                pay(cost + (100 if now == x or now != was else 2900 if was else 20000))
                self.reach((self_, k))
                self.first.setdefault((self_, k), now)
                if now != x:
                    if now == was:
                        self.repay(4800 if was and not x else 0)
                    else:
                        self.repay((-4800 if not now else 4800 if not x else 0) if was else 0)
                        self.repay((2800 if was else 19900) if x == was else 0)
                    self.write(self.open(self_).storage, k, x)
                note.touched.add(k)
                del st[-2:]
            elif o == 0x5C:
                note.touched_transient.add(args[0])
                st[-1] = self.transient.get(self_, {}).get(args[0], 0)
            elif o == 0x5D:
                if static:
                    raise Halt(False, not_allowed=True)
                note.touched_transient.add(args[0])
                self.write(self.transient.setdefault(self_, {}), *args)
                del st[-2:]
            elif o in (0x37, 0x39, 0x3E, 0x5E, 0x3C):
                a, b, n = args[-3:]
                if o == 0x3E and b + n > len(reply):
                    raise Halt(False, not_allowed=True)
                cost = 3 * words(n) + room((a, n), *([(b, n)] if o == 0x5E else []))
                if o == 0x3C:
                    who = args[0] % (1 << 160)
                    pay(cost + (2600 if who not in self.warm else 100))
                    self.reach(who)
                    source = self.at(who).code
                    if note.kept:
                        note.codes[args[0], note.clock, len(note.calls)] = source
                        note.size += len(source)
                else:
                    pay(cost)
                    source = {0x37: data, 0x39: code, 0x3E: reply, 0x5E: mem}[o]
                widen((a, n), *([(b, n)] if o == 0x5E else []))
                if n:
                    mem[a : a + n] = part(source, b, n)
                del st[-takes:]
            elif o == 0x35:
                st[-1] = number(part(data, args[0], 32))
            elif o in (0x30, 0x33, 0x34, 0x36, 0x38, 0x3D, 0x58):
                st.append({0x30: self_, 0x33: note.caller, 0x34: note.value, 0x36: len(data), 0x38: size, 0x3D: len(reply), 0x58: pc - 1}[o])
            elif o < 0xA0:
                # What only looks at the chain.
                a = args[0] if args else 0
                if o in (0x31, 0x3B, 0x3F):
                    who = a % (1 << 160)
                    pay(2600 if who not in self.warm else 100)
                    self.reach(who)
                    there = self.at(who)
                    x = there.balance if o == 0x31 else len(there.code) if o == 0x3B else 0 if there.empty() else number(keccak(there.code))
                elif o == 0x47:
                    x = self.at(self_).balance
                elif o == 0x5A:
                    x = gas
                elif o == 0x59:
                    x = len(mem)
                elif o == 0x40:
                    n = env["number"]
                    x = number(keccak(str(a).encode())) if a < n <= a + 256 else 0
                elif o == 0x49:
                    x = env["blobs"][a] if a < len(env["blobs"]) else 0
                else:
                    x = env[o]
                if note.kept:
                    note.ask(o, a, x)
                if o in (0x59, 0x5A):
                    note.clock += 1
                st[len(st) - takes :] = [x]
            elif o < 0xA5:
                a, n = args[:2]
                if static:
                    raise Halt(False, not_allowed=True)
                pay(8 * n + room((a, n)))
                widen((a, n))
                self.logs.append((self_, args[2:], bytes(mem[a : a + n])))
                self.undo.append(self.logs.pop)
                del st[-takes:]
            elif o in (0xF3, 0xFD):
                a, n = args
                pay(room((a, n)))
                widen((a, n))
                return o == 0xF3, bytes(mem[a : a + n]), gas
            elif o == 0xFF:
                if static:
                    raise Halt(False, not_allowed=True)
                to = args[0] % (1 << 160)
                has = self.at(self_).balance
                pay((2600 if to not in self.warm else 0) + (25000 if has and self.at(to).empty() else 0))
                self.reach(to)
                self.move(self_, to, has)
                if self_ in self.created:
                    self.put(self_, "balance", 0)
                    self.add(self.gone, self_)
                note.calls.append(((255, 0, to, 0, 0, 0, 0), 0, b"", {}, {}, []))
                return True, b"", gas
            else:
                before = (dict(self.at(self_).storage), dict(self.transient.get(self_, {})), len(self.logs)) if note.fits(*self.noted) else None
                if o in (0xF0, 0xF5):
                    v, a, n = args[:3]
                    if static:
                        raise Halt(False, not_allowed=True)
                    if n > INIT:
                        raise Halt(True)
                    pay((8 if o == 0xF5 else 2) * words(n) + room((a, n)))
                    widen((a, n))
                    x, give, nonce = bytes(mem[a : a + n]), gas - gas // 64, self.at(self_).nonce
                    pay(give)
                    request = o, 0, 0, v, n, number(x), args[3] if o == 0xF5 else 0
                    if self.at(self_).balance < v or nonce == (1 << 64) - 1 or depth == DEPTH:
                        got, reply, left = 0, b"", give
                    else:
                        self.put(self_, "nonce", nonce + 1)
                        got, reply, left = self.create(self_, v, x, give, args[3] if o == 0xF5 else None, depth + 1, nonce)
                else:
                    g, to = args[:2]
                    v = args[2] if o in (0xF1, 0xF2) else 0
                    a, n, b, k = args[-4:]
                    who = to % (1 << 160)
                    if static and o == 0xF1 and v:
                        raise Halt(False, not_allowed=True)
                    new = o == 0xF1 and v and self.at(who).empty()
                    pay(room((a, n), (b, k)) + (2600 if who not in self.warm else 100) + (9000 if v else 0) + (25000 if new else 0))
                    self.reach(who)
                    widen((a, n), (b, k))
                    x, give = bytes(mem[a : a + n]), min(g, gas - gas // 64)
                    pay(give)
                    give += 2300 if v else 0
                    request = o, g, who, v, n, number(x), 0
                    if self.at(self_).balance < v or depth == DEPTH:
                        got, reply, left = 0, b"", give
                    elif o in (0xF1, 0xFA):
                        got, reply, left = self.call(who, who, self_, v, True, x, give, static or o == 0xFA, depth + 1)
                    elif o == 0xF2:
                        got, reply, left = self.call(who, self_, self_, v, False, x, give, static, depth + 1)
                    else:
                        got, reply, left = self.call(who, self_, note.caller, note.value, False, x, give, static, depth + 1)
                    m = min(k, len(reply))
                    mem[b : b + m] = reply[:m]
                gas += left
                if before:
                    now = self.at(self_).storage, self.transient.get(self_, {})
                    changed = [{k: new.get(k, 0) for k in {*old, *new} if old.get(k, 0) != new.get(k, 0)} for old, new in zip(before, now)]
                    note.touched |= changed[0].keys()
                    note.touched_transient |= changed[1].keys()
                    note.calls.append((request, int(got or 0), reply, *changed, self.logs[before[2] :][::-1]))
                    note.size += len(x) + len(reply) + sum(len(d) for _, _, d in self.logs[before[2] :])
                note.clock += 1
                st[len(st) - takes :] = [int(got or 0)]


# The contracts at addresses 1 to 10.


def on_curve(x, y, p, b):
    return x < p and y < p and ((x, y) == (0, 0) or (y * y - x * x * x - b) % p == 0)


def join(a, b, p):
    """The sum of two points of a curve y^2 = x^3 + b. (0, 0) is the one at infinity."""
    if a == (0, 0) or b == (0, 0):
        return b if a == (0, 0) else a
    if a[0] == b[0]:
        if (a[1] + b[1]) % p == 0:
            return 0, 0
        slope = 3 * a[0] * a[0] * pow(2 * a[1], -1, p)
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, p)
    x = (slope * slope - a[0] - b[0]) % p
    return x, (slope * (a[0] - x) - a[1]) % p


def times(a, n, p):
    out = 0, 0
    while n:
        if n & 1:
            out = join(out, a, p)
        a, n = join(a, a, p), n >> 1
    return out


# What EIP-197 pairs: points of y^2 = x^3 + 3, and points of y^2 = x^3 + 3 / (9 + i) whose coordinates are pairs of numbers,
# (a, b) for a + b i with i^2 = -1. The result has 12 numbers, for the powers of a w with w^6 = 9 + i.
P = 21888242871839275222246405745257275088696311157297823662689037894645226208583
R = 21888242871839275222246405745257275088548364400416034343698204186575808495617
XI, ONE = (9, 1), [1] + [0] * 11


def mul2(a, b):
    return (a[0] * b[0] - a[1] * b[1]) % P, (a[0] * b[1] + a[1] * b[0]) % P


def sub2(a, b):
    return (a[0] - b[0]) % P, (a[1] - b[1]) % P


def inv2(a):
    n = pow(a[0] * a[0] + a[1] * a[1], -1, P)
    return a[0] * n % P, -a[1] * n % P


def power(mul, one, a, n):
    out = one
    while n:
        if n & 1:
            out = mul(out, a)
        a, n = mul(a, a), n >> 1
    return out


TWIST = mul2((3, 0), inv2(XI))
# What the p-th power does to w^2 and w^3.
SHIFT = [power(mul2, (1, 0), XI, (P - 1) // n) for n in (3, 2)]


def on_twist(q):
    x, y = q
    return max(*x, *y) < P and (q == ((0, 0), (0, 0)) or sub2(mul2(y, y), mul2(x, mul2(x, x))) == TWIST)


def chord(a, b):
    """The slope of the line through two points of the second curve, and their sum. None is the one at infinity."""
    if a[0] == b[0]:
        if a[1] != b[1] or a[1] == (0, 0):
            return None, None
        square = mul2(a[0], a[0])
        slope = mul2((3 * square[0], 3 * square[1]), inv2((2 * a[1][0], 2 * a[1][1])))
    else:
        slope = mul2(sub2(b[1], a[1]), inv2(sub2(b[0], a[0])))
    x = sub2(sub2(mul2(slope, slope), a[0]), b[0])
    return slope, (x, sub2(mul2(slope, sub2(a[0], x)), a[1]))


def right_order(q):
    """Whether R times the point is the one at infinity, as those have to be that are paired."""
    out = None
    for bit in bin(R)[2:]:
        out = out and chord(out, out)[1]
        if bit == "1":
            out = chord(out, q)[1] if out else q
    return out is None


def mul12(a, b):
    long = [0] * 23
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                long[i + j] += x * y
    # w^12 = 18 w^6 - 82
    for i in range(22, 11, -1):
        long[i - 6] += 18 * long[i]
        long[i - 12] -= 82 * long[i]
    return [x % P for x in long[:12]]


def pairing(pairs):
    """Whether the product of the pairings of these points is one."""
    out = ONE
    for p, q in pairs:
        if p == (0, 0) or q == ((0, 0), (0, 0)):
            continue
        f, t = ONE, q

        def step(f, t, b):
            slope, after = chord(t, b)
            line = [p[1]] + [0] * 11
            for k, (x, y) in ((1, mul2(slope, (-p[0], 0))), (3, sub2(mul2(slope, t[0]), t[1]))):
                line[k], line[k + 6] = x - 9 * y, y
            return mul12(f, line), after

        for bit in bin(29793968203157093288)[3:]:
            f, t = step(mul12(f, f), t, t)
            if bit == "1":
                f, t = step(f, t, q)
        turn = lambda a: tuple(mul2((x, -y), s) for (x, y), s in zip(a, SHIFT))  # noqa: E731
        once = turn(q)
        twice = turn(once)
        f, t = step(f, t, once)
        f, t = step(f, t, (twice[0], sub2((0, 0), twice[1])))
        out = mul12(out, f)
    return power(mul12, ONE, out, (P**12 - 1) // R) == ONE


def recover(data):
    p, n = 2**256 - 2**32 - 977, 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
    base = (
        0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
        0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
    )
    h, v, r, s = (number(data[i : i + 32]) for i in range(0, 128, 32))
    if v not in (27, 28) or not 0 < r < n or not 0 < s < n:
        return b""
    square = (r**3 + 7) % p
    y = pow(square, (p + 1) // 4, p)
    if y * y % p != square:
        return b""
    y = y if y % 2 == v - 27 else p - y
    back = pow(r, -1, n)
    q = join(times(base, -h * back % n, p), times((r, y), s * back % n, p), p)
    if q == (0, 0):
        return b""
    return keccak(q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big"))[12:].rjust(32, b"\0")


def blake(data):
    mask, rounds = (1 << 64) - 1, number(data[:4])
    start = [0x6A09E667F3BCC908, 0xBB67AE8584CAA73B, 0x3C6EF372FE94F82B, 0xA54FF53A5F1D36F1]
    start += [0x510E527FADE682D1, 0x9B05688C2B3E6C1F, 0x1F83D9ABFB41BD6B, 0x5BE0CD19137E2179]
    order = """0123456789abcdef ea489fd61c02b753 b8c052fdae367194 7931dcbe265a40f8 9057fe2c41b683da
               2c6a0b834d75fe19 c51fed4a0763928b db7ec13950f4862a 6fe9b308c2d714a5 a2847615fb9e3cd0""".split()
    h = [int.from_bytes(data[4 + 8 * i : 12 + 8 * i], "little") for i in range(8)]
    m = [int.from_bytes(data[68 + 8 * i : 76 + 8 * i], "little") for i in range(16)]
    v = h + start
    v[12] ^= int.from_bytes(data[196:204], "little")
    v[13] ^= int.from_bytes(data[204:212], "little")
    v[14] ^= mask if data[212] else 0
    turn = lambda x, n: (x >> n | x << (64 - n)) & mask  # noqa: E731
    for i in range(rounds):
        s = [int(c, 16) for c in order[i % 10]]
        for j, (a, b, c, d) in enumerate([(0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15), (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)]):
            v[a] = (v[a] + v[b] + m[s[2 * j]]) & mask
            v[d] = turn(v[d] ^ v[a], 32)
            v[c] = (v[c] + v[d]) & mask
            v[b] = turn(v[b] ^ v[c], 24)
            v[a] = (v[a] + v[b] + m[s[2 * j + 1]]) & mask
            v[d] = turn(v[d] ^ v[a], 16)
            v[c] = (v[c] + v[d]) & mask
            v[b] = turn(v[b] ^ v[c], 63)
    return b"".join((h[i] ^ v[i] ^ v[i + 8]).to_bytes(8, "little") for i in range(8))


def precompile(i, data, gas):
    def pay(n):
        if n > gas:
            raise Halt(True)
        return gas - n

    n = len(data)
    if i == 1:
        return recover(data.ljust(128, b"\0")), pay(3000)
    if i == 2:
        return hashlib.sha256(data).digest(), pay(60 + 12 * words(n))
    if i == 3:
        return hashlib.new("ripemd160", data).digest().rjust(32, b"\0"), pay(600 + 120 * words(n))
    if i == 4:
        return data, pay(15 + 3 * words(n))
    if i == 5:
        b, e, m = (number(data[j : j + 32].ljust(32, b"\0")) for j in (0, 32, 64))
        rest = data[96:]

        def some(a, k):
            return number(rest[a : a + k]) << 8 * (k - len(rest[a : a + k])) if a < len(rest) else 0

        head = some(b, min(e, 32))
        turns = max(head.bit_length() - 1, 0) + (8 * (e - 32) if e > 32 else 0)
        left = pay(max(200, ((max(b, m) + 7) // 8) ** 2 * max(turns, 1) // 3))
        if b == 0 and m == 0:
            return b"", left
        if max(b, e, m) > 1 << 20:
            raise Beyond("a power of a very long number")
        modulus = some(b + e, m)
        return (pow(some(0, b), some(b, e), modulus) if modulus else 0).to_bytes(m, "big"), left
    if i in (6, 7):
        p, left, data = P, pay(150 if i == 6 else 6000), data.ljust(128, b"\0")
        x = [number(data[j : j + 32]) for j in range(0, 128, 32)]
        if not on_curve(*x[:2], p, 3) or i == 6 and not on_curve(*x[2:], p, 3):
            raise Halt(True)
        q = join((x[0], x[1]), (x[2], x[3]), p) if i == 6 else times((x[0], x[1]), x[2], p)
        return q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big"), left
    if i == 8:
        left = pay(45000 + 34000 * (n // 192))
        if n % 192:
            raise Halt(True)
        pairs = []
        for k in range(0, n, 192):
            x = [number(data[j : j + 32]) for j in range(k, k + 192, 32)]
            # The part with i comes first.
            p, q = (x[0], x[1]), ((x[3], x[2]), (x[5], x[4]))
            if not on_curve(*p, P, 3) or not on_twist(q) or q != ((0, 0), (0, 0)) and not right_order(q):
                raise Halt(True)
            pairs.append((p, q))
        return int(pairing(pairs)).to_bytes(32, "big"), left
    if i == 9:
        if n != 213 or data[212] > 1:
            raise Halt(True)
        left = pay(number(data[:4]))
        if number(data[:4]) > 100000:
            raise Beyond("too many rounds of a hash")
        return blake(data), left
    left = pay(50000)
    if n != 192 or b"\1" + hashlib.sha256(data[96:144]).digest()[1:] != data[:32]:
        raise Halt(True)
    raise Beyond("a proof about a blob")


def blob_price(excess):
    """e^(excess / 3338477), rounded down as Ethereum does."""
    out, term, i, d = 0, 3338477, 1, 3338477
    while term:
        out += term
        term, i = term * excess // (d * i), i + 1
    return out // d


def hexed(x):
    return int(x, 16) if x not in ("0x", "") else 0


def raw(x):
    return bytes.fromhex(x[2:])


def accounts_of(some):
    return {
        int(a, 16): Account(hexed(x["nonce"]), hexed(x["balance"]), raw(x["code"]), {hexed(k): hexed(v) for k, v in x["storage"].items() if hexed(v)})
        for a, x in some.items()
    }


def transact(test, which, steps=200_000_000, noted=(2000, 60_000)):
    """One of Ethereum's tests: a transaction, and what is left after it."""
    t, e = test["transaction"], test["env"]
    data, limit, value = raw(t["data"][which["data"]]), hexed(t["gasLimit"][which["gas"]]), hexed(t["value"][which["value"]])
    base, sender, nonce = hexed(e["currentBaseFee"]), int(t["sender"], 16), hexed(t["nonce"])
    price = hexed(t["gasPrice"]) if "gasPrice" in t else min(hexed(t["maxFeePerGas"]), base + hexed(t["maxPriorityFeePerGas"]))
    blobs, coinbase = [int(x, 16) for x in t.get("blobVersionedHashes", [])], int(e["currentCoinbase"], 16)
    blob = blob_price(hexed(e["currentExcessBlobGas"]))
    env = {"number": hexed(e["currentNumber"]), "blobs": blobs, 0x32: sender, 0x3A: price, 0x41: coinbase, 0x42: hexed(e["currentTimestamp"])}
    env |= {0x43: hexed(e["currentNumber"]), 0x44: hexed(e["currentRandom"]), 0x45: hexed(e["currentGasLimit"]), 0x46: hexed(test["config"]["chainid"])}
    env |= {0x48: base, 0x4A: blob}
    evm = EVM(accounts_of(test["pre"]), env, steps, noted)
    evm.warm |= {sender, coinbase, *range(1, 11)}
    gas = limit - 21000 - sum(16 if b else 4 for b in data)
    lists = t.get("accessLists")
    for x in (lists[which["data"]] if lists else None) or []:
        a = int(x["address"], 16)
        evm.warm |= {a, *((a, hexed(k)) for k in x["storageKeys"])}
        gas -= 2400 + 1900 * len(x["storageKeys"])
    evm.put(sender, "balance", evm.at(sender).balance - limit * price - 131072 * len(blobs) * blob)
    evm.put(sender, "nonce", nonce + 1)
    if t["to"]:
        to = int(t["to"], 16)
        evm.warm.add(to)
        _, _, gas = evm.call(to, to, sender, value, True, data, gas, False, 0)
    else:
        gas -= 32000 + 2 * words(len(data))
        _, _, gas = evm.create(sender, value, data, gas, None, 0, nonce)
    used = limit - gas
    used -= min(evm.refund, used // 5)
    evm.put(sender, "balance", evm.at(sender).balance + (limit - used) * price)
    evm.put(coinbase, "balance", evm.at(coinbase).balance + used * (price - base))
    for a in evm.gone:
        del evm.accounts[a]
    return evm


def differs(evm, post):
    """Where the state isn't what Ethereum says it is."""
    want, out = accounts_of(post["state"]), []
    for a in {*want, *evm.accounts}:
        x, y = evm.at(a), want.get(a) or Account()
        out += [f"{name} of {a:#x}: {getattr(x, name)} instead of {getattr(y, name)}" for name in Account.__slots__ if getattr(x, name) != getattr(y, name)]
    if "0x" + keccak(rlp([[a.to_bytes(20, "big"), [k.to_bytes(32, "big") for k in ks], x] for a, ks, x in evm.logs])).hex() != post["logs"]:
        out.append("logs")
    return out
