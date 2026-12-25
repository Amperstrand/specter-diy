"""INSTALL and LOAD: putting a CAP on the card.

Three steps, each one authenticated command or a series of them:
  INSTALL [for load]      80 E6 02 00  len|package AID|len|SD AID|00|00|00
  LOAD                    80 E8 <more> <n>  first block starts with
                          C4 | length of the image | image, in blocks
  INSTALL [for install]   80 E6 0C 00  len|package|len|applet|len|instance|
                          03|privileges|len(parameters)|parameters|00
Reference: GlobalPlatformPro GPSession.loadCapFile, P1_INSTALL_FOR_LOAD,
buildInstallData. No leading byte count, no 04 00 prefix: both of those
were in the applet-manager branch and are not in the specification.

Each INSTALL data field ends with the length of a token that is not
there. The reference writes that 00 even without delegated management
(DMTokenizer.tokenize: "No token in LV chain"), and a J3R180 answers
6A80 to the field without it: it reads five fields, not four.
"""

from binascii import hexlify
from .apdu import (INS_INSTALL, INS_LOAD, P1_INSTALL_FOR_LOAD,
                   P1_INSTALL_AND_MAKE_SELECTABLE, check_aid, encode_length,
                   encode_tlv, parse_all)
from .capfile import parse_image
from .errors import DataError
from .registry import find_aid, find_in_listed, list_registry

# 240 bytes of data per LOAD: with the 8-byte MAC the APDU stays a short
# one (Lc 248), which every reader and card takes without chaining.
DEFAULT_BLOCK_SIZE = 240
MAX_BLOCKS = 256

TAG_INSTALL_PARAMETERS = 0xC9
TAG_LOAD_FILE = 0xC4


def _encode_aid(aid, what):
    aid = check_aid(aid, what)
    return bytes([len(aid)]) + aid


def _hx(data):
    return hexlify(data).decode().upper()


def install_for_load_data(package_aid, sd_aid):
    """Package AID, Security Domain AID, then three empty fields: the load
    file data block hash, the load parameters and the token."""
    return (_encode_aid(package_aid, "package AID") + _encode_aid(sd_aid, "security domain AID")
            + b"\x00\x00\x00")


def install_for_load_apdu(package_aid, sd_aid):
    """The plain command, for logging and tests. The session MACs its own."""
    data = install_for_load_data(package_aid, sd_aid)
    return bytes([0x80, INS_INSTALL, P1_INSTALL_FOR_LOAD, 0x00, len(data)]) + data + b"\x00"


def block_count(image_length, block_size=DEFAULT_BLOCK_SIZE):
    """Blocks the C4 header and the image take at this block size."""
    return (image_length + 1 + len(encode_length(image_length)) + block_size - 1) // block_size


def _check_block_size(image_length, block_size):
    if block_size < 8 or block_size > 247:
        raise DataError("LOAD block size must be 8 to 247 bytes")
    blocks = block_count(image_length, block_size)
    if blocks > MAX_BLOCKS:
        raise DataError("CAP image needs %d LOAD blocks, more than %d" % (blocks, MAX_BLOCKS))
    return blocks


def load_blocks(image, block_size=DEFAULT_BLOCK_SIZE):
    """(P1, P2, data) per block, one at a time: P1 80 on the last block,
    P2 the block number. The image is never copied whole. Checks the
    arguments before returning anything."""
    image = bytes(image)
    return _iter_blocks(image, block_size, _check_block_size(len(image), block_size))


def _iter_blocks(image, block_size, blocks):
    payload = bytes([TAG_LOAD_FILE]) + encode_length(len(image))
    head = len(payload)
    last = blocks - 1
    for i in range(blocks):
        start = i * block_size - head if i else 0
        data = image[start:start + block_size - head if i == 0 else start + block_size]
        yield (0x80 if i == last else 0x00, i, payload + data if i == 0 else data)


def install_data(package_aid, applet_aid, instance_aid, privileges=b"", install_params=b""):
    """The INSTALL [for install and make selectable] data field.

    The privileges are always three bytes, closed with zeros: that is what
    the reference sends, with or without a privilege (BitField.encode). A
    J3R180 answers 6A80 to a zero-length field."""
    if len(privileges) > 3:
        raise DataError("privileges are one to three bytes")
    params = install_params
    if not params:
        params = encode_tlv(TAG_INSTALL_PARAMETERS, b"")
    else:
        try:
            parse_all(params)
        except DataError:
            params = encode_tlv(TAG_INSTALL_PARAMETERS, params)
    return (_encode_aid(package_aid, "package AID")
            + _encode_aid(applet_aid, "applet AID")
            + _encode_aid(instance_aid, "instance AID")
            + b"\x03" + (bytes(privileges) + b"\x00\x00\x00")[:3]
            + encode_length(len(params)) + params
            + b"\x00")       # token length, see the module docstring


def install_apdu(package_aid, applet_aid, instance_aid, privileges=b"", install_params=b""):
    data = install_data(package_aid, applet_aid, instance_aid, privileges, install_params)
    return bytes([0x80, INS_INSTALL, P1_INSTALL_AND_MAKE_SELECTABLE, 0x00, len(data)]) + data + b"\x00"


def install(session, conn, image, sd_aid, applet_aid=None, instance_aid=None,
            privileges=b"", install_params=b"", block_size=DEFAULT_BLOCK_SIZE):
    """Load a CAP image and make one of its applets selectable.

    Checks the image, refuses a package or an instance AID that is
    already on the card (before anything is loaded), sends the three
    steps and then requires the new instance to be listed. Returns
    what was installed.
    """
    # Everything that can be wrong with the request is found here,
    # before the first command of the session goes out.
    info = parse_image(image)
    package_aid = info["package_aid"]
    if applet_aid is None:
        if len(info["applet_aids"]) != 1:
            raise DataError("the image declares %d applets; name the one to install"
                            % len(info["applet_aids"]))
        applet_aid = info["applet_aids"][0]
    applet_aid = check_aid(applet_aid, "applet AID")
    if applet_aid not in info["applet_aids"]:
        raise DataError("applet %s is not declared in the image" % _hx(applet_aid))
    instance_aid = check_aid(instance_aid or applet_aid, "instance AID")
    blocks = _check_block_size(info["length"], block_size)

    listed = list_registry(session, conn)
    if find_in_listed(listed, package_aid) is not None:
        raise DataError("package %s is already on the card" % _hx(package_aid))
    if find_in_listed(listed, instance_aid) is not None:
        # e.g. a factory applet that owns this AID: the card would
        # refuse INSTALL [for install] after the whole LOAD
        raise DataError("instance %s is already on the card: delete it first" % _hx(instance_aid))
    session.send(conn, INS_INSTALL, P1_INSTALL_FOR_LOAD, 0x00,
                 install_for_load_data(package_aid, sd_aid), what="INSTALL [for load]")
    for p1, p2, block in load_blocks(image, block_size):
        session.send(conn, INS_LOAD, p1, p2, block, what="LOAD block %d" % p2)
    session.send(conn, INS_INSTALL, P1_INSTALL_AND_MAKE_SELECTABLE, 0x00,
                 install_data(package_aid, applet_aid, instance_aid, privileges, install_params),
                 what="INSTALL [for install and make selectable]")

    entry = find_aid(session, conn, instance_aid)
    if entry is None:
        raise DataError("INSTALL succeeded but instance %s is not listed" % _hx(instance_aid))
    return {
        "package_aid": _hx(package_aid),
        "applet_aid": _hx(applet_aid),
        "instance_aid": _hx(instance_aid),
        "cap_version": info.get("cap_version"),
        "length": info["length"],
        "blocks": blocks,
        "entry": entry,
    }
