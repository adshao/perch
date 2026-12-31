# SPDX-License-Identifier: Apache-2.0
"""Look for a witness that a call to one function breaks a rule: first from the state in which a transaction finds a new contract,
with up to three calls, then from any state that the rule allows.

A witness that starts from the first is an attack that anybody can make, as far as the actors are contracts that anybody can write.
One that starts from the second only shows that the rule isn't kept by itself: nobody showed that such a state can be reached."""

import collections
import time

from explore import Base, Explorer
from replay import Scene, simpler

NEW, ALLOWED = "a new contract, nothing in transient storage", "a state that the rule allows, not shown to be reachable"
# What came of it. `scene` has what to replay. `whole`: the rule is broken when the transaction ends, not only within it.
Witness = collections.namedtuple("Witness", "scene start whole stays seconds calls")


class Report:
    def __init__(self, name):
        self.name, self.witnesses, self.refuted, self.left, self.tried = name, [], [], collections.Counter(), []

    @property
    def best(self):
        return self.witnesses[-1] if self.witnesses else None


def look(name, code, functions, rule, solver, this, known=None, seconds=300, calls=3, further=2, tops=1, log=lambda x: None):
    """`functions` has the signatures of those that may be called, by selector, and `name` is the one that is asked about. `known` is
    what a new contract has in storage. Gives a `Report`."""
    report, started = Report(name), time.monotonic()
    asked = next(s for s, signature in functions.items() if signature.split("(")[0] == name)

    known_answers = {}

    def explorer(base, needed=asked):
        return Explorer(code, functions, rule, solver, base, this, needed=needed, known=known_answers)

    def attempt(found, e, start):
        """Replay it here."""
        try:
            scene = Scene(found, e, simpler(found.way))
            why, broken = scene.confirm()
            if why:
                scene = Scene(found, e)
                why, broken = scene.confirm()
        except ValueError as x:
            why = str(x)
        if why:
            report.refuted.append(f"{name}: {why}")
            log(f"  not confirmed: {why}")
            return None
        # A call inside of another may be undone later, with all that it changed.
        ends = scene.calls[scene.made][4] is None
        w = Witness(scene, start, ends, all(scene.went), time.monotonic() - started, len(scene.calls))
        log(f"  {'whole transaction' if ends else 'a call within one'}, {w.calls} calls, {w.seconds:.1f}s, from {start}")
        report.witnesses.append(w)
        return w

    def spent():
        return time.monotonic() - started

    new = Base(known={"storage": known or {}})
    for n in range(1, calls + 1):
        e = explorer(new)
        found = None
        for x in e.search(n, max(1, seconds - spent()), tops=tops, only=lambda w, made: made.name == functions[asked]):
            found = attempt(x, e, NEW) and x
            if found:
                break
        report.tried.append(f"{n} call{'s' * (n > 1)} from a new contract: {sum(e.ends.values())} ways to the end of a call, {spent():.1f}s")
        report.left += e.left
        log("  " + report.tried[-1])
        if found:
            if not found.whole:
                # The rule is broken within a transaction. Whether one can also end so is worth more.
                for m in range(len(found.way.made), len(found.way.made) + further + 1):
                    e = explorer(new, None)
                    for x in e.search(m, max(1, min(seconds / 2, seconds - spent())), starts=reversed(e.resume(found.way, m)), only=lambda w, made: made.entry is None):
                        if attempt(x, e, NEW):
                            return report
                    report.left += e.left
            return report
        if spent() > seconds:
            break
    for n in (1, 2):
        e = explorer(Base(any_=("storage", "transient")))
        # What is only kept for one transaction could be anything in the next one too, so there is only one.
        for x in e.search(n, max(10, seconds / 3), only=lambda w, made: made.name == functions[asked]):
            if attempt(x, e, ALLOWED):
                return report
        report.tried.append(f"{n} call{'s' * (n > 1)} from any state that the rule allows: {sum(e.ends.values())} ways to the end of a call, {spent():.1f}s")
        report.left += e.left
        log("  " + report.tried[-1])
    return report
