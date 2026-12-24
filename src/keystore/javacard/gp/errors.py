"""Exceptions of the GlobalPlatform module."""


class GPError(Exception):
    """Base class: anything this module raises on purpose."""


class TransportError(GPError):
    """The reader, not the card, failed (no card, link error)."""


class CardError(GPError):
    """The card answered with a status word the command did not allow.

    sw1, sw2 and what are kept as attributes so callers can branch.
    The base constructor is deliberately not called: this MicroPython
    does not expose it. str() goes through __str__ on either Python.
    """

    def __init__(self, what, sw1, sw2):
        self.what = what
        self.sw1 = sw1
        self.sw2 = sw2

    def __str__(self):
        text = SW_TEXT.get((self.sw1 << 8) | self.sw2, "")
        return "%s: SW=%02X%02X%s" % (self.what, self.sw1, self.sw2, " " + text if text else "")


class DataError(GPError):
    """The card answered in a shape this module refuses to interpret."""


class IdentityError(GPError):
    """The card is not one this module may authenticate to."""


class BudgetExhausted(GPError):
    """The persistent attempt budget for this card is used up."""


class AuthError(GPError):
    """The secure channel did not come up. The attempt is spent.

    Never retried automatically: on this card family every INITIALIZE
    UPDATE is budget-bearing.
    """


class ProtocolError(GPError):
    """A session was used in an order the protocol does not allow."""


def sw_text(sw1, sw2):
    return SW_TEXT.get((sw1 << 8) | sw2, "")


SW_TEXT = {
    0x6A82: "file or application not found",
    0x6A80: "incorrect values in command data",
    0x6A86: "incorrect P1 P2",
    0x6A87: "Lc inconsistent with P1 P2",
    0x6A88: "referenced data not found",
    0x6A81: "function not supported",
    0x6982: "security status not satisfied",
    0x6983: "authentication method blocked",
    0x6985: "conditions of use not satisfied",
    0x6700: "wrong length",
    0x6300: "verification failed",
    0x6310: "more data available",
    0x6F00: "card specific error",
}
