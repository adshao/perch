# SPDX-License-Identifier: Apache-2.0
"""See that this version still compiles the same source to the same bytes, which every proof relies on.

`bytes.json` has the hashes of what the projects here became. If a change of the compiler or of its library is meant to
change them, raise the second number of the version in `version.py`, say what changed in VERSIONS.md, and run this with
--update. A change of a project's own source needs only --update.
"""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import version

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROJECTS = ["evm/token", "evm/tool/test", "evm/tool/lists", "examples/safe"]
RECORD = HERE / "bytes.json"


def built(name):
    """The source's hash, and that of each contract's creation code, which has the rest in it."""
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "project"
        shutil.copytree(ROOT / name, copy, ignore=shutil.ignore_patterns("out", "cache"))
        p = subprocess.run([sys.executable, HERE / "perch.py", "build", copy], capture_output=True, text=True)
        if p.returncode:
            sys.exit(f"{name}: {p.stderr}")
        made = {path.stem: json.loads(path.read_text()) for path in sorted((copy / "out").glob("*.json"))}
        # What the project's author wrote. The files that the tool makes may change without changing the bytes.
        source = hashlib.sha256()
        files = [p for p in (ROOT / name).rglob("*") if p.suffix in (".rt", ".toml", ".sol")]
        for path in sorted(files):
            place = path.relative_to(ROOT / name)
            ours = place.parts[0] in ("src", "interface") or place.name == "perch.toml"
            if ours and not (path.suffix == ".rt" and path.read_text().startswith("//! Made by perch")):
                source.update(f"{place.as_posix()}\n".encode() + path.read_bytes())
    code = {k: hashlib.sha256(v["bytecode"]["object"].encode()).hexdigest() for k, v in made.items()}
    return {"source": source.hexdigest(), "code": code}


def main():
    with ThreadPoolExecutor(4) as pool:
        found = {"series": version.SERIES, "projects": dict(zip(PROJECTS, pool.map(built, PROJECTS), strict=True))}
    old = json.loads(RECORD.read_text()) if RECORD.is_file() else {"series": None, "projects": {}}
    changed = [
        name
        for name, now in found["projects"].items()
        if (was := old["projects"].get(name)) and was["source"] == now["source"] and was["code"] != now["code"]
    ]
    if changed and old["series"] == version.SERIES:
        sys.exit(f"{', '.join(changed)}: other bytes from the same source, so {version.SERIES} has to become another version")
    if "--update" in sys.argv[1:]:
        RECORD.write_text(json.dumps(found, indent=1) + "\n")
        print(f"wrote {RECORD.name}")
    elif found != old:
        sys.exit("a project's source or the version changed: run this with --update")
    else:
        print(f"the same bytes as every {version.SERIES}")


if __name__ == "__main__":
    main()
