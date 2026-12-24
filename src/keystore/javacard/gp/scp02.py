"""SCP02 secure channel, MAC-only security level (C-MAC).

Layout and algorithms follow the reference implementation the fleet's
cards were proven with (GlobalPlatformPro: GPSession.openSecureChannel,
PlaintextKeys.deriveSessionKeySCP02, SCP02Wrapper.wrap):
  session key   = 3DES-CBC(master, IV 0, constant || sequence counter || 00 x12),
                  both output blocks: K1 K2 with K3 = K1
  card challenge    = the 8 bytes the card answers with after the SCP: the
                      sequence counter (2) then 6 random bytes. The counter
                      is part of the challenge: both cryptograms are computed
                      over all 8 bytes, as the reference reads them
  card cryptogram   = 3DES-CBC-MAC(S-ENC, IV 0, host challenge || card challenge)
  host cryptogram   = 3DES-CBC-MAC(S-ENC, IV 0, card challenge || host challenge)
  C-MAC             = retail MAC (single DES to the last block, 3DES on it)
                      over CLA|04 INS P1 P2 Lc data, Lc counting the MAC
  chaining          = ICV zero for EXTERNAL AUTHENTICATE, then the previous
                      C-MAC single-DES-encrypted with the first half of S-MAC
R-MAC is not implemented: nothing here requests it.
"""

from .apdu import CLA_GP, CLA_GP_MAC, INS_INITIALIZE_UPDATE, build_apdu
from .session import SecureSession
from .des import DES3, cbc_encrypt, retail_mac, full_mac
from .errors import AuthError, DataError

SCP_ID = 0x02

CONST_ENC = b"\x01\x82"
CONST_MAC = b"\x01\x01"
CONST_RMAC = b"\x01\x02"
CONST_DEK = b"\x01\x81"

ZERO8 = b"\x00" * 8


def build_initialize_update(key_version, host_challenge):
    """80 50 key_version 00 08 <host challenge> 00, Le 256 as the
    reference sends it."""
    if len(host_challenge) != 8:
        raise DataError("SCP02 host challenge must be 8 bytes")
    return build_apdu(CLA_GP, INS_INITIALIZE_UPDATE, key_version, 0x00, host_challenge, le=256)


def parse_initialize_update(resp):
    """Key derivation data (10) | key version | scp | sequence counter (2)
    | card challenge (6) | card cryptogram (8). Fails closed on length.

    The card challenge is the sequence counter and the 6 bytes after it,
    8 bytes in all: that is what the cryptograms are computed over."""
    if len(resp) != 28:
        raise DataError("SCP02 INITIALIZE UPDATE response is %d bytes, expected 28" % len(resp))
    if resp[11] != SCP_ID:
        raise DataError("card offered SCP%02X, expected SCP02" % resp[11])
    return {
        "kdd": resp[0:10],
        "key_version": resp[10],
        "scp": resp[11],
        "sequence_counter": resp[12:14],
        "card_challenge": resp[12:20],
        "card_cryptogram": resp[20:28],
    }


def derive_session_key(master, constant, sequence_counter):
    if len(master) != 16:
        raise DataError("SCP02 master keys are 16 bytes, got %d" % len(master))
    data = constant + sequence_counter + b"\x00" * 12
    return cbc_encrypt(DES3(master), data, ZERO8)


def card_cryptogram(s_enc, host_challenge, card_challenge):
    return full_mac(s_enc, host_challenge + card_challenge, ZERO8)


def host_cryptogram(s_enc, host_challenge, card_challenge):
    return full_mac(s_enc, card_challenge + host_challenge, ZERO8)


class SCP02Session(SecureSession):
    def __init__(self, keys, host_challenge):
        """keys: dict with 16-byte 'enc' and 'mac'. host_challenge: the
        8 bytes sent in INITIALIZE UPDATE."""
        self._enc = keys["enc"]
        self._mac = keys["mac"]
        self._host_challenge = host_challenge
        self.icv = ZERO8

    def start(self, resp):
        """Verify the card, derive the session keys, return the host
        cryptogram. resp is the parsed INITIALIZE UPDATE answer."""
        seq = resp["sequence_counter"]
        self.s_enc = derive_session_key(self._enc, CONST_ENC, seq)
        self.s_mac = derive_session_key(self._mac, CONST_MAC, seq)
        expected = card_cryptogram(self.s_enc, self._host_challenge, resp["card_challenge"])
        if expected != resp["card_cryptogram"]:
            raise AuthError("card cryptogram mismatch: the keys do not fit this card")
        self._enc = None
        self._mac = None
        return host_cryptogram(self.s_enc, self._host_challenge, resp["card_challenge"])

    def _wrap(self, ins, p1, p2, data, le):
        """MAC a command: CLA|04 INS P1 P2 Lc' data MAC [Le]."""
        if len(data) + 8 > 255:
            raise DataError("command data too long to MAC: %d" % len(data))
        header = bytes([CLA_GP_MAC, ins, p1, p2, len(data) + 8])
        mac = retail_mac(self.s_mac, header + data, self.icv)
        self.icv = DES3(self.s_mac[:8]).encrypt(mac)
        apdu = header + data + mac
        if le:
            apdu += b"\x00"
        return apdu
