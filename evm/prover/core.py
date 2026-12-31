# SPDX-License-Identifier: Apache-2.0
"""Compile the Solidity version and check proofs with AnTT and its two kernels."""

import json
import os
import re
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

from symbolic import le

SHARED = Path(__file__).resolve().parent
ROOT = SHARED.parents[1]


def find_tools():
    """Where AnTT is: the folder in $ANTT, or the one that `make tools` makes, or a build for work on AnTT itself, which is
    slower. All of them do the same steps."""
    if "ANTT" in os.environ:
        return Path(os.environ["ANTT"]).resolve()
    release, debug = ROOT / "antt/target/release", ROOT / "antt/target/debug"
    both = all((release / name).is_file() for name in ("antt", "antt-core"))
    return release if both or not debug.is_dir() else debug


TOOLS = find_tools()
SOLC = "0.8.30"


def find_solc():
    """The compiler in $SOLC, one that svm or Foundry installed, or the one on the path."""
    names = [os.environ.get("SOLC")]
    for home in (".svm", ".local/share/svm", "Library/Application Support/svm"):
        names.append(Path.home() / home / SOLC / f"solc-{SOLC}")
    for name in (*names, shutil.which("solc")):
        if name and Path(name).is_file():
            p = subprocess.run([name, "--version"], capture_output=True, text=True, check=True)
            if f"Version: {SOLC}+" in p.stdout:
                return str(name)
    raise SystemExit(f"solc {SOLC} not found. Install it or name it in SOLC.")


def solc(source):
    """The runtime that solc makes from a file with one contract."""
    out = subprocess.run(
        [find_solc(), "--optimize", "--bin-runtime", "--no-cbor-metadata", source],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (code,) = re.findall(r"(?m)^[0-9a-f]{100,}$", out)
    return bytes.fromhex(code)


def forge(folder, *args):
    """Run the Foundry tests in a folder, with the settings that `solc` uses."""
    (folder / "foundry.toml").write_text(f"""[profile.default]
test = "."
solc = "{find_solc()}"
optimizer = true
optimizer_runs = 200
bytecode_hash = "none"
cbor_metadata = false
[profile.default.fuzz]
runs = 4096
seed = "0x1234"
""")
    p = subprocess.run(
        ["forge", "test", "--offline", *args], cwd=folder, capture_output=True, text=True
    )
    (folder / "forge.log").write_text(p.stdout + p.stderr)
    return p


def strip(core):
    """Drop the built-in items, which antt-core supplies itself."""
    items = re.split(r"\n\n+", core.strip())
    return "\n\n".join(i for i in items if not re.match(r'(?:[a-z]+ )*"Prim\.', i)) + "\n"


def export(out, source, modules=None):
    """Check a source, with further files of its library, and print its core terms."""
    (out / "src").mkdir(parents=True)
    lib = ROOT / "antt/lib"
    project = {
        "name": "vault",
        "mounts": {"std": str(lib), "native": str(lib / "native")},
        "native-extensions": ["nat"],
    }
    (out / "antt-project.json").write_text(json.dumps(project))
    for name, text in (modules or {}).items():
        (out / f"src/{name}.antt").write_text(text)
    (out / "src/Lib.antt").write_text(source)
    log = subprocess.run(
        [TOOLS / "antt", "check", "--no-cache", "src"], cwd=out, capture_output=True, text=True
    )
    (out / "check.log").write_text(log.stdout + log.stderr)
    if log.returncode:
        raise ValueError(log.stdout + log.stderr)
    core = subprocess.run(
        [TOOLS / "antt", "print", "--standalone", "--no-cache", "src/Lib.antt"],
        cwd=out,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    (out / "vault.core.antt").write_text(strip(core))


def kernel(name, path, steps=50_000_000):
    """Run one kernel, or both, on a core file. `steps` is how much it may do for one declaration."""
    return subprocess.run(
        [TOOLS / "antt-core", "--kernel", name, "--allow-native-ext", "nat", "--step-limit", str(steps), path],
        capture_output=True,
        text=True,
    )


def bind(core, constants, theorems):
    """Compare the kernel's own input with the files on disk."""
    for name, data in constants.items():
        if core.count(f'"vault.{name}" = \\nat {le(data)}\n') != 1:
            raise ValueError(f"{name} is not bound")
    for name in theorems:
        if core.count(f'sealed "vault.{name}" :') != 1:
            raise ValueError(f"missing theorem {name}")


def finish(out, source, codes, constants, theorems, paths, modules=None):
    """Check a proof with both kernels, then save the runtimes next to it."""
    export(out, source, modules)
    path = out / "vault.core.antt"
    bind(path.read_text(), constants, theorems)
    p = kernel("both", path)
    log = p.stdout + p.stderr
    if p.returncode or not {"kernel: new", "kernel: proved", "passed"} <= set(log.splitlines()):
        raise ValueError(log[-2000:])
    report = {}
    for label, code in codes.items():
        (out / f"{label}.bin").write_bytes(code)
        report[label] = dict(sha256=sha256(code).hexdigest(), size=len(code), paths=paths[label])
    report["theorems"] = theorems
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(log, end="")
    print("runtimes", ", ".join(f"{k} {len(v)} bytes" for k, v in codes.items()))
