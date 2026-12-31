# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in the model of the vault. The proof about storage must refuse each.

`storage` in mistakes.json names the theorem that has to fail.
"""

import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import export
from prove import CRATE, crate_files

out = Path(sys.argv[1]).resolve()
SOURCE = (out / "src/Lib.antt").read_text()
CASES = [c for c in json.loads((CRATE / "mistakes.json").read_text()) if "storage" in c]


def refused(case):
    text = (CRATE / case["file"]).read_text()
    assert text.count(case["old"]) == 1, case["name"]
    files = crate_files({case["file"]: text.replace(case["old"], case["new"])})
    with tempfile.TemporaryDirectory() as tmp:
        try:
            export(Path(tmp) / "out", SOURCE, files)
        except ValueError as e:
            found = re.search(r"Mismatch: in `([\w-]+)`", str(e))
            return bool(found) and found[1] == case["storage"]
    return False


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(refused, CASES))
    for case, ok in zip(CASES, results):
        print("refused " if ok else "ACCEPTED", case["name"])
    sys.exit(not all(results))
