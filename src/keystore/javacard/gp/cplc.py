"""Card identity: the Card Production Life Cycle data (GET DATA 9F7F).

Reading the CPLC is the zero-risk way to learn which card is in the
slot. The identity used for gating is the ICF serial number and batch
number (bytes 12..17 of the CPLC value), the registry key the bench
ledger is kept in. Field layout per GP Card Spec v2.3 section 11.9,
as pinned by ccid-firmware-rs host-tools/gp_probe.py.
"""

from binascii import hexlify
from .apdu import CLA_GP, INS_GET_DATA, parse_all, find_tlv
from .errors import DataError

TAG_CPLC = 0x9F7F
IDENTITY_BYTES = 16
MIN_VALUE_BYTES = IDENTITY_BYTES + 2


def get_cplc_apdu():
    """80 CA 9F 7F 00: GP class, case 2 short Le. Sent once, never retried."""
    return bytes([CLA_GP, INS_GET_DATA, 0x9F, 0x7F, 0x00])


def _hex_upper(data):
    return hexlify(data).decode().upper()


def parse_cplc(data):
    """Decode the GET DATA response (the 9F7F object) into named fields.

    Fails closed: no 9F7F object, or too short to hold serial and
    batch, is a DataError, not an empty identity.
    """
    value = find_tlv(parse_all(data), TAG_CPLC)
    if value is None:
        raise DataError("GET DATA CPLC: no 9F7F object in the response")
    if len(value) < MIN_VALUE_BYTES:
        raise DataError("CPLC value is %d bytes, need at least %d" % (len(value), MIN_VALUE_BYTES))
    return {
        "ics_fabricator": _hex_upper(value[0:2]),
        "ics_type": _hex_upper(value[2:4]),
        "os_id": _hex_upper(value[4:6]),
        "os_date": _hex_upper(value[6:8]),
        "os_level": _hex_upper(value[8:10]),
        "icf_fabricator": _hex_upper(value[10:11]),
        "icf_type": _hex_upper(value[11:12]),
        "icf_serial": _hex_upper(value[12:16]),
        "icf_batch": _hex_upper(value[16:18]),
        "identity_hex": _hex_upper(value[:IDENTITY_BYTES]),
        "registry_key": "%s/%s" % (_hex_upper(value[12:16]), _hex_upper(value[16:18])),
        "trailing": _hex_upper(value[18:]),
    }
