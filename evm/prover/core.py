# SPDX-License-Identifier: Apache-2.0
"""Compile the Solidity version and check proofs with AnTT and its two kernels."""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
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
CPUS, MEMORY = os.cpu_count() or 2, os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >> 30
# By itself AnTT uses all processors, and lets what each thread works on take 8 GiB. Large proofs need that, and a computer with
# 64 GiB then runs out of memory. So all that runs on this computer shares these threads, one for each 16 GiB.
THREADS = max(1, min(CPUS // 2, round(MEMORY / 16)))
# How many searches for a proof run at the same time. Each takes one thread and up to about 2 GiB.
JOBS = max(1, min(CPUS // 2, MEMORY // 4))


@contextmanager
def threads(most=THREADS):
    """Wait for a thread, and take up to so many. The system frees them when this process ends, however it does."""
    folder = Path(tempfile.gettempdir()) / f"perch-threads-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    held = []
    try:
        while not held:
            for i in range(THREADS):
                file = open(folder / str(i), "w")
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    held.append(file)
                except BlockingIOError:
                    file.close()
                if len(held) == most:
                    break
            if not held:
                time.sleep(0.05)
        yield len(held)
    finally:
        for file in held:
            file.close()


def antt(command, *args, most=THREADS, small=False, check=False, **how):
    """Run a command of AnTT that checks whole modules, with the threads that are free. One that is likely small needn't wait for
    them: it may take 1 GiB for each of two threads, and only if that is too little it runs again like the others."""

    def run(threads, *limit):
        return subprocess.run([TOOLS / "antt", command, "-j", str(threads), *limit, *args], capture_output=True, text=True, **how)

    p = run(2, "--memory-limit", "1GiB") if small else None
    if p is None or p.returncode and "ResourceLimit" in p.stdout + p.stderr:
        with threads(most) as n:
            p = run(n)
    if check:
        p.check_returncode()
    return p


SOLC = "0.8.30"


def find_solc():
    """The compiler in $SOLC, one that svm or Foundry installed, or the one on the path. If there is none, Foundry gets it."""
    for fetched in (False, True):
        if fetched:
            fetch_solc()
        names = [os.environ.get("SOLC")]
        for home in (".svm", ".local/share/svm", "Library/Application Support/svm"):
            names.append(Path.home() / home / SOLC / f"solc-{SOLC}")
        for name in (*names, shutil.which("solc")):
            if name and Path(name).is_file():
                p = subprocess.run([name, "--version"], capture_output=True, text=True, check=True)
                if f"Version: {SOLC}+" in p.stdout:
                    return str(name)
    raise SystemExit(f"solc {SOLC} not found. Install it or name it in SOLC.")


def fetch_solc():
    """Foundry installs a compiler that a project asks for."""
    if not shutil.which("forge"):
        return
    print(f"Foundry gets solc {SOLC}", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "src").mkdir()
        (Path(folder) / "foundry.toml").write_text(f'[profile.default]\nsrc = "src"\nsolc = "{SOLC}"\n')
        (Path(folder) / "src/Empty.sol").write_text("// SPDX-License-Identifier: Apache-2.0\npragma solidity ^0.8.0;\ncontract Empty {}\n")
        p = subprocess.run(["forge", "build"], cwd=folder, capture_output=True, text=True)
        if p.returncode:
            print((p.stdout + p.stderr)[-1000:], file=sys.stderr)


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
    log = antt("check", "--no-cache", "src", cwd=out)
    (out / "check.log").write_text(log.stdout + log.stderr)
    if log.returncode:
        raise ValueError(log.stdout + log.stderr)
    core = antt("print", "--standalone", "--no-cache", "src/Lib.antt", cwd=out, check=True).stdout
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


def deep(main):
    """Run a script whose terms are deep, and end it. `main` says whether something went wrong.

    Python ends a thread without a word at `sys.exit`, so what that says is passed on."""
    came = []

    def run():
        try:
            came.append(main())
        except SystemExit as e:
            came.append(e.code)

    sys.setrecursionlimit(10**6)
    threading.stack_size(512 << 20)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    # After an exception, or a `main` that says nothing, it isn't known that all is well.
    sys.exit(came[0] if came and came[0] is not None else True)
