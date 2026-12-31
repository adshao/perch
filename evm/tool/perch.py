#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Perch: write a contract in Rattle, and get what Solidity's tools deploy and call.

  perch new FOLDER      start a project
  perch build [FOLDER]  write its bindings, compile it, and write out/NAME.json;
                         with --certify, prove what its bytecode does, block by block
  perch explain [FOLDER]  do that, and write what any call does to out/tree.txt
  perch link FOLDER PART=ADDRESS...  write out/NAME.linked.json, which knows where the contract's parts are
  perch prove [FOLDER]  do that, and check the proofs in proofs/ about this bytecode;
                         with --of FILE, check them for the bytecode in that file, whatever compiler made it
  perch writers ARTIFACT WORD  name the functions of any contract that may change this word of storage, and prove that no
                         other call does; the artifact is what Foundry or Hardhat writes
  perch rules ARTIFACT  say of any contract who can send its ether, make others act, run the code of others, destroy it or
                         change who is let, and which books add up, and prove that no other call does or breaks them

A project has perch.toml, an interface in Solidity, and src/contract.rt.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tomllib

HERE = Path(__file__).resolve().parent
COMPILER = HERE.parent / "compiler"
sys.path[:0] = [str(HERE), str(COMPILER), str(HERE.parent / "prover"), str(HERE.parent / "lifter")]

import bind  # noqa: E402
import certify  # noqa: E402
import explain  # noqa: E402
import keccak  # noqa: E402
import lift  # noqa: E402
import records  # noqa: E402
import rules  # noqa: E402
import version  # noqa: E402
import writers  # noqa: E402

import build  # noqa: E402
import primitives  # noqa: E402

KNOWN = {"perch", "name", "interface", "contract", "constructor", "calls", "texts", "reasons", "remappings", "creates"}
KNOWN |= {"loose", "parts", "kept"}


MADE = "PerchConstructor"


class Failure(Exception):
    """Something that the project's author has to change."""


def foundry_solc():
    """The newest compiler that Foundry has downloaded."""
    found = [
        p
        for d in (".svm", "Library/Application Support/svm", ".local/share/svm")
        for p in Path.home().glob(f"{d}/*/solc-*")
    ]
    found = [p for p in found if re.fullmatch(r"solc-\d+\.\d+\.\d+", p.name)]
    return max(found, key=lambda p: [int(n) for n in p.name[5:].split(".")], default=None)


def solidity(project, config):
    """The ABI of each interface in the project's Solidity files, by name."""
    files = config["interface"]
    files = [project / f for f in ([files] if isinstance(files, str) else files)]
    for f in files:
        if not f.is_file():
            raise Failure(f"no file {f}")
    solc = os.environ.get("SOLC") or shutil.which("solc") or foundry_solc()
    if not solc:
        raise Failure("no solc, which reads the interface: install it, or name it in SOLC")
    remappings = [m.split("=", 1) for m in config.get("remappings", [])]
    remappings = [f"{name}={(project / path).resolve()}" for name, path in remappings]
    allowed = ",".join([str(project), *(m.split("=", 1)[1] for m in remappings)])
    # An interface can't have a constructor, so solc reads it in a contract of its own.
    extra = "".join(f'import "{f.resolve()}";\n' for f in files)
    extra += f"contract {MADE} {{ constructor{config.get('constructor', '()')} {{}} }}"
    command = [solc, *remappings, "--combined-json", "abi", "--allow-paths", allowed, *map(str, files), "-"]
    result = subprocess.run(command, capture_output=True, text=True, input=extra)
    if result.returncode:
        raise Failure(result.stderr.strip())
    found = {}
    for name, item in json.loads(result.stdout)["contracts"].items():
        abi = item["abi"]
        found[name.rsplit(":", 1)[1]] = json.loads(abi) if isinstance(abi, str) else abi
    return found


def read(project):
    path = project / "perch.toml"
    if not path.is_file():
        raise Failure(f"no perch.toml in {project}")
    try:
        config = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise Failure(f"{path}: {e}") from e
    if unknown := set(config) - KNOWN:
        raise Failure(f"{path}: unknown keys: {', '.join(sorted(unknown))}")
    if "perch" not in config:
        raise Failure(f'{path}: `perch` is missing, the version that the project is for: perch = "{version.SERIES}"')
    if reason := version.refusal(config["perch"]):
        raise Failure(f"{path}: {reason}")
    for key in ("name", "interface", "contract"):
        if key not in config:
            raise Failure(f"{path}: `{key}` is missing")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", config["name"]):
        raise Failure(f"{path}: `name` has to be lowercase letters, digits and _")
    return config


def write(path, text):
    """Leave a file that is right already alone."""
    if not path.is_file() or path.read_text() != text:
        path.write_text(text)


def embedded(project, config):
    """The creation code of each contract that this one can create, and where it is."""
    data, codes = b"", []
    for name, folder in sorted(config.get("creates", {}).items()):
        folder = (project / folder).resolve()
        path = folder / "out" / f"{read(folder)['contract']}.json"
        if not path.is_file():
            raise Failure(f"{project.name} creates {name}: build {folder} first")
        code = bytes.fromhex(json.loads(path.read_text())["bytecode"]["object"][2:])
        codes.append((name, len(data), len(code)))
        data += code
    return data, codes


def bindings(project, config, codes):
    """Write the module for the contract's interface, and one for each other contract that it calls."""
    found = solidity(project, config)
    for name in (config["contract"], *config.get("calls", [])):
        if name not in found:
            raise Failure(f"no interface {name} in {config['interface']}: there are {', '.join(sorted(found))}")
    abi = [i for i in found[config["contract"]] if i["type"] != "constructor"]
    split = list(config.get("parts", {}).items())
    functions = [i["name"] for i in abi if i["type"] == "function"]
    named = [n for _, names in split for n in names]
    if wrong := {n for n in named if n not in functions or named.count(n) > 1}:
        raise Failure(f"`parts` has to name functions of {config['contract']}, each once: {', '.join(sorted(wrong))}")
    loose = config.get("loose", False)
    own = bind.Binding(config["contract"], [i for i in found[MADE] if i["type"] == "constructor"] + abi, loose)
    write(project / "src/abi.rt", own.module(True, *(sorted(config.get(k, {}).items()) for k in ("texts", "reasons")), codes, split=split, kept=config.get("kept", 0)))
    for name in config.get("calls", []):
        write(project / f"src/{bind.snake(name)}.rt", bind.Binding(name, found[name], loose).module(False, shared=own.structs.items()))
    return own.abi


def find_compiler():
    """Say what to do if the container with Rattle's compiler doesn't run, or has another version of it. Give the version
    that the container says it has. One that wasn't made by `make image` says nothing, and gives None."""
    box = os.environ.get("RATTLE_CONTAINER", "perch")
    hint = "To build Rattle's compiler: make image. If you have it in another container, name that in RATTLE_CONTAINER"
    form = f'{{{{.State.Running}}}} {{{{index .Config.Labels "{version.LABEL}"}}}}'
    try:
        found = subprocess.run(["docker", "inspect", "-f", form, box], capture_output=True, text=True)
    except FileNotFoundError as e:
        raise Failure(f"no docker, which runs Rattle's compiler. {hint}") from e
    if found.returncode:
        raise Failure(f"no container named {box}, or Docker isn't running. {hint}")
    running, _, has = found.stdout.strip().partition(" ")
    if has and has != version.rattle():
        raise Failure(f"the container {box} has Rattle's compiler from another version of Perch. {hint}")
    if running != "true":
        raise Failure(f"the container {box} is stopped. To start it: docker start {box}")
    return has or None


def origin(project, better, rattle):
    """What an artifact says of how it was made, so that anybody can make it again. `rattle` is the commit and the hash of
    the changes, or None if the container didn't say."""
    files = [project / "perch.toml", *sorted((project / "src").rglob("*.rt"))]
    source = hashlib.sha256()
    for path in files:
        data = path.read_bytes()
        source.update(f"{path.relative_to(project).as_posix()} {len(data)}\n".encode() + data)
    return {"version": version.VERSION, "rattle": rattle, "plain": not better, "source": "0x" + source.hexdigest()}


def no_contracts(project):
    """Rattle's own contracts would look as if they were proved, but nothing here checks them. So refuse them."""
    for path in sorted((project / "src").rglob("*.rt")):
        # Without comments and strings, but with the same lines.
        text = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', lambda m: "\n" * m[0].count("\n"), path.read_text(), flags=re.S)
        if found := re.search(r"\b(requires|ensures|invariant)\b", text):
            line = text[: found.start()].count("\n") + 1
            raise Failure(f"{path.relative_to(project)}:{line}: `{found[0]}` isn't checked by Perch. Write the rule in proofs/src, where it is proved of the bytecode")


def compile_project(project, better=True, certified=False):
    config = read(project)
    no_contracts(project)
    data, codes = embedded(project, config)
    abi = bindings(project, config, codes)
    name = config["name"]
    with tempfile.TemporaryDirectory() as work:
        crates = ["evm", f"{name}={project}"]
        rattle = find_compiler()
        result = subprocess.run(["bash", COMPILER / "mir.sh", work, *crates], capture_output=True, text=True)
        if result.returncode:
            said = re.sub(rf"/tmp/mir\.\w+/src-{name}/", "", result.stdout + result.stderr)
            raise Failure(re.sub(r"/tmp/mir\.\w+/src-evm/", "evm/library/", said).removeprefix("error: ").strip())
        crates = [records.crate((Path(work) / f"{c}.rtm").read_bytes()) for c in ("core", "evm", name)]
    try:
        emitter = build.emitter_for(crates, f"{name}::abi::main", better, embedded=data)
        runtime = emitter.run()
        creation = build.compile_entry(crates, f"{name}::abi::create", better, runtime)[1]
        parts = {}
        for part in config.get("parts", {}):
            made = build.emitter_for(crates, f"{name}::abi::part_{part}", better, kept=config.get("kept", 0))
            code = made.run()
            parts[part] = made, code, build.compile_entry(crates, f"{name}::abi::create_part", better, code)[1]
    except ValueError as e:
        raise Failure(f"the compiler for the EVM can't do this yet: {e}") from e
    out = project / "out"
    out.mkdir(exist_ok=True)
    made = origin(project, better, rattle)
    save(out / f"{config['contract']}.json", abi, creation, runtime, parts, made)
    # A part keeps its own address after its code.
    for part, (_, code, creation) in parts.items():
        save(out / f"{config['contract']}{camel(part)}.json", [], creation, code, {}, made, 32)
    if certified:
        certify_code(emitter, runtime, out)
        for part, (made, code, _) in parts.items():
            (out / part).mkdir(exist_ok=True)
            certify_code(made, code, out / part)
    return abi


SOURCE = "src/contract.rt"


def camel(name):
    return "".join(word.capitalize() for word in name.split("_"))


def linkable(code, parts):
    """The code as Solidity's tools want it before they put in the addresses of its parts."""
    text, places = code.hex(), {}
    for number, part in enumerate(parts):
        mark = primitives.mark(number).to_bytes(20, "big")
        starts = [i for i in range(len(code)) if code.startswith(mark, i)]
        if not starts:
            raise Failure(f"the code of the contract never uses its part `{part}`")
        places[camel(part)] = [{"start": i, "length": 20} for i in starts]
        shown = keccak.keccak(f"{SOURCE}:{camel(part)}".encode()).hex()[:34]
        text = text.replace(mark.hex(), f"__${shown}$__")
    return {"object": "0x" + text, "linkReferences": {SOURCE: places} if places else {}}


def save(path, abi, creation, runtime, parts, made, more=0):
    size = len(runtime) + more
    if size > 24576:
        print(f"warning: {size} bytes are too many for Ethereum, which allows 24576", file=sys.stderr)
    artifact = {"abi": abi, "bytecode": linkable(creation, parts), "deployedBytecode": linkable(runtime, parts)}
    artifact["perch"] = made
    path.write_text(json.dumps(artifact, indent=1))
    print(f"{path.stem}: {size} bytes, in {path}")


def link(project, given):
    """Put the addresses of a contract's parts into its code."""
    path = project / "out" / f"{read(project)['contract']}.json"
    if not path.is_file():
        raise Failure(f"no {path}: build it first")
    artifact = json.loads(path.read_text())
    addresses = {}
    for item in given:
        part, _, address = item.partition("=")
        if not re.fullmatch(r"0x[0-9a-fA-F]{40}", address):
            raise Failure(f"{item} isn't PART=ADDRESS")
        addresses[camel(part)] = address[2:].lower()
    for code in (artifact["bytecode"], artifact["deployedBytecode"]):
        places = code["linkReferences"].get(SOURCE, {})
        if set(places) != set(addresses):
            raise Failure(f"the parts are {', '.join(places) or 'none'}")
        text = code["object"]
        for part, found in places.items():
            for at in found:
                i = 2 + 2 * at["start"]
                text = text[:i] + addresses[part] + text[i + 40 :]
        code.update(object=text, linkReferences={})
    path.with_suffix(".linked.json").write_text(json.dumps(artifact, indent=1))
    print(f"The contract with these parts is in {path.with_suffix('.linked.json')}")


def certify_code(emitter, runtime, out):
    """Have AnTT prove which program without a stack the bytecode is, and write that program."""
    if not (certify.TOOLS / "antt-core").is_file():
        raise Failure("AnTT isn't built: run `make tools` first")
    blocks = lift.lifted(emitter, runtime)
    (out / "program.txt").write_text("\n\n".join(map(lift.show, blocks)) + "\n")
    try:
        certify.certify(runtime, blocks, out / "certificate")
    except ValueError as e:
        raise Failure(f"AnTT refuses the certificate: {e}") from e
    print(f"Both kernels agree that the bytecode does what {out / 'program.txt'} says")


def write_tree(out, abi):
    """Write what the contract does with any call."""
    functions = {}
    for item in abi:
        if item["type"] == "function":
            text = item["name"] + bind.signature({"type": "tuple", "components": item["inputs"]})
            functions[int.from_bytes(keccak.keccak(text.encode())[:4])] = text
    try:
        text = explain.explain(out / "certificate", functions)
    except ValueError as e:
        raise Failure(f"AnTT can't tell what the contract does: {e}") from e
    (out / "tree.txt").write_text(text)
    missing = text.count("NOT KNOWN")
    print(f"What any call does is in {out / 'tree.txt'}" + (f", but for {missing} cases" if missing else ""))


def prove(project):
    """Check the project's own proofs about the bytecode that was just made."""
    if not (project / "proofs/src").is_dir():
        raise Failure(f"no proofs in {project / 'proofs/src'}")
    try:
        modules = certify.prove(project / "proofs", project / "out")
    except ValueError as e:
        raise Failure(f"the proofs don't hold for this bytecode: {e}") from e
    print(f"Both kernels accept {', '.join(modules)}")


def given(project, path):
    """Check that the project's proofs also hold for the deployed bytecode in this file, whatever compiler made it."""
    if not (project / "proofs/src").is_dir():
        raise Failure(f"no proofs in {project / 'proofs/src'}")
    try:
        runtime = bytes.fromhex(path.read_text().strip().removeprefix("0x"))
    except (OSError, ValueError) as e:
        raise Failure(f"no bytecode in {path}: {e}") from e
    out = project / "out/given"
    try:
        certify.certify(runtime, None, out / "certificate")
        print(f"Both kernels agree on what the {len(runtime):,} bytes in {path} do")
        modules = certify.prove(project / "proofs", out, "other")
    except ValueError as e:
        raise Failure(f"the proofs don't hold for this bytecode: {e}") from e
    print(f"Both kernels accept {', '.join(modules)} for them")


def new(folder):
    if folder.exists():
        raise Failure(f"{folder} is there already")
    name = re.sub(r"[^a-z0-9]+", "_", folder.name.lower()).strip("_")
    if not re.match(r"[a-z]", name):
        raise Failure(f"no crate can have the name of {folder.name}")
    shutil.copytree(HERE / "template", folder)
    for path in folder.rglob("*"):
        if path.is_file():
            path.write_text(path.read_text().replace("PROJECT", name).replace("SERIES", version.SERIES))
    print(f"Made {folder}. Its contract is in src/contract.rt. Compile it with: perch build {folder}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"perch {version.VERSION}, with Rattle {version.rattle()}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new").add_argument("folder", type=Path)
    for name in ("build", "explain", "prove"):
        command = commands.add_parser(name)
        command.add_argument("folder", type=Path, nargs="?", default=Path("."))
        command.add_argument("--plain", action="store_true", help="skip every improvement of the code")
        if name == "prove":
            command.add_argument("--of", type=Path, metavar="FILE", help="prove the same of the bytecode in this file, in hex")
        if name == "build":
            command.add_argument("--certify", action="store_true", help="prove what the bytecode does, block by block")
    command = commands.add_parser("link")
    command.add_argument("folder", type=Path)
    command.add_argument("parts", nargs="+", metavar="PART=ADDRESS")
    writers.options(commands.add_parser("writers"))
    rules.options(commands.add_parser("rules"))
    a = parser.parse_args()
    if a.command == "writers":
        try:
            return writers.writers(a)
        except ValueError as e:
            sys.exit(f"not proved: {e}")
    if a.command == "rules":
        try:
            return rules.rules(a)
        except ValueError as e:
            sys.exit(f"nothing can be said: {e}")
    try:
        if a.command == "new":
            new(a.folder)
        elif a.command == "link":
            link(a.folder.resolve(), a.parts)
        elif a.command == "prove" and a.of:
            given(a.folder.resolve(), a.of)
        else:
            folder = a.folder.resolve()
            certified = a.command != "build" or a.certify
            abi = compile_project(folder, not a.plain, certified)
            if a.command == "explain":
                write_tree(folder / "out", abi)
            if a.command == "prove":
                prove(folder)
    except (Failure, bind.Unsupported) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
