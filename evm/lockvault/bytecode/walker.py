# SPDX-License-Identifier: Apache-2.0
"""The parts of the proof generator that know this vault's rules."""

from functools import partial

from symbolic import FlowProver, Prover

PAID = "((c.arg * ((db 0) + 1)) / ((db 1) + 1))"
# What the statement calls the rules after each call of a function to others.
STAGES = (("depositEnd",), ("redeemEnd",), ("lendPaid", "lendTold", "lendEnd"))


def settled(kind, ok):
    """The four rules for a reply. All but the one that applies contradict the path.

    `ok` proves what has to hold after the last reply. It is None if a call follows.
    """
    no, yes = "absurd omega", "refl"
    bad, passed = (yes if kind == k else no for k in ("bad", "passed"))
    never = "g" if ok is None else "(g, d)"
    done = yes if kind == "ok" else f"absurd (omega {never})"
    undone = {"bad": yes, "passed": no, "ok": f"absurd (n omega {ok})"}[kind]
    good = f"(λ g. {done})" if ok is None else f"(λ g. λ d. {done})"
    return f"((λ g. λ s. {bad}), (λ g. λ s. {passed}), {good}, (λ g. λ n. {undone}))"


class Runtime(Prover):
    def __init__(self, *args):
        super().__init__(*args)
        self.path = {"addresses": ("c.caller",), "stage": 0}

    def ask(self, fuel, pc, st, mem, db):
        """A call to other code, and all that the program does after it."""
        m, stage = self.path["method"], self.path["stage"]
        r, now = self.fresh(), self.fresh()
        goal, path = self.goal, self.path
        self.goal = f"{STAGES[m][stage]} c db {r} {now}"
        self.path = path | {"stage": stage + 1}
        rest = self.resume(fuel, pc, st, mem, r, now)
        self.goal, self.path = goal, path
        asks = f"(_, (refl, λ {r}. λ {now}. {rest}))"
        if stage:
            no = "absurd omega"
            return (
                f"((λ g. λ s. {no}), (λ g. λ s. {no}), (λ g. {asks}), (λ g. λ n. absurd (n omega)))"
            )
        parts = ["(λ ok. absurd (omega ok))"] * 3
        parts[m] = f"(λ ok. {asks})"
        return f"({', '.join(parts)}, (λ d. λ r. λ l. absurd ({'drl'[m]} omega)))"

    def leaf(self, kind, pc, db):
        self.leaves.append((kind, pc))
        m, stage = self.path.get("method"), self.path["stage"]
        if stage:
            return settled(kind, ("omega", "only", "only")[m] if stage == len(STAGES[m]) else None)
        if kind != "bad":
            raise ValueError(f"{kind} before the first call")
        no = "(λ ok. absurd (omega ok))"
        return f"({no}, {no}, {no}, (λ d. λ r. λ l. refl))"


class Source(FlowProver):
    """The checked source against the same rules."""

    # What the goal is after each reply: for the last one the condition, the storage
    # that a success leaves, and why the condition holds. Before it, the next request.
    ENDS = {
        "deposit": ("(depositOK c {now})", "(opened (depositTo c {now}))", "omega"),
        "redeem": ("One", "(opened {now})", "only"),
        "lend": ("One", "(opened (set {now} 0 ((db 0) + fee c.arg)))", "only"),
    }
    BETWEEN = {
        "lend": (
            "(tell c.caller c.arg (fee c.arg)) {now} (lendTold c db)",
            "(pull c.self c.caller (c.arg + fee c.arg) {now}) {now} (lendEnd c db)",
        )
    }

    def __init__(self, name, label, goal, ops, hints):
        # `setTotal` also takes a number, so its register needs a word too.
        whole = [
            (*op[:-1], ("reg", op[-1])) if op[0] == "setTotal" and isinstance(op[-1], int) else op
            for op in ops
        ]
        super().__init__(label, goal, whole, hints)
        self.name, self.eval, self.asked = name, "eval c db", 0

    def prove(self):
        start = "(set (set (set (λ k. 0) 1 c.caller) 2 c.arg) 3 c.other)"
        return self.go(0, ({}, "db"), ({1: "c.caller", 2: "c.arg", 3: "c.other"}, start))

    def go(self, i, db, regs):
        while i < len(self.ops):
            op, *a = self.ops[i]
            i += 1
            value = partial(self.operand, regs[0])
            if op == "calc":
                return self.calc(i, a[0], a[1], value(a[2]), value(a[3]), db, regs)
            if op == "move":
                regs = self.bind(regs, a[0], value(a[1]))
            elif op == "borrow":
                regs = self.bind(regs, a[0], 0)
            elif op == "total":
                regs = self.bind(regs, a[1], Prover.read(db, a[0]))
            elif op == "held":
                regs = self.bind(regs, a[0], Prover.read(db, f"(slot c {value(a[2])})"))
            elif op in ("setTotal", "setHeld"):
                key = a[0] if op == "setTotal" else f"(slot c {value(a[2])})"
                v = value(a[3])
                db = (db[0] | {key: v}, f"(set {db[1]} {key} {v})")
                regs = self.bind(regs, a[1] if op == "setTotal" else a[0], 0)
            elif op in ("ask", "inform"):
                return self.ask(i, self.bind(regs, a[1 if op == "ask" else 0], 0))
            elif value(a[0]):
                return "((λ ok. absurd (omega ok)), (λ bad. refl))"
        return f"((λ ok. refl), (λ bad. absurd (bad {self.ENDS[self.name][2]})))"

    @staticmethod
    def operand(regs, x):
        """What a register holds, or the number that stands in its place."""
        if isinstance(x, tuple) and x[0] == "num":
            return x[1]
        return regs[x[1] if isinstance(x, tuple) else x]

    def ask(self, i, regs):
        """The rest of the function, for any storage that others leave."""
        between = self.BETWEEN.get(self.name, ())
        stage, first = self.asked, self.asked == 0
        if stage > len(between):
            raise ValueError("a call too many")
        r, now = self.fresh(), f"now{stage}"
        goal, self.asked = self.goal, stage + 1
        if stage < len(between):
            then = f"(λ o. Asking o {between[stage].format(now=now)})"
            self.goal, use = then, f"proceeds db {r} {then}"
        else:
            ok, new = (x.format(now=now) for x in self.ENDS[self.name][:2])
            self.goal, use = f"Meets {ok} (delivered {new} 1) db", f"answers db {r} {ok} {new}"
        rest = self.go(i, ({}, now), regs)
        self.goal, self.asked = goal, stage
        body = f"({self.eval} {self.label}{i} {now} {regs[1]})"
        asks = f"(_, (refl, λ {r}. λ {now}. {use} {body} (λ good. {rest})))"
        return f"((λ ok. {asks}), (λ bad. absurd (bad omega)))" if first else asks
