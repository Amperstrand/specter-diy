"""SCP03 secure channel, MAC-only security level (C-MAC).

Layout and algorithms follow the reference implementation
(GlobalPlatformPro: GPCrypto.scp03_kdf, GPSession.openSecureChannel,
SCP03Wrapper.wrap). Known-answer tested against values produced through
that code path (test/tests/test_gp.py; values from test/tools/GpKat.java).

Key derivation: CMAC over
    00 x11 || constant || 00 || L (bits, 2 bytes) || i || context
for i = 1, 2, ..., truncated to L/8 bytes. The counter sits between the
length and the context: the reference feeds BouncyCastle's counter KDF a
prefix of label||constant||00||L and the context as the suffix, and that
generator hashes prefix || counter || suffix.
"""

from .aes_cmac import aes_cmac
from .apdu import CLA_GP, CLA_GP_MAC, INS_INITIALIZE_UPDATE, build_apdu
from .session import SecureSession
from .errors import AuthError, DataError

SCP_ID = 0x03

CONST_CARD_CRYPTOGRAM = 0x00
CONST_HOST_CRYPTOGRAM = 0x01
CONST_ENC = 0x04
CONST_MAC = 0x06
CONST_RMAC = 0x07

ZERO16 = b"\x00" * 16


def kdf(key, constant, context, out_bits):
    n = (out_bits + 127) // 128
    block_a = b"\x00" * 11 + bytes([constant, 0x00]) + out_bits.to_bytes(2, "big")
    out = b""
    for i in range(1, n + 1):
        out += aes_cmac(key, block_a + bytes([i]) + context)
    return out[:out_bits // 8]


def build_initialize_update(key_version, host_challenge):
    """80 50 key_version 00 <host challenge>. The challenge is 8 bytes
    (S8) or 16 (S16)."""
    if len(host_challenge) not in (8, 16):
        raise DataError("SCP03 host challenge must be 8 or 16 bytes")
    return build_apdu(CLA_GP, INS_INITIALIZE_UPDATE, key_version, 0x00, host_challenge, le=256)


def parse_initialize_update(resp):
    """KDD (10) | key version | scp | i | card challenge | card cryptogram
    [| sequence counter (3), when i bit 4 is set]. Fails closed on length."""
    if len(resp) < 29:
        raise DataError("SCP03 INITIALIZE UPDATE response is %d bytes, too short" % len(resp))
    if resp[11] != SCP_ID:
        raise DataError("card offered SCP%02X, expected SCP03" % resp[11])
    i = resp[12]
    s16 = bool(i & 0x01)
    pseudo = bool(i & 0x10)
    ch_len = 16 if s16 else 8
    expected = 13 + 2 * ch_len + (3 if pseudo else 0)
    if len(resp) != expected:
        raise DataError("SCP03 INITIALIZE UPDATE response is %d bytes, i=%02X implies %d"
                        % (len(resp), i, expected))
    out = {
        "kdd": resp[0:10],
        "key_version": resp[10],
        "scp": resp[11],
        "i": i,
        "s16": s16,
        "card_challenge": resp[13:13 + ch_len],
        "card_cryptogram": resp[13 + ch_len:13 + 2 * ch_len],
    }
    return out


class SCP03Session(SecureSession):
    def __init__(self, keys, host_challenge):
        """keys: dict with 16-byte 'enc' and 'mac' (optional 'rmac',
        derived from 'mac' when absent). host_challenge: the 8 or 16
        bytes sent in INITIALIZE UPDATE."""
        if len(keys["enc"]) != 16 or len(keys["mac"]) != 16:
            raise DataError("SCP03 keys are 16 bytes")
        self._enc = keys["enc"]
        self._mac = keys["mac"]
        self._rmac = keys.get("rmac", keys["mac"])
        self._host_challenge = host_challenge
        self.chaining_value = ZERO16

    def start(self, resp):
        """Verify the card, derive the session keys, return the host
        cryptogram. resp is the parsed INITIALIZE UPDATE answer."""
        if resp["s16"] != (len(self._host_challenge) == 16):
            raise AuthError("card wants %s challenges, %d bytes were sent"
                            % ("16-byte" if resp["s16"] else "8-byte", len(self._host_challenge)))
        context = self._host_challenge + resp["card_challenge"]
        self.s_enc = kdf(self._enc, CONST_ENC, context, 128)
        self.s_mac = kdf(self._mac, CONST_MAC, context, 128)
        self.s_rmac = kdf(self._rmac, CONST_RMAC, context, 128)
        maclen = 64 if not resp["s16"] else 128
        expected = kdf(self.s_mac, CONST_CARD_CRYPTOGRAM, context, maclen)
        if expected != resp["card_cryptogram"]:
            raise AuthError("card cryptogram mismatch: the keys do not fit this card")
        self._enc = None
        self._mac = None
        self._rmac = None
        return kdf(self.s_mac, CONST_HOST_CRYPTOGRAM, context, maclen)

    def _wrap(self, ins, p1, p2, data, le):
        maclen = len(self._host_challenge)  # 8 or 16, like the challenges
        if len(data) + maclen > 255:
            raise DataError("command data too long to MAC: %d" % len(data))
        cmac_input = (self.chaining_value
                      + bytes([CLA_GP_MAC, ins, p1, p2, len(data) + maclen]) + data)
        cmac = aes_cmac(self.s_mac, cmac_input)
        self.chaining_value = cmac
        apdu = bytes([CLA_GP_MAC, ins, p1, p2, len(data) + maclen]) + data + cmac[:maclen]
        if le:
            apdu += b"\x00"
        return apdu
