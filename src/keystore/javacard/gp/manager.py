"""The card manager: the only module that opens a secure channel.

Two entry points, one of them free:

  GPManager.identify()          zero-risk: SELECT the card manager and
                                read the CPLC. No key, no attempt.
  GPManager.open(ledger_entry)  one authentication. Returns an
                                AuthenticatedCard, or raises. Never
                                retries, never loops.

The ledger entry is handed in at call time, built from the bench
ledger for the one card that is meant to be in the slot:

    {"registry_key": "1234ABCD/0001",   # CPLC ICF serial / batch
     "scp": 2,                           # 2 or 3
     "key_version": 0xFF,
     "keys": {"enc": b"..." x16, "mac": b"..." x16},
     "challenge_len": 8,                 # SCP03 only: 8 or 16
     "isd_aid": b"...",                  # optional
     "attempts_cap": 1}                  # optional

The gate is: the card's CPLC must equal the entry's registry key, and
the card must have attempts left. Both are checked before any
budget-bearing command is built. A card that is not in the ledger is
refused without a single secure-channel byte going out.
"""

from binascii import hexlify
from .apdu import check_aid, expect, select_aid_apdu
from . import scp02, scp03
from .budget import DEFAULT_CAP, MemoryAttemptStore
from .cplc import get_cplc_apdu, parse_cplc
from .deleter import delete as _delete
from .errors import AuthError, DataError, IdentityError, ProtocolError
from .loader import install as _install
from .registry import format_registry, list_registry

ISD_AID = b"\xA0\x00\x00\x01\x51\x00\x00\x00"  # A000000151000000

# scp id: (module: builders and parser, session class)
_SESSIONS = {2: (scp02, scp02.SCP02Session), 3: (scp03, scp03.SCP03Session)}


def _default_challenge(n):
    from rng import get_random_bytes
    return get_random_bytes(n)


def _hx(data):
    return hexlify(data).decode().upper()


class AuthenticatedCard:
    """One open session on one card. Dies with close()."""

    def __init__(self, session, conn, registry_key):
        self._session = session
        self._conn = conn
        self.registry_key = registry_key

    def _live(self):
        if not self._session.authenticated:
            raise ProtocolError("this session is closed")
        return self._session

    def status(self):
        """ISD, applications and load files as a dict of entry dicts."""
        return list_registry(self._live(), self._conn)

    def format_status(self):
        return format_registry(self.status())

    def delete(self, aid, related=True):
        return _delete(self._live(), self._conn, aid, related)

    def install(self, image, sd_aid=None, **kwargs):
        """Load a CAP image and make one applet selectable."""
        return _install(self._live(), self._conn, image, sd_aid or ISD_AID, **kwargs)

    def close(self):
        self._session.authenticated = False
        for name in ("s_enc", "s_mac", "s_rmac"):
            if getattr(self._session, name, None) is not None:
                setattr(self._session, name, b"\x00" * 16)
        self._session.icv = b"\x00" * 8
        self._session.chaining_value = b"\x00" * 16


class GPManager:
    def __init__(self, conn, store=None, challenge_bytes=None):
        """conn: a connection with transmit(). store: an AttemptStore.
        challenge_bytes(n): source of the host challenge, the firmware
        RNG unless a test injects one."""
        self._conn = conn
        self._store = store or MemoryAttemptStore()
        self._challenge = challenge_bytes or _default_challenge

    def identify(self, isd_aid=ISD_AID):
        """Zero-risk: which card is this? SELECT the card manager, read
        the CPLC. Raises CardError if either is refused."""
        expect(self._conn, select_aid_apdu(isd_aid), "SELECT card manager")
        data = expect(self._conn, get_cplc_apdu(), "GET DATA CPLC")
        return parse_cplc(data)

    def open(self, entry):
        """Authenticate once to the card the entry describes."""
        for field in ("registry_key", "scp", "keys"):
            if field not in entry:
                raise DataError("ledger entry lacks '%s'" % field)
        found = _SESSIONS.get(entry["scp"])
        if found is None:
            raise DataError("ledger entry has scp %r, this module speaks 2 or 3" % (entry["scp"],))
        isd_aid = check_aid(entry.get("isd_aid") or ISD_AID, "ISD AID")
        identity = self.identify(isd_aid)
        if identity["registry_key"] != entry["registry_key"].upper():
            raise IdentityError("card %s is not ledger entry %s: refusing"
                                % (identity["registry_key"], entry["registry_key"]))
        # From here on the attempt is spent, whatever happens.
        self._store.consume(identity["registry_key"], entry.get("attempts_cap", DEFAULT_CAP))
        try:
            n = entry.get("challenge_len", 8)
            host_challenge = bytes(self._challenge(n))
            module, session_class = found
            session = session_class(entry["keys"], host_challenge)
            resp = expect(self._conn, module.build_initialize_update(entry.get("key_version", 0), host_challenge),
                          "INITIALIZE UPDATE")
            parsed = module.parse_initialize_update(resp)
            if entry.get("key_version") is not None and parsed["key_version"] != entry["key_version"]:
                raise AuthError("card answered with key version %02X, the ledger says %02X"
                                % (parsed["key_version"], entry["key_version"]))
            host_cryptogram = session.start(parsed)
            session.external_authenticate(self._conn, host_cryptogram)
        except AuthError:
            raise
        except DataError as e:
            raise AuthError("%s (attempt spent)" % str(e))
        except Exception as e:
            raise AuthError("%s (attempt spent)" % str(e))
        return AuthenticatedCard(session, self._conn, identity["registry_key"])
