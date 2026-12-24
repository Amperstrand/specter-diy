"""The send loop shared by the SCP02 and SCP03 sessions.

A session wraps one command at a time and advances its chaining state
when it wraps, exactly as the reference implementation does: the MAC of
command n is the chaining input of command n+1 whatever the card
answered to command n.

A session ends when the card rejects a MAC (69 82) or does not
answer: the chaining state on the card is then unknown, and no
further command is sent on it. Any other status word means the card
accepted the MAC and refused the command; the session stays usable.
"""

from .apdu import INS_EXTERNAL_AUTHENTICATE, expect, expect_sw
from .errors import CardError, ProtocolError, TransportError

LEVEL_C_MAC = 0x01
SW_MAC_REJECTED = (0x69, 0x82)


class SecureSession:
    """Subclasses provide _wrap(ins, p1, p2, data, le) -> APDU bytes."""

    LEVEL_C_MAC = LEVEL_C_MAC
    authenticated = False

    def external_authenticate(self, conn, cryptogram):
        """The one command MACed from the all-zero chaining value. Sent
        with Le 256, as the reference sends it."""
        if self.authenticated:
            raise ProtocolError("EXTERNAL AUTHENTICATE already sent")
        apdu = self._wrap(INS_EXTERNAL_AUTHENTICATE, self.LEVEL_C_MAC, 0x00, cryptogram, 256)
        self.authenticated = True
        try:
            expect(conn, apdu, "EXTERNAL AUTHENTICATE")
        except Exception:
            self.authenticated = False
            raise

    def _exchange(self, conn, ins, p1, p2, data, le, what, ok_sw):
        if not self.authenticated:
            raise ProtocolError("secure channel is not open")
        try:
            return expect_sw(conn, self._wrap(ins, p1, p2, data, le), what, ok_sw)
        except TransportError:
            self.authenticated = False
            raise
        except CardError as e:
            if (e.sw1, e.sw2) == SW_MAC_REJECTED:
                self.authenticated = False
            raise

    def send(self, conn, ins, p1, p2, data=b"", le=256, what="command", ok_sw=()):
        """Send one MACed command and return its response data."""
        return self._exchange(conn, ins, p1, p2, data, le, what, ok_sw)[0]

    def send_sw(self, conn, ins, p1, p2, data=b"", le=256, what="command", ok_sw=()):
        """send() for callers that must branch on the status word."""
        return self._exchange(conn, ins, p1, p2, data, le, what, ok_sw)
