"""GET STATUS: what the card has installed.

One GET STATUS answers one block. When there is more the card says so
with SW 63 10 and the next block is asked for with P2 bit 0 set. That
is the GP way; GET RESPONSE (61XX) is not how this command continues.
Reference: GlobalPlatformPro GPSession.getConcatenatedStatus / getStatus.
"""

from binascii import hexlify
from .apdu import INS_GET_STATUS, parse_all
from .errors import DataError

P1_ISD = 0x80
P1_APPS = 0x40
P1_LOAD_FILES = 0x20
P1_LOAD_FILES_MODULES = 0x10

P2_TAGS = 0x02
P2_NEXT_BLOCK = 0x01

SW_MORE = (0x63, 0x10)
_OK_SW = (SW_MORE, (0x6A, 0x86), (0x6A, 0x88), (0x6A, 0x81))

TAG_AID = 0x4F
TAG_LIFECYCLE = 0x9F70
TAG_PRIVILEGES = 0xC5
TAG_SD_AID = 0xCC
TAG_VERSION = 0xCE
TAG_MODULE_AID = 0x84
TAG_ENTRY = 0xE3

MAX_BLOCKS = 64

# Life cycle byte (tag 9F70), named by what the entry is. The same byte
# means different things for the ISD and for an application: 07 is
# INITIALIZED for the ISD and SELECTABLE for an application; 03 is INSTALLED,
# which is not selectable. A byte no table names stays unnamed and prints as
# LC=xx. Reference: GlobalPlatformPro GPRegistryEntry.getLifeCycleString, which
# selects the table by kind; GP 2.2.1 life cycle tables.
LIFECYCLE_NAMES = {
    "isd": {0x01: "OP_READY", 0x07: "INITIALIZED", 0x0F: "LOCKED", 0x7F: "DELETED"},
    "apps": {0x01: "LOADED", 0x03: "INSTALLED", 0x07: "SELECTABLE", 0x0F: "LOCKED",
             0x7F: "DELETED", 0x83: "SELECTABLE"},
    "load_files": {0x01: "LOADED", 0x7F: "DELETED"},
}
KIND_BY_P1 = {P1_ISD: "isd", P1_APPS: "apps", P1_LOAD_FILES: "load_files"}


def get_status_apdu(p1, next_block=False):
    """The plain command: 80 F2 P1 P2 02 4F 00. The session MACs it."""
    p2 = P2_TAGS | (P2_NEXT_BLOCK if next_block else 0x00)
    return bytes([0x80, INS_GET_STATUS, p1, p2, 0x02, 0x4F, 0x00])


def _hex(data):
    return hexlify(data).decode().upper()


def parse_entry(value, kind="apps"):
    """One E3 object of the group `kind`: 'isd', 'apps' or 'load_files'.
    Unknown tags are skipped; malformed ones stop the parse (fail closed)."""
    entry = {
        "aid": None,
        "kind": kind,
        "lifecycle": None,
        "lifecycle_name": None,
        "privileges": None,
        "version": None,
        "module_aids": [],
        "sd_aid": None,
    }
    for tag, field in parse_all(value):
        if tag == TAG_AID:
            entry["aid"] = field
        elif tag == TAG_LIFECYCLE:
            entry["lifecycle"] = field[0]
            entry["lifecycle_name"] = LIFECYCLE_NAMES[kind].get(field[0])
        elif tag == TAG_PRIVILEGES:
            entry["privileges"] = field
        elif tag == TAG_SD_AID:
            entry["sd_aid"] = field
        elif tag == TAG_VERSION:
            if len(field) >= 2:
                entry["version"] = "%d.%d" % (field[0], field[1])
            elif len(field) == 1:
                entry["version"] = "%d.0" % field[0]
        elif tag == TAG_MODULE_AID:
            entry["module_aids"].append(field)
    if entry["aid"] is None:
        raise DataError("GET STATUS entry without an AID")
    return entry


def parse_response(data, kind="apps"):
    """All E3 objects of a GET STATUS response of the group `kind`."""
    entries = []
    for tag, value in parse_all(data):
        if tag == TAG_ENTRY:
            entries.append(parse_entry(value, kind))
    return entries


def get_status(session, conn, p1):
    """One GET STATUS with its 63 10 continuation. Returns raw data."""
    data = b""
    next_block = False
    for _ in range(MAX_BLOCKS):
        resp, sw1, sw2 = session.send_sw(conn, INS_GET_STATUS, p1,
                                         P2_TAGS | (P2_NEXT_BLOCK if next_block else 0x00),
                                         b"\x4F\x00", le=256, what="GET STATUS", ok_sw=_OK_SW)
        data += resp
        next_block = (sw1, sw2) == SW_MORE and len(resp) > 0
        if not next_block:
            return data
    raise DataError("GET STATUS does not end")


def list_registry(session, conn):
    """ISD, applications and load files: {'isd': [...], 'apps': [...], 'load_files': [...]}."""
    return {
        "isd": parse_response(get_status(session, conn, P1_ISD), "isd"),
        "apps": parse_response(get_status(session, conn, P1_APPS), "apps"),
        "load_files": parse_response(get_status(session, conn, P1_LOAD_FILES), "load_files"),
    }


def find_aid(session, conn, aid):
    """Look for an AID among applications, then load files. Returns the
    entry or None. Sends at most two GET STATUS commands."""
    for p1 in (P1_APPS, P1_LOAD_FILES):
        for entry in parse_response(get_status(session, conn, p1), KIND_BY_P1[p1]):
            if entry["aid"] == bytes(aid):
                return entry
    return None


def find_in_listed(registry, aid):
    """find_aid over a listing list_registry() already returned."""
    for group in ("apps", "load_files"):
        for entry in registry.get(group) or []:
            if entry["aid"] == bytes(aid):
                return entry
    return None


def format_entry(entry):
    line = _hex(entry["aid"])
    if entry["lifecycle"] is not None:
        line += " %s" % (entry["lifecycle_name"] or ("LC=%02X" % entry["lifecycle"]))
    if entry["version"]:
        line += " v%s" % entry["version"]
    if entry["privileges"]:
        line += " priv=%s" % _hex(entry["privileges"])
    return line


def format_registry(registry):
    lines = []
    for group in ("isd", "apps", "load_files"):
        entries = registry.get(group) or []
        lines.append("%s: %d" % (group, len(entries)))
        for entry in entries:
            lines.append("  " + format_entry(entry))
    return "\n".join(lines)
