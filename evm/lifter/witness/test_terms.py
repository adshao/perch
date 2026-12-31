# SPDX-License-Identifier: Apache-2.0
"""Every instruction on random words: the terms, the solver and `reference.py` have to agree."""
import random, sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[1])]
import reference, terms
from solver import Solver
random.seed(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
S = Solver(seconds=20)
EDGE = [0, 1, 2, 31, 32, 255, 256, 257, 1 << 255, (1 << 255) - 1, terms.MASK, terms.MASK - 1, 1 << 128, (1 << 160) - 1]
def pick():
    return random.choice(EDGE) if random.random() < .6 else random.getrandbits(random.choice([8, 64, 160, 256]))
bad = n = 0
a, b, c = (terms.var(x) for x in "abc")
for o in [*reference.TWO]:
    conds = []
    for _ in range(12):
        x, y = pick(), pick()
        want = reference.TWO[o](x, y)
        m = terms.Model({"a": x, "b": y})
        for t in (terms.two(o, a, b), terms.two(o, x, b), terms.two(o, a, y)):
            n += 1
            if m(t) != want: bad += 1; print("eval", hex(o), hex(x), hex(y), m(t), want, terms.show(t))
        # As text: the solver may not find another value.
        i = len(conds)
        p, q = terms.var(f"p{o}_{i}"), terms.var(f"q{o}_{i}")
        conds.append(terms.and_(terms.eq(p, x), terms.eq(q, y), terms.eq(terms.two(o, p, q), want)))
    r = S.solve(conds)
    if not r: bad += 1; print("solver", hex(o), r)
# With zero or one in one place: a term of no width would be a truth and not a word.
for o in reference.TWO:
    for k in (0, 1):
        for t in (terms.two(o, k, a), terms.two(o, a, k)):
            n += 1
            if isinstance(t, terms.E) and t.width < 1: bad += 1; print("width", hex(o), k, terms.show(t))
# Nested ones, where the simplifications are.
for _ in range(3000):
    v = {"a": pick(), "b": pick(), "c": pick()}
    pool = [(a, v["a"]), (b, v["b"]), (c, v["c"]), *((k, k) for k in (pick(), 255, 248, 8, 224, (1 << 160) - 1, 0xffffffff << 224))]
    for _ in range(8):
        (t, x), (u, y) = random.choice(pool), random.choice(pool)
        o = random.choice([1, 3, 0x16, 0x17, 0x1B, 0x1C, 0x14, 0x10, 0x11, 2, 4, 6, 0x1A, 0x0B, 0x12, 0x13, 0x18, 0x1D])
        pool.append((terms.two(o, t, u), reference.TWO[o](x, y)))
    m = terms.Model(v)
    for t, x in pool:
        n += 1
        if m(t) != x or x >= 1 << 256 or (isinstance(t, terms.E) and x >> t.width): bad += 1; print("nested", terms.show(t), {k: hex(z) for k, z in v.items()}, m(t), x); break
    some = [random.choice([(a, i), (b, i), 0, 7]) for i in range(32)]
    w = terms.word_of(some); n += 1
    want = int.from_bytes(bytes(z if isinstance(z, int) else v[z[0].args[0]] >> 8 * (31 - z[1]) & 255 for z in some), "big")
    if m(w) != want: bad += 1; print("bytes")
    j = random.randrange(32)
    back = [m(z) if isinstance(z, int) else m(z[0]) >> 8 * (31 - z[1]) & 255 for z in terms.bytes_in(w)]
    if bytes(back) != want.to_bytes(32, "big"): bad += 1; print("bytes back")
print(n, "checks,", bad, "wrong"); S.stop()
sys.exit(bad > 0)
