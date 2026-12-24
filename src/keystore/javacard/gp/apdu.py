"""APDU plumbing: protocol classes and instructions, status words, the
transmit call, BER-TLV encode and parse.

The transmit call accepts both shapes a connection returns: a list of
integers ending in SW1 SW2, or (data, sw1, sw2).
"""

from binascii import hexlify
from .errors import CardError, DataError, TransportError, SW_TEXT, sw_text

CLA_ISO = 0x00
CLA_GP = 0x80
CLA_GP_MAC = 0x84

INS_SELECT = 0xA4
INS_GET_DATA = 0xCA
INS_INITIALIZE_UPDATE = 0x50
INS_EXTERNAL_AUTHENTICATE = 0x82
INS_GET_STATUS = 0xF2
INS_INSTALL = 0xE6
INS_LOAD = 0xE8
INS_DELETE = 0xE4
INS_GET_RESPONSE = 0xC0

P1_INSTALL_FOR_LOAD = 0x02
P1_INSTALL_AND_MAKE_SELECTABLE = 0x0C

P2_LAST_BLOCK = 0x80

# Instructions that only exist inside an authenticated session or that
# change card state. manager.py is the only module allowed to send them.
SC_CLASS_INS = (
    INS_INITIALIZE_UPDATE,
    INS_EXTERNAL_AUTHENTICATE,
    INS_INSTALL,
    INS_LOAD,
    INS_DELETE,
)

def sw_ok(sw1, sw2):
    return sw1 == 0x90 and sw2 == 0x00


def hexs(data):
    return hexlify(data).decode()


def split_response(resp):
    """Normalise a connection's return value to (data, sw1, sw2)."""
    try:
        first = resp[0]
    except Exception:
        raise DataError("empty response from reader")
    if isinstance(first, (bytes, bytearray)):
        return bytes(first), resp[1], resp[2]
    if isinstance(first, list):
        return bytes(first), resp[1], resp[2]
    return bytes(resp[:-2]), resp[-2], resp[-1]


def transmit(conn, apdu):
    """Send one APDU, return (data, sw1, sw2). Transmits exactly once."""
    try:
        resp = conn.transmit(bytes(apdu))
    except Exception as e:
        raise TransportError("reader failed: %s" % str(e))
    return split_response(resp)


def get_response(conn, sw2):
    """Plain GET RESPONSE for a 61XX answer. Not MACed: every command of
    this module that can answer 61XX is sent with an Le field, and a
    GET RESPONSE that follows a case 4 command goes out with CLA 00."""
    return transmit(conn, bytes([CLA_ISO, INS_GET_RESPONSE, 0x00, 0x00, sw2]))


def expect_sw(conn, apdu, what, ok_sw=(), max_extra=16):
    """Transmit, collect 61XX data, and raise CardError on anything but
    9000 or one of ok_sw. Returns (data, sw1, sw2)."""
    data, sw1, sw2 = transmit(conn, apdu)
    if sw1 == 0x61:
        chunks = [data]
        extra = 0
        while sw1 == 0x61:
            extra += 1
            if extra > max_extra:
                raise DataError("%s: response does not end" % what)
            data, sw1, sw2 = get_response(conn, sw2)
            chunks.append(data)
        data = b"".join(chunks)
    if not sw_ok(sw1, sw2) and (sw1, sw2) not in ok_sw:
        raise CardError(what, sw1, sw2)
    return data, sw1, sw2


def expect(conn, apdu, what, ok_sw=(), max_extra=16):
    """expect_sw without the status word: the response data only."""
    return expect_sw(conn, apdu, what, ok_sw, max_extra)[0]


def encode_length(length):
    """BER length of a TLV value (short form, then 81, 82, 83)."""
    if length < 0x80:
        return bytes([length])
    if length < 0x100:
        return bytes([0x81, length])
    if length < 0x10000:
        return bytes([0x82, (length >> 8) & 0xFF, length & 0xFF])
    return bytes([0x83, (length >> 16) & 0xFF, (length >> 8) & 0xFF, length & 0xFF])


def encode_tlv(tag, value):
    return bytes([tag]) + encode_length(len(value)) + value


def read_tlv(data, offset=0):
    """Read one TLV object at offset. Returns (tag, value, next offset).

    tag is the complete tag as an integer (0x9F70 for the two-byte
    lifecycle tag), so multi-byte tags compare equal to what they are.
    Raises DataError on a truncated or malformed object.
    """
    end = len(data)
    if offset + 2 > end:
        raise DataError("TLV: truncated at %d" % offset)
    first = data[offset]
    tag = first
    offset += 1
    if first & 0x1F == 0x1F:
        while True:
            if offset >= end:
                raise DataError("TLV: unterminated tag")
            byte = data[offset]
            offset += 1
            tag = (tag << 8) | byte
            if byte & 0x80 == 0:
                break
    if offset >= end:
        raise DataError("TLV: truncated length at %d" % offset)
    length = data[offset]
    offset += 1
    if length == 0x81:
        if offset >= end:
            raise DataError("TLV: truncated length")
        length = data[offset]
        offset += 1
    elif length == 0x82:
        if offset + 2 > end:
            raise DataError("TLV: truncated length")
        length = (data[offset] << 8) | data[offset + 1]
        offset += 2
    elif length == 0x83:
        if offset + 3 > end:
            raise DataError("TLV: truncated length")
        length = (data[offset] << 16) | (data[offset + 1] << 8) | data[offset + 2]
        offset += 3
    elif length > 0x83:
        raise DataError("TLV: unsupported length form")
    if offset + length > end:
        raise DataError("TLV: value runs past the end")
    return tag, data[offset:offset + length], offset + length


def parse_all(data):
    """Parse a string of TLV objects into a list of (tag, value)."""
    out = []
    offset = 0
    while offset < len(data):
        tag, value, offset = read_tlv(data, offset)
        out.append((tag, value))
    return out


def find_tlv(items, tag):
    """First value with the given tag, or None."""
    for item_tag, value in items:
        if item_tag == tag:
            return value
    return None


def check_aid(aid, what="AID"):
    if not isinstance(aid, (bytes, bytearray)) or len(aid) < 5 or len(aid) > 16:
        raise DataError("%s must be 5 to 16 bytes, got %d" % (what, len(aid) if hasattr(aid, "__len__") else -1))
    return bytes(aid)


def select_aid_apdu(aid):
    """SELECT by full DF name, no Le (the bench-proven form)."""
    return bytes([CLA_ISO, INS_SELECT, 0x04, 0x00, len(check_aid(aid))]) + bytes(aid)


def build_apdu(cla, ins, p1, p2, data=b"", le=0):
    """Short APDU: case 3 when le is 0, case 4 with Le appended
    otherwise (256 is encoded as 00)."""
    if len(data) > 255:
        raise DataError("command data too long for a short APDU: %d" % len(data))
    apdu = bytes([cla, ins, p1, p2])
    if data:
        apdu += bytes([len(data)]) + bytes(data)
    if le:
        apdu += bytes([0x00 if le == 256 else le])
    return apdu
