# SPDX-License-Identifier: Apache-2.0
"""Write the Rattle module that joins a contract to its Solidity interface.

Nobody has to copy selectors or decode arguments by hand: this gives the dispatch
on the selector, the events and errors, and functions that call other contracts.
"""

import re
from dataclasses import dataclass

from keccak import keccak

RESERVED = set(
    "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut"
    " pub ref return self static struct super trait true type unsafe use where while yield box do final macro logic"
    " requires ensures invariant ghost".split()
)


class Unsupported(ValueError):
    pass


def snake(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)).lower()
    name = name.strip("_") or "value"
    return name + "_" if name in RESERVED else name


@dataclass
class Type:
    """A Solidity type: its name in Rattle, how many words its head has, and whether a tail follows.

    A struct with a part of any length is in the tail, where its own head has `inner` words."""

    kind: str
    rattle: str
    words: int = 1
    bits: int = 256
    parts: tuple = ()
    signed: bool = False
    inner: int = 0

    @property
    def dynamic(self):
        return self.kind in ("string", "words") or self.inner > 0


def signature(item):
    if item["type"].startswith("tuple"):
        return "(" + ",".join(map(signature, item["components"])) + ")" + item["type"][5:]
    return item["type"]


class Binding:
    """One interface."""

    def __init__(self, name, abi, loose=False):
        self.name, self.abi, self.structs, self.loose = name, abi, {}, loose

    def type(self, item):
        name = item["type"]
        if name.endswith("[]"):
            inner = self.type(item | {"type": name[:-2]})
            if inner.kind not in ("uint", "int", "address") and (inner.kind, inner.bits) != ("bytes", 256):
                raise Unsupported(f"{self.name}: lists of {name[:-2]} aren't supported yet")
            return Type("words", "Words", bits=inner.bits, signed=inner.kind == "int")
        if name.endswith("]"):
            raise Unsupported(f"{self.name}: {name} isn't supported yet")
        if name == "address":
            return Type("address", "Address", bits=160)
        if name == "bool":
            return Type("bool", "bool", bits=1)
        if name in ("bytes", "string"):
            return Type("string", "Bytes")
        if name == "tuple":
            return self.struct(item)
        kind, bits = re.fullmatch(r"([a-z]+)(\d+)", name).groups()
        bits = int(bits)
        if kind == "bytes":
            return Type("bytes", "U256", bits=8 * bits)
        size = next((n for n in (32, 64, 128) if bits <= n), 256)
        if kind == "uint":
            return Type("uint", f"u{size}" if size < 256 else "U256", bits=bits)
        if kind == "int":
            return Type("int", f"i{size}" if size < 256 else "I256", bits=bits)
        raise Unsupported(f"{self.name}: {name} isn't supported yet")

    def struct(self, item):
        name = item["internalType"].split()[-1].split(".")[-1]
        parts = tuple((snake(c["name"]), self.type(c)) for c in item["components"])
        self.structs[name] = parts
        words = sum(t.words for _, t in parts)
        if any(t.dynamic for _, t in parts):
            return Type("struct", name, parts=parts, inner=words)
        return Type("struct", name, words=words, parts=parts)

    # Decoding and encoding.

    def decode(self, t, source, start, at):
        """An expression for the value whose head is `at` bytes after the start."""
        here = after(start, at)
        if t.kind == "struct":
            if t.inner:
                fresh = f"start_{here}".replace(" + ", "_")
                inside = f"let {fresh} = abi::inside({source}, {start}, {here}, {t.inner})?;"
                parts = [self.field(name, part, source, fresh, i) for name, part, i in placed(t.parts)]
                return f"{{ {inside} {t.rattle} {{ {', '.join(parts)} }} }}"
            out = []
            for name, part in t.parts:
                out.append(f"{name}: {self.decode(part, source, start, at)}")
                at += 32 * part.words
            return f"{t.rattle} {{ {', '.join(out)} }}"
        if self.loose and t.bits < 256 and t.kind != "words":
            return self.cut(t, f"{source}.word({here})")
        if t.kind in ("address", "bool"):
            return f"abi::{'flag' if t.kind == 'bool' else 'address'}({source}, {here})?"
        if t.kind == "string":
            return f"abi::string({source}, {start}, {here})?"
        if t.kind == "words":
            place = f"{source}, {start}, {here}"
            if self.loose and t.bits < 256:
                return f"abi::words({place}, 256)?.cut({t.bits}, {str(t.signed).lower()})"
            return f"abi::{'signed_' if t.signed else ''}words({place}, {t.bits})?"
        if t.bits == 256:
            return f"I256::of({source}.word({here}))" if t.kind == "int" else f"{source}.word({here})"
        function = {"uint": "unsigned", "int": "signed", "bytes": "leading"}[t.kind]
        out = f"abi::{function}({source}, {here}, {t.bits})?"
        if t.rattle in ("U256", "I256"):
            return out
        return f"{out}.low()" + ("" if t.rattle in ("u128", "i128") else f" as {t.rattle}")

    def field(self, name, part, source, start, at):
        return f"{name}: {self.decode(part, source, start, at)}"

    def cut(self, t, x):
        """The value of a word whose surplus bits don't count, as Solidity took it before 0.8."""
        if t.kind == "address":
            return f"Address::of({x})"
        if t.kind == "bool":
            return f"({x} != U256::ZERO)"
        rest = 256 - t.bits
        if t.kind == "bytes":
            return f"(({x} >> {rest}) << {rest})"
        if t.kind == "int":
            out = f"I256::of({x} << {rest}).right({rest})"
        else:
            out = f"(({x} << {rest}) >> {rest})"
        if t.rattle in ("U256", "I256"):
            return out
        return f"{out}.low()" + ("" if t.rattle in ("u128", "i128") else f" as {t.rattle}")

    def word(self, t, x):
        if t.kind == "address":
            return f"{x}.bits()"
        if t.rattle == "U256":
            return x
        if t.kind == "int":
            return f"{x}.bits()" if t.rattle == "I256" else f"I256::from({x} as i128).bits()"
        return f"U256::from({x} as u128)"

    def flat(self, t, x):
        """The words of a value without tail."""
        if t.kind != "struct":
            return [self.word(t, x)]
        return [w for name, part in t.parts for w in self.flat(part, f"{x}.{name}")]

    def encode(self, values, selector=None):
        """Statements that leave the encoded values in `out`."""
        start = 0 if selector is None else 4
        head = 32 * sum(t.words for t, _ in values)
        size = [str(start + head)]
        for t, x in values:
            size += self.room(t, x)
        out = [f"let mut out = Bytes::new({' + '.join(size)});"]
        if selector is not None:
            out.append(f"out.set_start(0x{selector:08x});")
        at, tail = start, str(start + head)
        dynamic = [x for t, x in values if t.dynamic]
        for t, x in values:
            if not t.dynamic:
                for word in self.flat(t, x):
                    out.append(f"out.set_word({at}, {word});")
                    at += 32
                continue
            if t.inner:
                out += self.nested(t, x, start, at, tail)
                at, tail = at + 32, "tail"
                continue
            call = f"abi::put_{'string' if t.kind == 'string' else 'words'}(&mut out, {start}, {at}, {tail}, &{x});"
            out.append(call if x == dynamic[-1] else f"let tail = {call}")
            at, tail = at + 32, "tail"
        return out

    def room(self, t, x):
        """How many bytes the tail of a value has."""
        if t.kind == "string":
            return [f"32 + abi::padded({x}.len())"]
        if t.kind == "words":
            return [f"32 + {x}.bytes().len()"]
        if t.inner:
            return [str(32 * t.inner), *(r for name, part in t.parts for r in self.room(part, f"{x}.{name}"))]
        return []

    def nested(self, t, x, start, at, tail):
        """Put a struct with parts of any length at the tail, and leave the next tail in `tail`."""
        x = x.removeprefix("&")
        inner = f"inner_{at}".replace(" + ", "_")
        out = [f"let {inner} = {tail};", f"out.set_word({at}, U256::from(({inner} - {start}) as u128));"]
        out.append(f"let tail = {inner} + {32 * t.inner};")
        for name, part, i in placed(t.parts):
            place = after(inner, i)
            if part.inner:
                out += self.nested(part, f"{x}.{name}", inner, place, "tail")
            elif part.dynamic:
                kind = "string" if part.kind == "string" else "words"
                out.append(f"let tail = abi::put_{kind}(&mut out, {inner}, {place}, tail, &{x}.{name});")
            else:
                for word in self.flat(part, f"{x}.{name}"):
                    out.append(f"out.set_word({place}, {word});")
                    i += 32
                    place = after(inner, i)
        return out

    # Parts of the module.

    def names(self, items):
        """A name for each argument."""
        out = []
        for i, item in enumerate(items):
            name = snake(item["name"]) if item["name"] else f"value{i}"
            while name in out or name in ("env", "state", "out", "tail", "to"):
                name += "_"
            out.append(name)
        return out

    def of(self, kind):
        """The entries of a kind, each with its name in Rattle."""
        items = [item for item in self.abi if item["type"] == kind]
        names = [snake(item["name"]) for item in items]
        often = {name for name in names if names.count(name) > 1}
        for i, item in enumerate(items):
            if names[i] in often:
                # Overloaded: the types of the arguments tell them apart.
                types = re.sub(r"[^a-z0-9]+", "_", ",".join(map(signature, item["inputs"])).replace("[]", "s"))
                names[i] = f"{snake(item['name'])}_{types}".strip("_")
        return list(zip(names, items))

    @staticmethod
    def hash(item):
        return keccak(f"{item['name']}({','.join(map(signature, item['inputs']))})".encode())

    def selector(self, item):
        return int.from_bytes(self.hash(item)[:4], "big")

    def results(self, item):
        types = [self.type(o) for o in item["outputs"]]
        if len(types) == 1:
            return types, types[0].rattle
        return types, "(" + ", ".join(t.rattle for t in types) + ")"

    def event(self, name, item):
        names = self.names(item["inputs"])
        values = [(self.type(i), n, i["indexed"]) for i, n in zip(item["inputs"], names)]
        topics = []
        for t, x, indexed in values:
            if indexed:
                if t.kind in ("words", "struct"):
                    raise Unsupported(f"{self.name}: an indexed {t.rattle} isn't supported yet")
                topics.append(f"{x}.hash()" if t.kind == "string" else self.word(t, x))
        if not item.get("anonymous"):
            topics.insert(0, constant(self.hash(item)))
        body = self.encode([(t, x) for t, x, indexed in values if not indexed])
        given = "".join(f", {x}: {'&' if t.dynamic else ''}{t.rattle}" for t, x, _ in values)
        body = [line.replace("&&", "&") for line in body]
        body.append(f"env.log{len(topics)}({', '.join([*topics, '&out'])});")
        return function(f"pub fn {name}(env: &mut Env{given})", body, f"`{item['name']}`")

    def error(self, name, item):
        names = self.names(item["inputs"])
        values = [(self.type(i), n) for i, n in zip(item["inputs"], names)]
        given = ", ".join(f"{x}: {'&' if t.dynamic else ''}{t.rattle}" for t, x in values)
        selector = self.selector(item)
        body = self.encode(values, selector) + ["out"] if values else [f"abi::plain(0x{selector:08x})"]
        return function(f"pub fn {name}({given}) -> Bytes", body, f"`{item['name']}`")

    def arm(self, name, item):
        """How the dispatch runs one of the contract's functions."""
        body = []
        types = [self.type(i) for i in item["inputs"]]
        names = self.names(item["inputs"])
        if types:
            body.append(f"abi::need(env, 4, {sum(t.words for t in types)})?;")
        at = 0
        for t, x in zip(types, names):
            body.append(f"let {x} = {self.decode(t, 'env', 4, at)};")
            at += 32 * t.words
        call = f"crate::contract::{name}({', '.join(['env', 'state', *names])})?"
        types, _ = self.results(item)
        if not types:
            body += [f"{call};", "Ok(Bytes::new(0))"]
        elif len(types) == 1:
            body.append(f"let result = {call};")
            body += self.encode([(types[0], "result")]) + ["Ok(out)"]
        else:
            results = [f"result{i}" for i in range(len(types))]
            body.append(f"let ({', '.join(results)}) = {call};")
            body += self.encode(list(zip(types, results))) + ["Ok(out)"]
        inside = "\n".join("            " + line for line in body)
        return f"        0x{self.selector(item):08x} => {{\n{inside}\n        }}"

    def caller(self, name, item):
        """A function that calls another contract's."""
        types = [self.type(i) for i in item["inputs"]]
        names = self.names(item["inputs"])
        looks = item["stateMutability"] in ("view", "pure")
        pays = item["stateMutability"] == "payable"
        given = "".join(f", {x}: {'&' if t.dynamic else ''}{t.rattle}" for t, x in zip(types, names))
        given = ("" if looks or not pays else ", value: U256") + given
        results, result = self.results(item)
        body = self.encode(list(zip(types, names)), self.selector(item))
        body = [line.replace("&&", "&") for line in body]
        if not results:
            body.append("abi::check_code(env, to)?;")
        call = (
            "env.look(state, to, &out)" if looks else f"env.call(state, to, {'value' if pays else 'U256::ZERO'}, &out)"
        )
        body += [f"if !{call} {{", "    return Err(env.answer());", "}"]
        if results:
            body += ["let answer = env.answer();", f"abi::need(&answer, 0, {sum(t.words for t in results)})?;"]
            at, parts = 0, []
            for t in results:
                parts.append(self.decode(t, "&answer", 0, at).replace("&answer.word", "answer.word"))
                at += 32 * t.words
            body.append(f"Ok({parts[0]})" if len(parts) == 1 else f"Ok(({', '.join(parts)}))")
        else:
            body.append("Ok(())")
        state = "&S" if looks else "&mut S"
        head = f"pub fn {name}<S>(env: &mut Env, state: {state}, to: Address{given}) -> Outcome<{result}>"
        return function(head, body, f"`{item['name']}`")

    def main(self, parts=()):
        paying = [item for _, item in self.of("function") if item["stateMutability"] == "payable"]
        receives = any(item["type"] == "receive" for item in self.abi)
        fallback = next((item for item in self.abi if item["type"] == "fallback"), None)
        otherwise = "crate::contract::fallback(env, state)" if fallback else "Err(abi::silent())"
        if fallback and fallback["stateMutability"] != "payable":
            otherwise = "if env.value() != U256::ZERO { Err(abi::silent()) } else { " + otherwise + " }"
        body = []
        if receives:
            body += [
                "if env.size() == 0 {",
                "    crate::contract::receive(env, state)?;",
                "    return Ok(Bytes::new(0));",
                "}",
            ]
        body += ["if env.size() < 4 {", f"    return {otherwise};", "}", "let selector = env.selector();"]
        # Without a fallback, everything that may not be paid is refused at once.
        free = "".join(f" && selector != 0x{self.selector(item):08x}" for item in paying)
        if fallback:
            known = [item for _, item in self.of("function") if item not in paying]
            free = (
                " && (" + " || ".join(f"selector == 0x{self.selector(i):08x}" for i in known) + ")" if known else None
            )
        if free is not None:
            body += [f"if env.value() != U256::ZERO{free} {{", "    return Err(abi::silent());", "}"]
        body.append("match selector {")
        away = {item["name"]: part for part, names in parts for item in self.functions(names)}
        arms = [self.arm(name, item) for name, item in self.of("function") if item["name"] not in away]
        for part, names in parts:
            keys = " | ".join(f"0x{self.selector(item):08x}" for item in self.functions(names))
            arms.append(f"        {keys} => abi::forward(env, state, parts::{part}()),")
        text = function(
            "pub fn main(env: &mut Env, state: &mut State) -> Outcome<Bytes>",
            body,
            "What the contract does with a call",
        )
        text = text.removesuffix("}\n").rstrip() + "\n" + "\n".join(arms)
        return text + f"\n        _ => {otherwise},\n    }}\n}}\n"

    def functions(self, names):
        return [item for _, item in self.of("function") if item["name"] in names]

    def part_main(self, part, names):
        """The dispatch of one part of the contract."""
        chosen = self.functions(names)
        arms = [self.arm(name, item) for name, item in self.of("function") if item in chosen]
        text = function(
            f"pub fn part_{part}(env: &mut Env, state: &mut State) -> Outcome<Bytes>",
            ["if env.size() < 4 {", "    return Err(abi::silent());", "}", "match env.selector() {"],
            f"What the part `{part}` of the contract does with a call",
        )
        return text.removesuffix("}\n").rstrip() + "\n" + "\n".join(arms) + "\n        _ => Err(abi::silent()),\n    }\n}\n"

    def create(self, kept=None):
        item = next(
            (i for i in self.abi if i["type"] == "constructor"), {"inputs": [], "stateMutability": "nonpayable"}
        )
        types = [self.type(i) for i in item["inputs"]]
        names = self.names(item["inputs"])
        body = []
        if item["stateMutability"] != "payable":
            body += ["if env.value() != U256::ZERO {", "    return Err(abi::silent());", "}"]
        if types:
            body += ["let given = env.trailing();", f"abi::need(&given, 0, {sum(t.words for t in types)})?;"]
        at = 0
        for t, x in zip(types, names):
            body.append(f"let {x} = {self.decode(t, '&given', 0, at).replace('&given.word', 'given.word')};")
            at += 32 * t.words
        body.append(f"crate::contract::create({', '.join(['env', 'state', *names])})")
        if kept is not None:
            # The parts of the contract rely on this.
            body[-1] = f"let kept = {body[-1]}?;"
            body.append(f"if kept.len() != {32 * kept} {{ Err(abi::silent()) }} else {{ Ok(kept) }}")
        head = "pub fn create(env: &mut Env, state: &mut State) -> Outcome<Bytes>"
        return function(head, body, "What happens once, when the contract is put on the chain")

    def module(self, own, texts=(), reasons=(), codes=(), shared=(), split=(), kept=0):
        parts = []
        if own:
            parts += [self.main(split), self.create(kept if split else None)]
            parts += [self.part_main(name, names) for name, names in split]
            if split:
                parts.append(function(CREATE_PART, ["abi::create_part(env)"], "What happens when a part is put on the chain"))
            parts += [self.part("parts", [address_of(name, i) for i, (name, _) in enumerate(split)])]
            parts += [self.part("events", [self.event(n, i) for n, i in self.of("event")])]
            parts += [self.part("errors", [self.error(n, i) for n, i in self.of("error")])]
            parts += [self.part("texts", [text(n, t) for n, t in texts])]
            parts += [self.part("reasons", [reason(n, t) for n, t in reasons])]
            parts += [self.part("codes", [code(*c) for c in codes])]
        else:
            parts += [self.caller(n, i) for n, i in self.of("function")]
        same = [name for name, fields in self.structs.items() if dict(shared).get(name) == fields]
        for name, fields in self.structs.items():
            if name in same:
                continue
            lines = "".join(f"    pub {n}: {t.rattle},\n" for n, t in fields)
            derived = "Drop" if any(t.dynamic for _, t in fields) else "Clone, Copy"
            parts.insert(0, f"#[derive({derived})]\npub struct {name} {{\n{lines}}}\n")
        uses = ["use evm::abi::{self, Outcome, Words};", "use evm::{Address, Bytes, Env, I256, U256};"]
        if own:
            uses.insert(0, "use crate::contract::State;")
        # The contract's own interface has them already.
        uses += [f"pub use crate::abi::{name};" for name in same]
        head = (
            f"//! Made by perch from the interface {self.name}. Changes to this file are lost.\n#![allow(unused)]\n\n"
        )
        return head + "\n".join(uses) + "\n\n" + "\n".join(p for p in parts if p)

    def part(self, name, functions):
        if not functions:
            return ""
        inside = "use super::*;\n\n" + "\n".join(functions)
        inside = "\n".join("    " + line if line else line for line in inside.rstrip().split("\n"))
        return f"pub mod {name} {{\n{inside}\n}}\n"


CREATE_PART = "pub fn create_part(env: &mut Env, state: &mut State) -> Outcome<Bytes>"


def after(start, at):
    """The sum of a number or name and a number."""
    return start + at if isinstance(start, int) else f"{start} + {at}" if at else start


def placed(parts):
    """The parts of a struct, each with how far after the struct's start it is."""
    at = 0
    for name, part in parts:
        yield name, part, at
        at += 32 * part.words


def address_of(part, number):
    """A function that gives the address of a part of the contract."""
    return function(f"pub fn {part}() -> Address", [f"abi::part_address::<{number}>()"], f"Where `{part}` is")


def constant(data):
    high, low = (int.from_bytes(data[i : i + 16], "big") for i in (0, 16))
    return f"U256::new(0x{high:x}, 0x{low:x})"


def text(name, value):
    """A function that gives a fixed string."""
    data = value.encode()
    body = [f"let mut out = Bytes::new({len(data)});"]
    # A string's room is a number of whole words, but `set_word` may not write after its end.
    if data:
        body[0] = f"let mut out = Bytes::new({len(data)});"
    for at in range(0, len(data), 32):
        body.append(f"out.set_last({at}, {constant(data[at : at + 32].ljust(32, bytes(1)))});")
    return function(f"pub fn {snake(name)}() -> Bytes", [*body, "out"], repr(value).replace("\n", " "))


def code(name, at, size):
    """A function that gives the creation code of another contract."""
    return function(f"pub fn {name}(env: &Env) -> Bytes", [f"env.embedded({at}, {size})"], f"What creates `{name}`")


def reason(name, value):
    """A function that gives the data of `Error(string)`."""
    made = text(name, value).split("\n")
    return "\n".join([made[0], *made[1:-3], "    abi::because(&out)", *made[-2:]])


def function(head, body, comment):
    inside = "\n".join("    " + line for line in body)
    return f"/// {comment}\n{head} {{\n{inside}\n}}\n"
