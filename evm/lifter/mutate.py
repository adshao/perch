# SPDX-License-Identifier: Apache-2.0
"""See that AnTT refuses the blocks of a contract if one byte of it is another.

python3 evm/lifter/mutate.py CERTIFICATE [COUNT]
"""

import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "prover"))
sys.set_int_max_str_digits(0)

from core import TOOLS  # noqa: E402


def refused(certificate, change):
    """What AnTT says of the certificate with a changed source."""
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "src").mkdir()
        shutil.copy(certificate / "antt-project.json", work)
        (work / "src/Lib.antt").write_text(change((certificate / "src/Lib.antt").read_text()))
        p = subprocess.run([TOOLS / "antt", "check", "--no-cache", "src"], cwd=work, capture_output=True, text=True)
        return p.returncode == 1 and "in `placed" in p.stdout + p.stderr


def main():
    certificate = Path(sys.argv[1]).resolve()
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    text = (certificate / "src/Lib.antt").read_text()
    size, number = map(int, re.search(r"size = (\d+); bytes = (\d+)", text).groups())
    code = number.to_bytes(size, "big")
    pick = random.Random(1)

    def flip(at, by):
        new = bytearray(code)
        new[at] ^= by
        return lambda s: s.replace(f"bytes = {number}", f"bytes = {int.from_bytes(new, 'big')}")

    changes = [
        (f"byte {at} ^ {by}", flip(at, by))
        for at, by in ((pick.randrange(size), 1 << pick.randrange(8)) for _ in range(count))
    ]
    with ThreadPoolExecutor(6) as pool:
        verdicts = list(pool.map(lambda c: refused(certificate, c[1]), changes))
    missed = [name for (name, _), ok in zip(changes, verdicts, strict=True) if not ok]
    print(json.dumps({"changed": len(changes), "refused": len(changes) - len(missed), "missed": missed}))
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
