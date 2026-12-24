"""DELETE: remove an application or a load file.

80 E4 00 <P2> Lc 4F <len> AID 00 with P2 80 to also delete what
depends on the target (the applets and modules of a load file).
Reference: GlobalPlatformPro GPSession.deleteAID.
"""

from binascii import hexlify
from .apdu import INS_DELETE, check_aid
from .errors import DataError
from .registry import find_aid

P2_DELETE_RELATED = 0x80


def delete_data(aid):
    return b"\x4F" + bytes([len(check_aid(aid, "AID to delete"))]) + bytes(aid)


def delete_apdu(aid, related=True):
    data = delete_data(aid)
    return bytes([0x80, INS_DELETE, 0x00, P2_DELETE_RELATED if related else 0x00, len(data)]) + data + b"\x00"


def delete(session, conn, aid, related=True):
    """Delete one AID. Refuses an AID that is not on the card: nothing
    is sent. Returns True when the card accepted."""
    aid = check_aid(aid, "AID to delete")
    if find_aid(session, conn, aid) is None:
        raise DataError("AID %s is not on the card" % hexlify(aid).decode().upper())
    session.send(conn, INS_DELETE, 0x00, P2_DELETE_RELATED if related else 0x00, delete_data(aid),
                 what="DELETE")
    if find_aid(session, conn, aid) is not None:
        raise DataError("DELETE accepted but AID %s is still listed" % hexlify(aid).decode().upper())
    return True
