# SPDX-License-Identifier: Apache-2.0
"""Look for inputs for which some conditions hold, with z3. Hashes are first any words that differ where their data does. Then each
that comes out is told what it really is, until the inputs that z3 gives are right for the real hashes too."""

import re
import subprocess
import threading
import time

import signing
import terms
from terms import OPAQUE, Model, Script, num, real

VALUE = re.compile(r"#x([0-9a-f]+)|#b([01]+)")


class Solver:
    def __init__(self, z3="z3", seconds=60, rounds=14, cache=True):
        self.command, self.seconds, self.rounds = [z3, "-in", "-smt2"], seconds, rounds
        self.process, self.asked, self.spent, self.late = None, 0, 0.0, 0

    def start(self):
        self.process = subprocess.Popen(["nice", "-n", "15", *self.command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.process = None

    def tell(self, text):
        """What z3 answers to this, or None if it takes too long."""
        if not self.process:
            self.start()
        process = self.process
        # z3's own limit isn't always kept.
        timer = threading.Timer(self.seconds + 5, process.kill)
        timer.start()
        out = []
        try:
            process.stdin.write(text + '\n(echo "done")\n')
            process.stdin.flush()
            while (line := process.stdout.readline()) and line.strip() != "done":
                out.append(line)
            if not line:
                self.stop()
                return None
        except BrokenPipeError:
            self.stop()
            return None
        finally:
            timer.cancel()
        return "".join(out)

    def solve(self, conditions, seconds=None):
        """A `Model` in which all of these hold, False if there is none, or None if that isn't known."""
        conditions = [c for c in conditions if c is not True]
        if any(c is False for c in conditions):
            return False
        started = time.monotonic()
        try:
            return self.look(conditions, seconds or self.seconds)
        finally:
            self.asked += 1
            self.spent += time.monotonic() - started

    def look(self, conditions, seconds):
        found = self.guess(conditions, seconds)
        if found is None:
            # Nobody finds a signature by looking. So one of the inputs is an account whose key is known here.
            for e in Script.inside(conditions):
                if e.op == "recover" and (some := self.guess(conditions, seconds, signed=e)):
                    return some
        return found

    def guess(self, conditions, seconds, signed=None):
        script = Script()
        try:
            wanted = [script.ref(c) for c in conditions]
        except terms.Unknown:
            return None
        head = [f"(reset)\n(set-option :timeout {int(seconds * 1000)})\n(set-logic QF_AUFBV)", *script.lines, *(f"(assert {w})" for w in wanted)]
        if signed:
            head.append(f"(assert (= {script.names[signed]} {num(signing.WHO[0])}))")
        text = "\n".join(head)
        for _ in range(self.rounds):
            said = self.tell(text + "\n(check-sat)")
            if said is None or "unknown" in said or "error" in said:
                self.late += 1
                if said and "error" in said:
                    raise ValueError(said[:2000])
                return None
            if "unsat" in said:
                return False
            asked = [*script.inputs, *script.opaque, *script.selected, *(a for e in script.selected for a in e.args[1:] if isinstance(a, terms.E))]
            values = {}
            if asked:
                got = self.tell("(get-value (" + " ".join(script.names[e] for e in asked) + "))")
                if got is None:
                    return None
                found = [int(a, 16) if a else int(b, 2) for a, b in VALUE.findall(got)]
                if len(found) != len(asked):
                    raise ValueError(got[:2000])
                values = dict(zip(asked, found))
            model = Model({e.args[0]: values[e] for e in script.inputs})
            for e in script.selected:
                # Keys of keys come first.
                model.state.setdefault((e.args[0], model(e.args[1])), values[e])
            if all(model(c) for c in conditions):
                return model
            # What each hash of these inputs really is.
            more = []
            for e in script.opaque:
                words = [model(a) for a in e.args[1:]]
                if signed:
                    # What was signed may not change any more once it is.
                    is_ = real(e.op, e.args[0], words) % (1 << e.width)
                    if e is signed:
                        words = [words[0], *signing.sign(signing.KEYS[0], words[0])]
                        is_ = signing.WHO[0]
                    elif e.op == "recover":
                        continue
                    more += [f"(assert (= {script.ref(a)} {num(w)}))" for a, w in zip(e.args[1:], words)] + [f"(assert (= {script.names[e]} {num(is_)}))"]
                    continue
                if real(e.op, e.args[0], words) != values[e]:
                    same = " ".join(f"(= {script.ref(a)} {num(w)})" for a, w in zip(e.args[1:], words))
                    more.append(f"(assert (=> (and true {same}) (= {script.names[e]} {num(real(e.op, e.args[0], words) % (1 << e.width))})))")
            if not more:
                return None
            text = "\n".join(more)
        return None


assert OPAQUE
