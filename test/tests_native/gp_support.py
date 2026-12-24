"""Host-only support for the GlobalPlatform tests.

Two things the MicroPython test run does not have: a real AES behind
the ucryptolib stub, and a card. The card here is a model written
against the specification with the crypto done by pycryptodome, so it
is an independent check of the pure-Python DES and the ucryptolib AES
paths in the firmware code.

Keys in tests that use this module are synthetic test keys.
"""
import hmac
import sys

try:
    from Crypto.Cipher import AES, DES, DES3
    from Crypto.Hash import CMAC
    HAVE_PYCRYPTODOME = True
except ImportError:  # the model of the card needs it; those tests then skip
    HAVE_PYCRYPTODOME = False

ISD = bytes.fromhex("A000000151000000")
ZERO8 = b"\x00" * 8
ZERO16 = b"\x00" * 16
MAX_LOAD = 65536


def install_real_aes():
    """Give the ucryptolib stub a working aes(). Call before the firmware
    module keystore.javacard.gp is imported. True when it could."""
    try:
        from Crypto.Cipher import AES as _AES
    except ImportError:
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        except ImportError:
            return False

        class _A(object):
            def __init__(self, key, mode, iv=None):
                self._c = Cipher(algorithms.AES(key), modes.ECB()).encryptor()

            def encrypt(self, data):
                return self._c.update(data)

            def decrypt(self, data):
                raise NotImplementedError
    else:
        class _A(object):
            def __init__(self, key, mode, iv=None):
                self._c = _AES.new(key, _AES.MODE_ECB)

            def encrypt(self, data):
                return self._c.encrypt(data)

            def decrypt(self, data):
                return self._c.decrypt(data)

    stub = sys.modules.get("ucryptolib")
    if stub is None:
        import types
        stub = types.ModuleType("ucryptolib")
        sys.modules["ucryptolib"] = stub
    stub.aes = lambda key, mode, iv=None: _A(key, mode, iv)
    return True


# ---- card-side crypto (independent of the code under test) ----

def _pad(data):
    n = 8 - len(data) % 8
    return data + b"\x80" + b"\x00" * (n - 1)


def _full_mac(key, data):
    return DES3.new(key, DES3.MODE_CBC, ZERO8).encrypt(_pad(data))[-8:]


def _retail_mac(key, data, icv):
    padded = _pad(data)
    if len(padded) > 8:
        icv = DES.new(key[:8], DES.MODE_CBC, icv).encrypt(padded[:-8])[-8:]
    return DES3.new(key, DES3.MODE_CBC, icv).encrypt(padded[-8:])[-8:]


def _derive02(master, const, seq):
    # 3DES-CBC from a zero IV over const | sequence | zeros: the second
    # block is chained, so this is not two ECB blocks
    return DES3.new(master, DES3.MODE_CBC, ZERO8).encrypt(const + seq + b"\x00" * 12)


def _kdf(key, const, context, bits):
    a = b"\x00" * 11 + bytes([const, 0x00]) + bits.to_bytes(2, "big")
    out = b""
    for i in range(1, (bits + 127) // 128 + 1):
        out += CMAC.new(key, a + bytes([i]) + context, ciphermod=AES).digest()
    return out[:bits // 8]


def _cmac(key, msg):
    return CMAC.new(key, msg, ciphermod=AES).digest()


def _len(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x100:
        return bytes([0x81, n])
    return bytes([0x82, n >> 8, n & 0xFF])


def _tlv(tag, value):
    tag_bytes = bytes([tag]) if tag < 0x100 else tag.to_bytes(2, "big")
    return tag_bytes + _len(len(value)) + value


def _aid_field(aid):
    return bytes([len(aid)]) + aid


class Refused(Exception):
    def __init__(self, sw1, sw2):
        Exception.__init__(self, "%02X%02X" % (sw1, sw2))
        self.sw = (sw1, sw2)


class VirtualCard(object):
    """A GlobalPlatform card with a card manager: SCP02 and SCP03, C-MAC
    level. Keeps every APDU it received in self.log."""

    def __init__(self, cplc_value, keysets, challenge_len=8, status_block=0, retries=2, i=0):
        """keysets: {key_version: {"scp": 2 or 3, "enc": 16 bytes, "mac": 16 bytes}}
        status_block: bytes per GET STATUS answer before 63 10 (0 = all)
        retries: wrong host cryptograms tolerated before the card locks"""
        self.cplc = bytes(cplc_value)
        self.keysets = keysets
        self.challenge_len = challenge_len
        self.status_block = status_block
        self.retries = retries
        self.i = i
        self.entries = [{"aid": ISD, "kind": "isd", "lifecycle": 0x01, "sd": ISD,
                         "priv": b"", "version": (2, 3), "package": None}]
        self.log = []
        self.seq = 0x1234
        self.pending = None
        self.session = None
        self.loading = None
        self.fail = {}
        self.selected = None
        self._more = False
        self._status_pos = 0

    # helpers for tests
    def sent(self, ins=None):
        return [a for a in self.log if ins is None or a[1] == ins]

    def add_app(self, aid, package=None, lifecycle=0x07):
        """An application. 07 is SELECTABLE: installed and made selectable,
        the only INSTALL for install this card answers."""
        self.entries.append({"aid": bytes(aid), "kind": "app", "lifecycle": lifecycle, "sd": ISD,
                             "priv": b"\x00", "version": (1, 0), "package": package})
        return self

    def aids(self, kind):
        return sorted(e["aid"] for e in self.entries if e["kind"] == kind)

    # the connection interface
    def transmit(self, apdu):
        apdu = bytes(apdu)
        self.log.append(apdu)
        cla, ins, p1, p2 = apdu[0], apdu[1], apdu[2], apdu[3]
        data = apdu[5:5 + apdu[4]] if len(apdu) > 5 else b""
        if ins in self.fail and self.fail[ins]["left"] > 0:
            self.fail[ins]["left"] -= 1
            # a card checks the MAC before it runs the command, so the
            # injected failure happens after the chaining state moved on
            if cla == 0x84 and self.session is not None and ins not in (0x50, 0x82):
                try:
                    self._verify_mac(self.session, cla, ins, p1, p2, data)
                except Refused:
                    pass
            return [b"", self.fail[ins]["sw"][0], self.fail[ins]["sw"][1]]
        handler = {0xA4: self._select, 0xCA: self._get_data, 0x50: self._init_update,
                   0x82: self._ext_auth, 0xF2: self._get_status, 0xE6: self._install,
                   0xE8: self._load, 0xE4: self._delete}.get(ins)
        if handler is None:
            return [b"", 0x6D, 0x00]
        self._more = False
        try:
            out = handler(cla, p1, p2, data)
        except Refused as e:
            return [b"", e.sw[0], e.sw[1]]
        if self._more:
            return [out, 0x63, 0x10]
        return [out, 0x90, 0x00]

    def _select(self, cla, p1, p2, data):
        if cla != 0x00 or p1 != 0x04 or p2 != 0x00 or not 5 <= len(data) <= 16:
            raise Refused(0x6A, 0x86)
        aid = data
        if aid != ISD and aid not in self.aids("app"):
            self.selected = None
            raise Refused(0x6A, 0x82)
        self.selected = aid
        return b""

    def _get_data(self, cla, p1, p2, data):
        if (p1, p2) == (0x9F, 0x7F):
            return b"\x9F\x7F" + _len(len(self.cplc)) + self.cplc
        raise Refused(0x6A, 0x88)

    def _init_update(self, cla, p1, p2, data):
        keys = self.keysets.get(p1)
        if keys is None:
            raise Refused(0x6A, 0x88)
        if self.retries <= 0:
            raise Refused(0x69, 0x83)
        host = data
        ch_len = 6 if keys["scp"] == 2 else self.challenge_len
        card = bytes(range(0x88, 0x88 + ch_len))
        self.pending = None
        if keys["scp"] == 2:
            if len(host) != 8:
                raise Refused(0x67, 0x00)
            self.seq = (self.seq + 1) & 0xFFFF
            seq = self.seq.to_bytes(2, "big")
            # the card challenge is the sequence counter followed by six random
            # bytes; both cryptograms are computed over all eight of them
            challenge = seq + card
            pending = {"scp": 2, "s_enc": _derive02(keys["enc"], b"\x01\x82", seq),
                       "s_mac": _derive02(keys["mac"], b"\x01\x01", seq), "icv": ZERO8,
                       "mac_len": 8, "host": host, "card": challenge}
            card_crypto = _full_mac(pending["s_enc"], host + challenge)
            response = b"\x00" * 10 + bytes([p1, 2]) + challenge + card_crypto
        else:
            s16 = len(host) == 16
            if len(host) not in (8, 16) or s16 != (self.challenge_len == 16):
                raise Refused(0x67, 0x00)
            context = host + card
            pending = {"scp": 3, "s_enc": _kdf(keys["enc"], 0x04, context, 128),
                       "s_mac": _kdf(keys["mac"], 0x06, context, 128), "cv": ZERO16,
                       "mac_len": len(host), "host": host, "card": card}
            card_crypto = _kdf(pending["s_mac"], 0x00, context, 128 if s16 else 64)
            response = b"\x00" * 10 + bytes([p1, 3, self.i | (0x01 if s16 else 0x00)]) + card + card_crypto
        self.pending = pending
        return response

    def _host_cryptogram(self, s):
        if s["scp"] == 2:
            return _full_mac(s["s_enc"], s["card"] + s["host"])
        return _kdf(s["s_mac"], 0x01, s["host"] + s["card"], 128 if s["mac_len"] == 16 else 64)

    def _verify_mac(self, s, cla, ins, p1, p2, data):
        """Strip and check the C-MAC of a command; returns the payload.
        Advances the chaining state whatever the outcome, like a card."""
        if cla != 0x84:
            raise Refused(0x69, 0x82)
        mac = data[-s["mac_len"]:]
        payload = data[:-s["mac_len"]]
        header = bytes([0x84, ins, p1, p2, len(data)])
        if s["scp"] == 2:
            expected = _retail_mac(s["s_mac"], header + payload, s["icv"])
            s["icv"] = DES.new(s["s_mac"][:8], DES.MODE_ECB).encrypt(expected)
        else:
            expected = _cmac(s["s_mac"], s["cv"] + header + payload)
            s["cv"] = expected
        if not hmac.compare_digest(expected[:s["mac_len"]], mac):
            raise Refused(0x69, 0x82)
        return payload

    def _ext_auth(self, cla, p1, p2, data):
        if self.pending is None:
            raise Refused(0x69, 0x86)
        pending = self.pending
        self.pending = None
        payload = self._verify_mac(pending, cla, 0x82, p1, p2, data)
        if p1 != 0x01 or p2 != 0x00 or payload != self._host_cryptogram(pending):
            # wrong keys: one try burned
            self.retries -= 1
            if self.retries > 0:
                raise Refused(0x63, self.retries)
            raise Refused(0x69, 0x83)
        self.session = pending
        return b""

    def _needs_session(self, cla, ins, p1, p2, data):
        if self.session is None:
            raise Refused(0x69, 0x82)
        return self._verify_mac(self.session, cla, ins, p1, p2, data)

    def _get_status(self, cla, p1, p2, data):
        # MACed inside a session (the MAC is checked first); the model
        # also answers a plain query, as cards with an open policy do
        payload = self._needs_session(cla, 0xF2, p1, p2, data) if cla == 0x84 else data
        if payload != b"\x4F\x00":
            raise Refused(0x67, 0x00)
        kinds = {0x80: ("isd",), 0x40: ("app",), 0x20: ("loadfile",), 0x10: ("loadfile",)}[p1 & 0xF0]
        response = b""
        for entry in self.entries:
            if entry["kind"] in kinds:
                body = _tlv(0x4F, entry["aid"]) + _tlv(0x9F70, bytes([entry["lifecycle"]]))
                if entry["kind"] == "app":
                    body += _tlv(0xC5, entry["priv"]) + _tlv(0xCC, entry["sd"])
                body += _tlv(0xCE, bytes(entry["version"]))
                response += _tlv(0xE3, body)
        block = self.status_block or len(response) or 1
        chunks = [response[i:i + block] for i in range(0, len(response), block)] or [b""]
        index = self._status_pos + 1 if p2 & 0x01 else 0
        if index >= len(chunks):
            raise Refused(0x6A, 0x86)
        self._status_pos = index
        self._more = index < len(chunks) - 1
        return chunks[index]

    def _install(self, cla, p1, p2, data):
        payload = self._needs_session(cla, 0xE6, p1, p2, data)
        n = payload[0]
        package = payload[1:1 + n]
        pos = 1 + n
        if p1 == 0x02:
            m = payload[pos]
            sd = payload[pos + 1:pos + 1 + m]
            # hash length, load parameters length, token length: five fields, as the reference
            # sends them. A card that reads the field strictly refuses a shorter one with 6A80.
            if sd != ISD or payload[pos + 1 + m:] != b"\x00\x00\x00":
                raise Refused(0x6A, 0x80)
            if package in self.aids("loadfile") or self.loading:
                raise Refused(0x6A, 0x89)
            self.loading = {"aid": package, "data": b"", "block": -1}
            return b""
        if p1 == 0x0C:
            m = payload[pos]
            applet = payload[pos + 1:pos + 1 + m]
            pos += 1 + m
            m = payload[pos]
            instance = payload[pos + 1:pos + 1 + m]
            pos += 1 + m
            k = payload[pos]
            priv = payload[pos + 1:pos + 1 + k]
            pos += 1 + k
            if len(priv) != 3:
                # the reference sends three bytes, zero-closed; a J3R180 answers 6A80 to a shorter one
                raise Refused(0x6A, 0x80)
            params = payload[pos + 1:pos + 1 + payload[pos]]
            pos += 1 + payload[pos]
            if (package not in self.aids("loadfile") or len(params) < 2
                    or params[:1] != b"\xC9" or applet not in self.applets_of(package)
                    or payload[pos:] != b"\x00"):     # the token length closes the data field
                raise Refused(0x6A, 0x80)
            if instance in [e["aid"] for e in self.entries]:
                raise Refused(0x6A, 0x89)
            self.add_app(instance, package=package)
            return b""
        raise Refused(0x6A, 0x86)

    def applets_of(self, package):
        entry = [e for e in self.entries if e["aid"] == package and e["kind"] == "loadfile"]
        return entry[0]["applets"] if entry else []

    def _load(self, cla, p1, p2, data):
        payload = self._needs_session(cla, 0xE8, p1, p2, data)
        if self.loading is None or p2 != self.loading["block"] + 1:
            raise Refused(0x6A, 0x86)
        self.loading["block"] = p2
        self.loading["data"] += payload
        if p1 & 0x80:
            block = self.loading["data"]
            self.loading = None
            if block[0] != 0xC4:
                raise Refused(0x6A, 0x80)
            n = 1
            length = block[1]
            if length >= 0x80:
                n = 1 + (length & 0x7F)
                length = int.from_bytes(block[2:2 + (length & 0x7F)], "big")
            image = block[1 + n:]
            if len(image) != length or len(image) > MAX_LOAD:
                raise Refused(0x6A, 0x84)
            # Header: tag, size, magic, 6 bytes, AID length, AID
            aid = image[13:13 + image[12]]
            self.entries.append({"aid": aid, "kind": "loadfile", "lifecycle": 0x01, "sd": ISD,
                                 "priv": b"", "version": (1, 0), "package": None, "applets": self._applets_in(image)})
        return b""

    @staticmethod
    def _applets_in(image):
        pos = 0
        while pos + 3 <= len(image):
            tag = image[pos]
            size = int.from_bytes(image[pos + 1:pos + 3], "big")
            body = image[pos + 3:pos + 3 + size]
            if tag == 3:
                out = []
                i = 1
                for _ in range(body[0]):
                    out.append(body[i + 1:i + 1 + body[i]])
                    i += 1 + body[i] + 2
                return out
            pos += 3 + size
        return []

    def _delete(self, cla, p1, p2, data):
        payload = self._needs_session(cla, 0xE4, p1, p2, data)
        if p1 != 0x00 or payload[0] != 0x4F or len(payload) != payload[1] + 2:
            raise Refused(0x67, 0x00)
        aid = payload[2:]
        entry = [e for e in self.entries if e["aid"] == aid]
        if not entry or entry[0]["kind"] == "isd":
            raise Refused(0x6A, 0x88)
        gone = [e for e in self.entries if e["aid"] == aid or (p2 & 0x80 and e["package"] == aid)]
        self.entries = [e for e in self.entries if e not in gone]
        return b"".join(_tlv(0x4F, e["aid"]) for e in gone)
