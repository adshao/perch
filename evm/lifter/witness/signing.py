# SPDX-License-Identifier: Apache-2.0
"""Accounts whose keys are known to all, so that a witness may have their signatures."""

import reference
from reference import join, number, times

P, N = 2**256 - 2**32 - 977, 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
BASE = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798, 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
KEYS = [0xA11CE, 0xB0B]


def account(key):
    x, y = times(BASE, key, P)
    return number(reference.keccak(x.to_bytes(32, "big") + y.to_bytes(32, "big"))[12:])


WHO = [account(k) for k in KEYS]


def sign(key, digest):
    """v, r and s."""
    k = number(reference.keccak(key.to_bytes(32, "big") + digest.to_bytes(32, "big"))) % N
    x, y = times(BASE, k, P)
    r, s = x % N, pow(k, -1, N) * (digest + x * key) % N
    odd = y & 1
    if s > N // 2:
        s, odd = N - s, 1 - odd
    return 27 + odd, r, s


assert join
