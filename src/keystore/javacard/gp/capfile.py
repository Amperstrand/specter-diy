"""A CAP load image: the bytes a LOAD sends.

A CAP file is a ZIP (a .jar) of components; what the card receives is
those components concatenated in load-file order, each with its own
header of tag and size. The image starts with the Header component,
whose first four bytes are the CAP magic, so a ZIP, a plain .class
file or garbage is recognised before anything is transmitted.

The host tool tools/gp/capimage.py builds an image from a ZIP, in the
same order and with the same bytes the reference implementation loads.
This module only checks an image and reads the AIDs out of it.
"""

from binascii import hexlify
from .errors import DataError
from .apdu import check_aid

MAGIC = (b"\xDE\xCA\xFF\xED", b"\xDE\xCA\xFF\xC0")

# Component tags as the JavaCard SDK numbers them
# (com.sun.javacard.jcasm.cap.Component) and as the card expects them.
TAG_HEADER = 0x01
TAG_DIRECTORY = 0x02
TAG_APPLET = 0x03
TAG_IMPORT = 0x04
TAG_CONSTANT_POOL = 0x05
TAG_CLASS = 0x06
TAG_METHOD = 0x07
TAG_STATIC_FIELD = 0x08
TAG_REF_LOCATION = 0x09
TAG_EXPORT = 0x0A
TAG_DESCRIPTOR = 0x0B
TAG_DEBUG = 0x0C

# What a card loads. Descriptor, Debug and anything else (such as the
# StaticResource of a CAP 3 file) stay out of the image.
LOADABLE = (TAG_HEADER, TAG_DIRECTORY, TAG_APPLET, TAG_IMPORT, TAG_CONSTANT_POOL, TAG_CLASS,
            TAG_METHOD, TAG_STATIC_FIELD, TAG_REF_LOCATION, TAG_EXPORT)


def parse_image(image):
    """Check a load image and return what it declares:
    {'package_aid', 'applet_aids', 'length', 'cap_version'}.

    Fails closed on: not starting with a Header component, a wrong
    magic or CAP version, a repeated or not loadable component, a
    size that does not add up, trailing bytes, or no package AID.

    The order of the components after the Header is not checked: the
    reference loads them in load-file order, which differs from the
    order they have in the CAP file's ZIP.
    """
    image = bytes(image)
    info = {"package_aid": None, "applet_aids": [], "length": len(image)}
    offset = 0
    last_tag = 0
    seen = set()
    while offset < len(image):
        if offset + 3 > len(image):
            raise DataError("CAP image: truncated component header at %d" % offset)
        tag = image[offset]
        size = (image[offset + 1] << 8) | image[offset + 2]
        body = image[offset + 3:offset + 3 + size]
        if len(body) != size:
            raise DataError("CAP image: component %02X runs past the end" % tag)
        if last_tag == 0 and tag != TAG_HEADER:
            raise DataError("not a CAP image: starts with component %02X, not Header" % tag)
        if tag not in LOADABLE:
            raise DataError("CAP image: component %02X is not loaded, strip it first" % tag)
        if tag in seen:
            raise DataError("CAP image: component %02X appears twice" % tag)
        seen.add(tag)
        if tag == TAG_HEADER:
            _parse_header(body, info)
        elif tag == TAG_APPLET:
            _parse_applets(body, info)
        last_tag = tag
        offset += 3 + size
    if info["package_aid"] is None:
        raise DataError("CAP image has no Header component")
    return info


def _parse_header(body, info):
    """Header component body, as the reference reads it: magic (4) |
    CAP minor | CAP major | flags | package version minor | package
    version major | package AID length | package AID."""
    if len(body) < 14:
        raise DataError("CAP image: Header component too short")
    if body[0:4] not in MAGIC:
        raise DataError("not a CAP image: Header magic is %s" % hexlify(body[0:4]).decode())
    if body[5] != 2 or body[4] not in (1, 2):
        raise DataError("CAP image: CAP version %d.%d is not one this module loads (2.1, 2.2)"
                        % (body[5], body[4]))
    aid_len = body[9]
    aid = body[10:]
    if len(aid) != aid_len:
        raise DataError("CAP image: package AID length %d does not fit the Header" % aid_len)
    info["package_aid"] = check_aid(aid, "CAP package AID")
    info["cap_version"] = "%d.%d" % (body[5], body[4])


def _parse_applets(body, info):
    """Applet component body: count, then per applet AID length, AID,
    install method offset (2)."""
    if not body:
        raise DataError("CAP image: empty Applet component")
    count = body[0]
    pos = 1
    for _ in range(count):
        if pos >= len(body):
            raise DataError("CAP image: Applet component is truncated")
        aid_len = body[pos]
        pos += 1
        aid = body[pos:pos + aid_len]
        pos += aid_len + 2
        info["applet_aids"].append(check_aid(aid, "CAP applet AID"))
    if pos != len(body):
        raise DataError("CAP image: %d unaccounted bytes in the Applet component" % (len(body) - pos))
