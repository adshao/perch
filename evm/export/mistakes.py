# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in a prepared copy of the crate. Its contracts must refuse each."""

import json
import subprocess
import sys
from pathlib import Path

name = sys.argv[1]
crate = Path(name)
trial = ["bazel", "--host_jvm_args=-Xmx1600m", "run", "--jobs=2", f"//{name}:{name}.dev"]


def attempt():
    p = subprocess.run(trial, capture_output=True, text=True, timeout=300)
    return p.returncode, p.stdout + p.stderr


def refused(case):
    path = crate / case["file"]
    good = path.read_text()
    assert good.count(case["old"]) == 1, case["name"]
    try:
        path.write_text(good.replace(case["old"], case["new"]))
        code, log = attempt()
    finally:
        path.write_text(good)
    # Rattle may refuse the mistake elsewhere too, but the file named has to notice.
    return code != 0 and f"--> {name}/{case['contracts']}:" in log


code, log = attempt()
if code or "passes its trial" not in log:
    sys.exit(log[-2000:])
bad = 0
for case in json.loads((crate / "mistakes.json").read_text()):
    ok = refused(case)
    bad += not ok
    print("refused " if ok else "ACCEPTED", case["name"], flush=True)
sys.exit(bool(bad))
