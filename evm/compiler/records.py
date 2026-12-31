# SPDX-License-Identifier: Apache-2.0
"""Decode every kind of MIR record.

SHAPES follows the types in rattle/compiler/mir/src, where each enum starts with
its variant's number and each struct is its fields in order. A decoded struct or
variant is a tuple that starts with its name.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "prover"))
from mir import Reader, checksum, require  # noqa: E402

INT = "U8 U16 U32 U64 U128 I8 I16 I32 I64 I128 U256 I256"
MODE = "Strict Wrapping Saturating AnyNan"

# `[T]` is a list, `T?` an option, `A&B` a pair, and `body` a list of statements.
ENUMS = {
    "IntTy": INT,
    "Format": "Binary32 Binary64",
    "Ty": "Unit Bool Usize Isize RawPointer NonNull Int(IntTy) Float(Format) MaybeNan(Format) Term(u32)",
    "Term": "Type(Ty) FixedArray(Ty,u64) FixedSimd(Ty,u32) MaybeUninit(Ty) Named(id,[u32]) Const(u64) "
    "Array(u32,u32) Simd(u32,u32) Impl(id,[u32]) Part(u32,u32) Apply(u32,[u32])",
    "Mode": MODE,
    "Rounding": "TowardZero TowardNegative TowardPositive TiesAway TiesEven",
    "UnaryOp": "Neg Not Abs(Mode) LeadingZeros TrailingZeros CountOnes SwapBytes ReverseBits IsNan Canonical "
    "Sqrt(Mode) ToWhole(Mode,Rounding)",
    "BinaryOp": "Add(Mode) Sub(Mode) Mul(Mode) Div(Mode) Rem(Mode) Min(Mode) Max(Mode) Minimum(Mode) Maximum(Mode) "
    "CopySign BitAnd BitOr BitXor BitNand Shl(Mode) Shr(Mode) RotateLeft RotateRight BitDeposit BitExtract "
    "CarrylessMul Eq Ne Lt Le Gt Ge ThreeWay",
    "WideOp": "OverflowingAdd OverflowingSub OverflowingMul WideningMul WideningCarrylessMul",
    "BulkOp": "CopyBytes CopyNonoverlapping FillBytes CompareBytes",
    "Ordering": "AcquireRelease SeqCst",
    "Intrinsic": "Wide(WideOp,Ty) FunnelShl FunnelShr Select(Ty) Repeat(Ty) BlackBox(Ty) Transmute(Ty,Ty) Prefetch "
    "SpinLoop Offset Distance Addr WithAddr ExposeProvenance WithExposedProvenance MapPages UnmapPages "
    "AtomicLoad(Ordering,Ty) AtomicStore(Ordering,Ty) Swap(Ordering,Ty) CompareExchange(Ordering,Ty) "
    "Fetch(BinaryOp,Ordering,Ty) Fence Spawn Wait Wake SystemCall(bytes) RemapPages",
    "Operand": "Copy(u32) Constant(Ty,u64) WideConstant(Ty,u128)",
    "Projection": "Field(u32,u32) Element(Operand) Further(Operand) Unaligned",
    "GenericArg": "Known(u32) FromTable(Operand) TablePart(Operand,u32)",
    "FunctionRef": "Function(id,[GenericArg]) Method(GenericArg,id,u32,[GenericArg]) Indirect(Operand) "
    "IndirectC(Operand)",
    "Rvalue": "Operand(Operand) Unary(UnaryOp,Ty,Operand) Binary(BinaryOp,Ty,Operand,Operand) "
    "MulAdd(Mode,Ty,Operand,Operand,Operand) Cast(Ty,Ty,Operand) TruncatingCast(Ty,Ty,Operand) "
    "SaturatingCast(Ty,Ty,Operand) BitCast(Ty,Ty,Operand) RoundingCast(Mode,Ty,Ty,Operand) "
    "ChooseBits(Format,Operand) Construct(Ty,u32,[Operand]) Extract(Operand,u32,u32) VariantOf(Operand) "
    "Load(Place) AddressOf(Place) VariantAt(Place) SizeOf(Ty) AlignOf(Ty) SizeFrom(GenericArg) "
    "AlignFrom(GenericArg) ConstValue(u32) IsSame(GenericArg,GenericArg) FunctionPointer(FunctionRef) "
    "CFunctionPointer(id) TablePointer(u32) StaticPointer(id) ThreadLocalPointer(id) "
    "Intrinsic(Intrinsic,[Operand])",
    "Mask": "TrueLanes(Operand) TopBits(Operand) SetBits(Operand) FirstLanes(Operand)",
    "VectorOp": "EachLane(Rvalue) AllOnesIf(Rvalue) LaneIndices Select(Mask,Operand,Operand) "
    "Fold(BinaryOp,Operand,Operand) GetLane(Operand,Operand) SetLane(Operand,Operand,Operand) "
    "Shuffle(Operand,Operand,[u32]) ShuffleBy(Operand,Operand,Operand) Swizzle(u32?,Operand,Operand) ToBools(Mask) "
    "ToBitmask(Operand) FromArray(Operand) ToArray(Operand) Reinterpret(Operand) MaskedLoad(Mask,Operand,Operand) "
    "Gather(Mask,Operand,Operand) MaskedStore(Mask,Operand,Operand) Scatter(Mask,Operand,Operand) "
    "Sha256Rounds(Operand,Operand) Sha256Schedule(Operand)",
    "AbortKind": "UserAbort StackOverflow HeapOverflow TypeOverflow TableOverflow",
    "Statement": "Assign(u32,Rvalue) Store(Place,Operand) Vector(u32,VectorOp) Bulk(u32,BulkOp,[Operand]) "
    "Call(u32,FunctionRef,[Operand]) ReadConstant(u32,GenericArg,id,u32) WithStorage(u32,Ty,body) "
    "WithWitness(Operand,id,[Term],[Ty],body) Cond(Operand,body,body) Switch(Operand,[Arm],body) Block(body) "
    "Loop(body) Exit(u32) Return(Operand) Label(u32) Abort(AbortKind) Unreachable",
    "Entry": "Start Resume(Place,u32,u32)",
    "Constant": "Scalar(Ty,u128) Aggregate(Ty,u32,constants) Function(id,[u32]) Table(u32) Static(id,u64) "
    "Repeat(Ty,u64,constants)",
    "ImplConstant": "InStatic(id) Forwarded(u32,id,u32) ConstParameter(u32)",
    "Declaration": "Type(TypeDefinition) Impl(Impl) ThreadLocal(ThreadLocal) Static(Static)",
}
STRUCTS = {
    "Place": "Operand Ty [Projection]",
    "Arm": "[u128] body",
    "Generics": "u32 [Term]",
    "Function": "Generics [Ty] Ty [Ty] Entry body",
    "Repr": "[[u32]] [i64] IntTy? u64 u64&u64?",
    "TypeDefinition": "Generics [[Ty]] Repr bool",
    "Method": "id [u32]",
    "Impl": "id Generics [u32] [ImplConstant] [Method]",
    "ThreadLocal": "[Term] Ty",
    "Static": "id [Term] Ty Constant bool",
}
VARIANT = re.compile(r"(\w+)(?:\(([^)]*)\))?")
ENUMS = {
    name: [(v, tuple(a.split(",")) if a else ()) for v, a in VARIANT.findall(text)] for name, text in ENUMS.items()
}
STRUCTS = {name: tuple(text.split()) for name, text in STRUCTS.items()}


def items(r, shape):
    """A list has its length plus one, the number of its bytes, and its elements."""
    count = r.compact()
    if count == 0:
        return ()
    part = Reader(r.take(r.number(4)))
    if shape == "Constant" and count == 1:
        # An uncounted list of constants is a string.
        return part.data
    out = tuple(read(part, shape) for _ in range(count - 1))
    part.end()
    return out


def wide(r):
    tag = r.number(1)
    require(tag < 3, "u128")
    return (r.compact, lambda: r.number(8), lambda: r.number(16))[tag]()


def signed(r):
    below = r.number(1)
    size = r.number(8)
    require(below < 2 and size < 1 << 63, "i64")
    return -1 - size if below else size


BASIC = {
    "u32": Reader.compact,
    "u64": lambda r: r.number(8),
    "id": lambda r: r.number(8),
    "u128": wide,
    "i64": signed,
    "bool": lambda r: r.number(1) != 0,
    "bytes": lambda r: r.take(r.number(4)),
    "body": lambda r: items(r, "Statement"),
    "constants": lambda r: items(r, "Constant"),
}


def read(r, shape):
    if shape in BASIC:
        return BASIC[shape](r)
    if shape[0] == "[":
        return items(r, shape[1:-1])
    if shape[-1] == "?":
        tag = r.number(1)
        require(tag < 2, "option")
        return read(r, shape[:-1]) if tag else None
    if "&" in shape:
        return tuple(read(r, part) for part in shape.split("&"))
    if shape in STRUCTS:
        return (shape, *(read(r, part) for part in STRUCTS[shape]))
    variants = ENUMS[shape]
    tag = r.number(1)
    require(tag < len(variants), shape)
    name, fields = variants[tag]
    return (name, *(read(r, part) for part in fields))


def whole(data, shape):
    r = Reader(data)
    value = read(r, shape)
    r.end()
    return value


def unit(r):
    """The functions and declarations of a crate, by number, with their names."""
    out = {}
    for shape in ("Function", "Declaration"):
        for _ in range(r.compact()):
            ident = r.number(8)
            name = r.take(r.compact()).decode()
            data = r.take(r.number(4))
            require(ident not in out, "two items have a number")
            out[ident] = (name, whole(data, shape))
    return out


HEADER = re.compile(rb"rattle [0-9a-f]{16} mir\n\n")


def crate(raw):
    """What `rattle mir` writes for one crate, with no proof."""
    head = HEADER.match(raw)
    require(head, "not a crate's MIR")
    # The versions, and the checksum of what follows them.
    r = Reader(raw[head.end() + 17 :])
    require(r.number(4) == 128, "limits")
    r.number(8)
    return unit(r)


def program(raw):
    """What a verdict writes for a whole program."""
    require(len(raw) > 20 and checksum(raw[:-8]) == raw[-8:], "file checksum")
    r = Reader(raw[:-8])
    require(r.number(4) == 128, "limits")
    r.number(8)
    out = {}
    for _ in range(r.compact()):
        found = unit(r)
        require(not found.keys() & out.keys(), "two items have a number")
        out |= found
    return out
