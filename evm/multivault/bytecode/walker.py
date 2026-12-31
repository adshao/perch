# SPDX-License-Identifier: Apache-2.0
"""The parts of the proof generator that know this vault's rules."""

from functools import reduce

from symbolic import FlowProver, Prover

FROM, TO = "(slot c c.caller)", "(slot c c.arg)"
SENT = f"((db {FROM}) - c.other)"
PAID = "((c.arg * ((db 0) + 1)) / ((db 1) + 1))"
RECEIVED = f"(debited c db {TO})"


class Transfers:
    """What a comparison of sender and receiver tells about their slots."""

    def compared(self, equal, fact, flipped):
        same = f"(sym {fact})" if flipped else fact
        if equal:
            self.path["self"] = self.fresh()
            return [
                ("c.caller ≡ c.arg", same),
                (f"{RECEIVED} + c.other ≡ db {FROM}", f"self-received c db {same} omega"),
            ]
        differ = f"(λ e. {fact} (sym e))" if flipped else fact
        self.path["apart"] = name = f"apart{self.count}"
        return [(f"{FROM} ≢ {TO}", f"slots-apart c sep fc omega {differ}", name)]

    def named(self, facts):
        out = ""
        for ty, pf, *name in facts:
            out += f"let {name[0] if name else self.fresh()} : {ty} = {pf} in "
        return out

    def received(self, key, value):
        """Before the debit, a different holder's shares are what they are after it."""
        if key == TO and "apart" in self.path and value == f"(db {TO})":
            return RECEIVED, f"sym (set-other db {FROM} {SENT} {TO} {self.path['apart']})"
        return None


class Runtime(Transfers, Prover):
    def __init__(self, *args):
        super().__init__(*args)
        self.path = {"addresses": ("c.caller",)}

    def lets(self, facts):
        return self.named(facts)

    def learn(self, a, b, equal, fact):
        if {a, b} == {"c.caller", "c.arg"}:
            return self.compared(equal, fact, a == "c.arg")
        if equal and "(c.arg % 2 ^ 160)" in (a, b):
            self.path["addresses"] = ("c.caller", "c.arg")
        return super().learn(a, b, equal, fact)

    def loaded(self, key, value):
        return self.received(key, value)

    def reorder(self, db):
        """Bring writes to the totals and the holder into the order of the statement."""
        writes = list(db[0].items())
        store = lambda ws, s: reduce(lambda s, w: f"(set {s} {w[0]} {w[1]})", ws, s)  # noqa: E731
        order = [0, 1, FROM]
        if store(writes, "db") != db[1] or {k for k, _ in writes} != set(order):
            return None
        steps, high = [], f"(let up : 3 < {FROM} = sep.high c.caller fc in omega)"
        for end in (2, 1):
            for i in range(end):
                (k, v), (j, w) = writes[i : i + 2]
                if order.index(k) > order.index(j):
                    rest = f"(λ s. {store(writes[i + 2 :], 's')})"
                    apart = high if FROM in (k, j) else "omega"
                    steps.append(
                        f"ap {rest} (set-swap {store(writes[:i], 'db')} {k} {v} {j} {w} {apart})"
                    )
                    writes[i : i + 2] = (j, w), (k, v)
        return " ∙ ".join(steps)

    def ask(self, fuel, pc, st, mem, db):
        """The token call that the statement expects, and all that may follow."""
        if "reply" in self.path:
            raise ValueError(f"a second call at {pc}")
        m = self.path["method"]
        if m > 1:
            raise ValueError("a transfer of shares asks nobody")
        request = ("(pull c.self c.caller c.arg)", f"(pay c.caller {PAID})")[m]
        moves = self.reorder(db) or "refl"
        if st[0] == "((db 3) % 2 ^ 160)" and FROM in db[0]:
            # The program read its token before it wrote, and the statement reads it after.
            before = reduce(
                lambda s, w: f"(set {s} {w[0]} {w[1]})",
                list(db[0].items())[: list(db[0]).index(FROM)],
                "db",
            )
            high = f"(let up : 3 < {FROM} = sep.high c.caller fc in omega)"
            why = f"set-other {before} {FROM} {db[0][FROM]} 3 {high}"
            now = f"(({db[1]} 3) % 2 ^ 160)"
            m = self.motive(fuel + 1, pc - 2, st[1:], mem, db)
            body = self.ask(fuel, pc, [now] + st[1:], mem, db)
            return f"become {m} _ {now} (ap (λ x. x % 2 ^ 160) (sym ({why})))\n ({body})"
        r, new = self.fresh(), self.fresh()
        goal, path = self.goal, self.path
        self.goal, self.path = f"Settles db {r} {new}", path | {"reply": (r, new)}
        rest = self.resume(fuel, pc, st, mem, r, new)
        self.goal, self.path = goal, path
        parts = ["(λ ok. absurd (omega ok))"] * 3
        parts[m] = f"(λ ok. waits {request} ({moves}) (λ {r}. λ {new}. {rest}))"
        return f"({', '.join(parts)}, (λ d. λ r. λ t. absurd ({'dr'[m]} omega)))"

    def settled(self, kind):
        """All ways to settle a reply but one contradict the facts of this path."""
        r, new = self.path["reply"]
        end = {"ok": f"(delivered {new} 1)", "bad": "(undone db)", "passed": "(passed db)"}[kind]
        no, yes = "absurd omega", "refl"
        a, b, c, d, e = (yes if kind == k else no for k in ("bad", "passed", "bad", "ok", "bad"))
        return (
            f"(settles (λ z. {end} ≡ z) db {r} {new} (λ x. λ y. {a}) (λ x. λ y. {b})"
            f" (λ x. λ y. {c}) (λ x. λ y. λ z. {d}) (λ x. λ y. λ z. {e}))"
        )

    def leaf(self, kind, pc, db):
        self.leaves.append((kind, pc))
        if "reply" in self.path:
            return self.settled(kind)
        parts = ["(λ ok. absurd (omega ok))"] * 3
        rest = "refl"
        if kind == "ok":
            m = self.path["method"]
            parts[m] = "(λ ok. refl)"
            if "self" in self.path:
                parts[m] = "(λ ok. self-transfer c db omega omega)"
            rest = f"absurd ({'drt'[m]} omega)"
        return f"({', '.join(parts)}, (λ d. λ r. λ t. {rest}))"


class Source(Transfers, FlowProver):
    last = ("ask",)

    def __init__(self, *args):
        super().__init__(*args)
        self.eval = "eval c db"
        self.path = {}

    def prove(self):
        start = "(set (set (set (λ k. 0) 1 c.caller) 2 c.arg) 3 c.other)"
        return self.go(0, ({}, "db"), ({1: "c.caller", 2: "c.arg", 3: "c.other"}, start))

    def go(self, i, db, regs):
        while i < len(self.ops):
            op, *a = self.ops[i]
            i += 1
            rest = f"{self.label}{i}"
            reg = regs[0]
            value = lambda x: x[1] if x[0] == "num" else regs[0][x[1]]  # noqa: E731, B023
            if op == "calc":
                return self.calc(i, a[0], a[1], value(a[2]), value(a[3]), db, regs)
            if op == "move":
                regs = self.bind(regs, a[0], value(a[1]))
            elif op == "borrow":
                regs = self.bind(regs, a[0], 0)
            elif op == "total":
                regs = self.bind(regs, a[1], Prover.read(db, a[0]))
            elif op == "held":
                key = f"(slot c {reg[a[2]]})"
                loaded = Prover.read(db, key)
                form = self.received(key, loaded)
                if form:
                    m = f"(λ z. {self.goal} (eval c db {rest} {db[1]} (set {regs[1]} {a[0]} z)))"
                    body = self.go(i, db, self.bind(regs, a[0], form[0]))
                    return f"become {m} _ {form[0]} ({form[1]})\n ({body})"
                regs = self.bind(regs, a[0], loaded)
            elif op == "ask":
                break
            elif op in ("setTotal", "setHeld"):
                key = a[0] if op == "setTotal" else f"(slot c {reg[a[2]]})"
                v = reg[a[3]]
                db = (db[0] | {key: v}, f"(set {db[1]} {key} {v})")
                regs = self.bind(regs, a[1] if op == "setTotal" else a[0], 0)
            elif op == "same":
                d, x, y = a[0], reg[a[1]], reg[a[2]]
                m = f"(λ z. {self.goal} (eval c db {rest} {db[1]} (set {regs[1]} {d} z)))"
                f, before, out = self.fresh(), dict(self.path), []
                for equal in (True, False):
                    self.path = dict(before)
                    known = self.named(self.compared(equal, f, x == "c.arg"))
                    out.append(known + self.go(i, db, self.bind(regs, d, int(equal))))
                self.path = before
                return f"splitEQ {m} {x} {y}\n (λ {f}. {out[0]})\n (λ {f}. {out[1]})"
            elif reg[a[0]]:
                if a[1]:
                    return "((λ ok. self-transfer c db omega omega), (λ bad. absurd (bad omega)))"
                return "((λ ok. absurd (omega ok)), (λ bad. refl))"
        return "((λ ok. refl), (λ bad. absurd (bad omega)))"
