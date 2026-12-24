"""AES-CMAC (NIST SP 800-38B / RFC 4493) on top of ucryptolib AES-ECB.

Kept from the applet-manager branch (the one GP module there that was
correct by reading); pinned by RFC 4493 vectors in
test/tests/test_gp.py (values from test/tools/GpKat.java).
"""

from ucryptolib import aes as _aes

_AES_BLOCK = 16


def _xor16(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def _doubled(block):
    """Multiply block by x in GF(2^128) per the CMAC spec."""
    overflow = 0
    result = bytearray(16)
    for i in range(15, -1, -1):
        val = (block[i] << 1) | overflow
        result[i] = val & 0xFF
        overflow = (block[i] >> 7) & 1
    if overflow:
        result[15] ^= 0x87
    return bytes(result)


def _aes_ecb_encrypt(key, block):
    return _aes(key, 1).encrypt(block)


# CMAC subkeys per key. A GP session uses one key for every command,
# so they are computed once per session instead of once per block.
_SUBKEYS = {}


def _generate_subkeys(key):
    found = _SUBKEYS.get(key)
    if found is not None:
        return found
    l = _aes_ecb_encrypt(key, b'\x00' * 16)
    k1 = _doubled(l)
    k2 = _doubled(k1)
    if len(_SUBKEYS) >= 8:
        _SUBKEYS.clear()
    _SUBKEYS[key] = (k1, k2)
    return k1, k2


def aes_cmac(key, msg):
    """Compute AES-CMAC over msg with the given key. Returns 16 bytes."""
    k1, k2 = _generate_subkeys(key)
    n = (len(msg) + 15) // 16
    if n == 0:
        n = 1

    if len(msg) == 0 or len(msg) % 16 != 0:
        last = msg[(n - 1) * 16:]
        block = last + b'\x80' + b'\x00' * (15 - (len(last) % 16))
        block = _xor16(block, k2)
    else:
        block = _xor16(msg[-16:], k1)

    x = b'\x00' * 16
    for i in range(n - 1):
        y = _xor16(x, msg[i * 16:(i + 1) * 16])
        x = _aes_ecb_encrypt(key, y)
    x = _xor16(x, block)

    return _aes_ecb_encrypt(key, x)
