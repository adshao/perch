# SPDX-License-Identifier: Apache-2.0
"""Which Perch this is, and which compiler of Rattle's it goes with.

A project names the version that it was written for, since proofs are about bytecode. Versions with the same first two
numbers compile the same source to the same bytes. `bytes.py` sees to that, and VERSIONS.md says what each one changed.
"""

import hashlib
import re
from pathlib import Path

VERSION = "0.1.0"
SERIES = VERSION.rpartition(".")[0]
UPSTREAM = Path(__file__).resolve().parents[2] / "upstream"
# `evm/export/image.sh` gives the image this label.
LABEL = "org.getperch.rattle"


def rattle():
    """The commit of Rattle's that the compiler comes from, and Git's hash of the changes to it."""
    commit = re.search(r"^commit=([0-9a-f]{40})$", (UPSTREAM / "fetch.sh").read_text(), re.M)[1]
    patch = (UPSTREAM / "perch.patch").read_bytes()
    return f"{commit} {hashlib.sha1(b'blob %d\0' % len(patch) + patch).hexdigest()}"


def refusal(wanted):
    """Why a project that names this version can't be built, or None."""
    if not isinstance(wanted, str) or not re.fullmatch(r"\d+\.\d+", wanted):
        return f'`perch` has to be the first two numbers of a version, such as perch = "{SERIES}"'
    if wanted != SERIES:
        return (
            f"this project is for Perch {wanted}, and this is {VERSION}. Use that version, or write"
            f' perch = "{SERIES}" and prove the contract again: its bytecode may change'
        )
    return None


if __name__ == "__main__":
    print(rattle())
