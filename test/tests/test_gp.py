"""GlobalPlatform card manager: portable tests (MicroPython and CPython).

Known answers for the crypto come from the reference code path:
the same classes and arguments GlobalPlatformPro uses (JCE and
BouncyCastle), run on a host, generator in test/tools/GpKat.java.
Every key here is a synthetic test key from that file.
"""
from unittest import TestCase
from binascii import unhexlify

from keystore.javacard.gp import aes_cmac, apdu, budget, capfile, cplc, deleter, des, loader, manager, registry, scp02, scp03
from keystore.javacard.gp.errors import (AuthError, BudgetExhausted, CardError, DataError, IdentityError,
                                         ProtocolError, TransportError)


def h(hex_string):
    return unhexlify(hex_string.replace(" ", ""))


def need_aes(test):
    """True when ucryptolib does real AES here. Otherwise skip (or, on a
    unittest without skipping, signal False)."""
    probe = b"\x00" * 16
    try:
        out = aes_cmac._aes_ecb_encrypt(bytes(range(16)), probe)
    except Exception:
        out = None
    if out == h("c6a13b37878f5b826f4f8162a1c8d879"):
        return True
    skip = getattr(test, "skipTest", None)
    if skip is not None:
        skip("ucryptolib has no real AES here")
    return False


# Synthetic test keys (GpKat.java). Not anyone's card key.
KEYS02 = {"enc": h("101112131415161718191A1B1C1D1E1F"), "mac": h("202122232425262728292A2B2C2D2E2F"),
          "rmac": h("303132333435363738393A3B3C3D3E3F"), "dek": h("404142434445464748494A4B4C4D4E4F")}
KEYS03 = {"enc": h("000102030405060708090A0B0C0D0E0F"), "mac": h("101112131415161718191A1B1C1D1E1F"),
          "rmac": h("202122232425262728292A2B2C2D2E2F")}
HOST_CHALLENGE = h("0011223344556677")
CARD_CHALLENGE = h("8899AABBCCDDEEFF")

SCP02_0001 = {"s_enc": "57bb5291e538b541a771e6693732d676", "s_mac": "18f31e8adb5d1e9557793d8948393f0c",
              "s_rmac": "712b8af20ecdf1e932d94c3f1618cd93", "s_dek": "0e51fdf196141f227a57bd154012fd39",
              "card": "e915639f9d5d3d13", "host": "1028f77e529168bc", "ext": "efca9f197c45edc5",
              "icv1": "2191be58a76326ca", "get_status": "e9eaf1f4aca64dcd", "load": "671cc0c5cb86d5f9"}
SCP02_1234 = {"s_enc": "7b71f05d555dbad0ab4367956234dec4", "s_mac": "7b0c4e9c8c7eb28aa95661eae73f93d2",
              "s_rmac": "569881e0a08fc78d46095f953ee8a051", "s_dek": "a4dd5fdd84f34329d033389998142d93",
              "card": "0c9a25b555d8517b", "host": "1b4e3559cb73686d", "ext": "22ed21ac76d0ef47",
              "icv1": "4fcbfcab4c521e3e", "get_status": "cea7acaf9fed7156", "load": "be1cb9d3acf13abd"}
SCP03 = {"s_enc": "1771157962a029c5435a1ac81d0b9806", "s_mac": "3e994a1f2eaf7182282b2e5ed3870b83",
         "s_rmac": "bc6e0ea54d1dcba33e661f1cd384c2bc", "card": "d71a889efcf709e8", "host": "75a94e14d36602f1",
         "ext": "59b4b602d900d6b3d9f59e2311ba25be", "get_status": "ea5ade88e2c4af29d2b621422e663c24"}
LOAD_BLOCK = h("C4021388DECAFFC00201B00B5111CB")
STATUS_DATA = h("4F00")


# An SCP02 card challenge is the sequence counter followed by six random
# bytes, and the reference vectors above were computed over all 8 of them
# (GpKat.java): for sequence counter 0001 the challenge is 0001 8899AABBCCDD.
SCP02_RANDOM = h("8899AABBCCDD")


def scp02_challenge(seq_hex):
    return h(seq_hex) + SCP02_RANDOM


def card_cryptogram02():
    """The reference's card cryptogram for sequence counter 0001."""
    return h(SCP02_0001["card"])


def scp02_response(card_cryptogram):
    return h("00000000000000000000") + bytes([0xFF, 0x02]) + scp02_challenge("0001") + card_cryptogram


class DesTests(TestCase):
    def test_single_des_published(self):
        # FIPS PUB 81 appendix B, and a second widely published pair.
        self.assertEqual(des.DES3(h("133457799BBCDFF1")).encrypt(h("0123456789ABCDEF")), h("85E813540F0AB405"))
        self.assertEqual(des.DES3(h("0E329232EA6D0D73")).encrypt(h("1122334455667788")).upper(), h("80A43903BFAA2E7C"))

    def test_triple_des_published(self):
        key = h("0123456789ABCDEF23456789ABCDEF01456789ABCDEF0123")
        for plain, cipher in [("5468652071756665", "f5fbaaf6fc24c952"), ("2062726F776E2066", "af95902cab98b5c9"),
                              ("6A756D706564206F", "5dd170048e940c04")]:
            self.assertEqual(des.DES3(key).encrypt(h(plain)), h(cipher))

    def test_two_key_equals_three_key(self):
        k1, k2 = h("0123456789ABCDEF"), h("23456789ABCDEF01")
        block = h("FEDCBA9876543210")
        self.assertEqual(des.DES3(k1 + k2).encrypt(block), des.DES3(k1 + k2 + k1).encrypt(block))

    def test_bad_sizes(self):
        for length in (0, 7, 15, 17, 32):
            self.assertRaises(ValueError, des.DES3, b"\x00" * length)
        self.assertRaises(ValueError, des.DES3(b"\x00" * 16).encrypt, b"\x00" * 7)
        self.assertRaises(ValueError, des.DES3(b"\x00" * 8).encrypt, b"\x00" * 9)

    def test_padding(self):
        self.assertEqual(des.pad80(b""), h("8000000000000000"))
        self.assertEqual(des.pad80(h("01")), h("0180000000000000"))
        self.assertEqual(des.pad80(h("0102030405060708")), h("01020304050607088000000000000000"))


class AesCmacTests(TestCase):
    """RFC 4493 test vectors, AES-128 key 2B7E1516..."""

    KEY = h("2B7E151628AED2A6ABF7158809CF4F3C")
    M = ("6BC1BEE22E409F96E93D7E117393172A", "AE2D8A571E03AC9C9EB76FAC45AF8E51",
         "30C81C46A35CE411E5FBC1191A0A52EF", "F69F2445DF4F9B17AD2B417BE66C3710")
    FORTY = M[0] + M[1] + "30C81C46A35CE411"

    def _mac(self, msg_hex):
        return aes_cmac.aes_cmac(self.KEY, h(msg_hex))

    def test_rfc4493(self):
        if not need_aes(self):
            return
        self.assertEqual(self._mac(""), h("bb1d6929e95937287fa37d129b756746"))
        self.assertEqual(self._mac(self.M[0]), h("070a16b46b4d4144f79bdd9dd04a287c"))
        # 40 bytes: not a multiple of 16 and longer than one block.
        self.assertEqual(self._mac(self.FORTY), h("dfa66747de9ae63030ca32611497c827"))
        self.assertEqual(self._mac("".join(self.M)), h("51f0bebf7e3b9d92fc49741779363cfe"))

    def test_subkey_cache_is_per_key(self):
        if not need_aes(self):
            return
        other = h("000102030405060708090A0B0C0D0E0F")
        self.assertNotEqual(self._mac(self.M[0]), aes_cmac.aes_cmac(other, h(self.M[0])))
        self.assertEqual(self._mac(self.M[0]), h("070a16b46b4d4144f79bdd9dd04a287c"))


class Scp02Tests(TestCase):
    def _session(self, seq_hex, vectors):
        seq = h(seq_hex)
        session = scp02.SCP02Session(KEYS02, HOST_CHALLENGE)
        session.s_enc = scp02.derive_session_key(KEYS02["enc"], scp02.CONST_ENC, seq)
        session.s_mac = scp02.derive_session_key(KEYS02["mac"], scp02.CONST_MAC, seq)
        return session

    def test_all_vectors(self):
        for seq, v in (("0001", SCP02_0001), ("1234", SCP02_1234)):
            session = self._session(seq, v)
            self.assertEqual(session.s_enc, h(v["s_enc"]))
            self.assertEqual(session.s_mac, h(v["s_mac"]))
            self.assertEqual(scp02.derive_session_key(KEYS02["mac"], scp02.CONST_RMAC, h(seq)), h(v["s_rmac"]))
            self.assertEqual(scp02.derive_session_key(KEYS02["dek"], scp02.CONST_DEK, h(seq)), h(v["s_dek"]))
            self.assertEqual(scp02.card_cryptogram(session.s_enc, HOST_CHALLENGE, scp02_challenge(seq)), h(v["card"]))
            host_crypto = scp02.host_cryptogram(session.s_enc, HOST_CHALLENGE, scp02_challenge(seq))
            self.assertEqual(host_crypto, h(v["host"]))
            apdu = session._wrap(0x82, 0x01, 0x00, host_crypto, 0)
            self.assertEqual(apdu, h("8482010010") + host_crypto + h(v["ext"]))
            self.assertEqual(session.icv, h(v["icv1"]))
            apdu = session._wrap(0xF2, 0x40, 0x02, STATUS_DATA, 256)
            self.assertEqual(apdu, h("84F240020A4F00") + h(v["get_status"]) + b"\x00")
            apdu = session._wrap(0xE8, 0x00, 0x00, LOAD_BLOCK, 256)
            self.assertEqual(apdu, bytes([0x84, 0xE8, 0x00, 0x00, len(LOAD_BLOCK) + 8]) + LOAD_BLOCK + h(v["load"]) + b"\x00")

    def test_start_verifies_card(self):
        for seq, v in (("0001", SCP02_0001), ("1234", SCP02_1234)):
            parsed = scp02.parse_initialize_update(
                h("00000000000000000000") + bytes([0xFF, 0x02]) + scp02_challenge(seq) + h(v["card"]))
            session = scp02.SCP02Session(KEYS02, HOST_CHALLENGE)
            self.assertEqual(session.start(parsed), h(v["host"]))
            self.assertEqual(session.s_enc, h(v["s_enc"]))
            self.assertIsNone(session._enc)
        for crypto in (b"\x00" * 8, scp02.card_cryptogram(h(SCP02_0001["s_enc"]), HOST_CHALLENGE, SCP02_RANDOM)):
            # no cryptogram at all, or one computed over the 6 random bytes without the counter
            parsed = scp02.parse_initialize_update(scp02_response(crypto))
            self.assertRaises(AuthError, scp02.SCP02Session(KEYS02, HOST_CHALLENGE).start, parsed)

    def test_build_and_parse(self):
        self.assertEqual(scp02.build_initialize_update(0xFF, HOST_CHALLENGE), h("8050FF0008001122334455667700"))
        parsed = scp02.parse_initialize_update(scp02_response(card_cryptogram02()))
        self.assertEqual(parsed["key_version"], 0xFF)
        self.assertEqual(parsed["scp"], 2)
        self.assertEqual(parsed["sequence_counter"], h("0001"))
        self.assertEqual(parsed["card_challenge"], h("0001") + SCP02_RANDOM)
        resp = scp02_response(card_cryptogram02())
        self.assertRaises(DataError, scp02.parse_initialize_update, resp[:-1])
        self.assertRaises(DataError, scp02.parse_initialize_update, resp + b"\x00")
        self.assertRaises(DataError, scp02.build_initialize_update, 0xFF, b"\x00" * 16)
        wrong = bytes([0]) * 10 + bytes([0xFF, 0x03]) + resp[12:]
        self.assertRaises(DataError, scp02.parse_initialize_update, wrong)

    def test_too_long_to_mac(self):
        session = self._session("0001", SCP02_0001)
        self.assertRaises(DataError, session._wrap, 0xE8, 0, 0, b"\x00" * 248, 0)

    def test_requires_external_authenticate_first(self):
        session = self._session("0001", SCP02_0001)

        class Conn(object):
            def transmit(self, apdu):
                return [b"", 0x90, 0x00]

        self.assertRaises(ProtocolError, session.send, Conn(), 0xF2, 0x40, 0x02, STATUS_DATA)
        session.external_authenticate(Conn(), h(SCP02_0001["host"]))
        self.assertRaises(ProtocolError, session.external_authenticate, Conn(), h(SCP02_0001["host"]))
        session.send(Conn(), 0xF2, 0x40, 0x02, STATUS_DATA)


class Scp03Tests(TestCase):
    def test_kdf_vectors(self):
        if not need_aes(self):
            return
        context = HOST_CHALLENGE + CARD_CHALLENGE
        self.assertEqual(scp03.kdf(KEYS03["enc"], scp03.CONST_ENC, context, 128), h(SCP03["s_enc"]))
        self.assertEqual(scp03.kdf(KEYS03["mac"], scp03.CONST_MAC, context, 128), h(SCP03["s_mac"]))
        self.assertEqual(scp03.kdf(KEYS03["rmac"], scp03.CONST_RMAC, context, 128), h(SCP03["s_rmac"]))
        self.assertEqual(scp03.kdf(h(SCP03["s_mac"]), 0x00, context, 64), h(SCP03["card"]))
        self.assertEqual(scp03.kdf(h(SCP03["s_mac"]), 0x01, context, 64), h(SCP03["host"]))

    def _response(self, i, card_crypto, card_challenge=CARD_CHALLENGE):
        return b"\x00" * 10 + bytes([0x02, 0x03, i]) + card_challenge + card_crypto

    def test_session(self):
        if not need_aes(self):
            return
        resp = scp03.parse_initialize_update(self._response(0x00, h(SCP03["card"])))
        session = scp03.SCP03Session(KEYS03, HOST_CHALLENGE)
        self.assertEqual(session.start(resp), h(SCP03["host"]))
        self.assertIsNone(session._enc)
        self.assertEqual(session.s_enc, h(SCP03["s_enc"]))
        apdu = session._wrap(0x82, 0x01, 0x00, h(SCP03["host"]), 0)
        self.assertEqual(apdu, h("8482010010") + h(SCP03["host"]) + h(SCP03["ext"][:16]))
        self.assertEqual(session.chaining_value, h(SCP03["ext"]))
        session._wrap(0xF2, 0x40, 0x02, STATUS_DATA, 256)
        self.assertEqual(session.chaining_value, h(SCP03["get_status"]))

    def test_parse_and_refusals(self):
        if not need_aes(self):
            return
        resp = scp03.parse_initialize_update(self._response(0x00, h(SCP03["card"])))
        self.assertFalse(resp["s16"])
        self.assertEqual(resp["card_cryptogram"], h(SCP03["card"]))
        s16 = b"\x00" * 10 + bytes([0x02, 0x03, 0x01]) + h("00112233445566778899AABBCCDDEEFF") * 2
        parsed = scp03.parse_initialize_update(s16)
        self.assertTrue(parsed["s16"])
        self.assertEqual(len(parsed["card_challenge"]), 16)
        self.assertEqual(len(parsed["card_cryptogram"]), 16)
        pseudo = self._response(0x10, h(SCP03["card"])) + h("000001")
        self.assertEqual(len(scp03.parse_initialize_update(pseudo)["card_cryptogram"]), 8)
        for bad in (self._response(0x10, h(SCP03["card"])), pseudo + b"\x00", self._response(0x00, h(SCP03["card"]))[:-1]):
            self.assertRaises(DataError, scp03.parse_initialize_update, bad)
        not03 = bytes([0]) * 10 + bytes([0x02, 0x02, 0x00]) + self._response(0x00, h(SCP03["card"]))[13:]
        self.assertRaises(DataError, scp03.parse_initialize_update, not03)
        self.assertRaises(DataError, scp03.build_initialize_update, 0x02, b"\x00" * 12)
        # the card wants 16-byte challenges, 8 were sent: refuse, do not retry
        session = scp03.SCP03Session(KEYS03, HOST_CHALLENGE)
        self.assertRaises(AuthError, session.start, scp03.parse_initialize_update(s16))
        self.assertRaises(AuthError, session.start,
                          scp03.parse_initialize_update(self._response(0x00, b"\x00" * 8)))

    def test_bad_keys(self):
        bad = {"enc": b"\x00" * 15, "mac": b"\x00" * 16}
        self.assertRaises(DataError, scp03.SCP03Session, bad, HOST_CHALLENGE)


class ApduTests(TestCase):
    def test_lengths(self):
        self.assertEqual(apdu.encode_length(0), b"\x00")
        self.assertEqual(apdu.encode_length(127), b"\x7f")
        self.assertEqual(apdu.encode_length(128), b"\x81\x80")
        self.assertEqual(apdu.encode_length(255), b"\x81\xff")
        self.assertEqual(apdu.encode_length(256), b"\x82\x01\x00")
        self.assertEqual(apdu.encode_length(65536), b"\x83\x01\x00\x00")

    def test_tlv(self):
        self.assertEqual(apdu.encode_tlv(0xC9, b""), h("C900"))
        self.assertEqual(apdu.encode_tlv(0xC4, b"\x01" * 200), h("C481C8") + b"\x01" * 200)
        tag, value, end = apdu.read_tlv(h("9F700103"))
        self.assertEqual((tag, value, end), (0x9F70, b"\x03", 4))
        tag, value, end = apdu.read_tlv(h("5F2010") + b"\x00" * 16)
        self.assertEqual((tag, len(value), end), (0x5F20, 16, 19))
        items = apdu.parse_all(h("4F05B00B5111CB9F700103C50100"))
        self.assertEqual(items[0], (0x4F, h("B00B5111CB")))
        self.assertEqual(apdu.find_tlv(items, 0x9F70), b"\x03")
        self.assertIsNone(apdu.find_tlv(items, 0xC5 + 1))
        for broken in (h("9F"), h("4F05B00B51"), h("4F80"), h("4F84"), h("9FFF")):
            self.assertRaises(DataError, apdu.read_tlv, broken)

    def test_split_response(self):
        self.assertEqual(apdu.split_response([b"\x01", 0x6A, 0x82]), (b"\x01", 0x6A, 0x82))
        self.assertEqual(apdu.split_response([1, 0x90, 0x00]), (b"\x01", 0x90, 0x00))
        self.assertEqual(apdu.split_response([1, 2, 3, 0x61, 0x10]), (h("010203"), 0x61, 0x10))
        self.assertEqual(apdu.split_response([0x90, 0x00]), (b"", 0x90, 0x00))
        self.assertEqual(apdu.split_response(b"\x01\x02\x90\x00"), (b"\x01\x02", 0x90, 0x00))
        self.assertRaises(DataError, apdu.split_response, [])

    def test_builders(self):
        self.assertEqual(apdu.build_apdu(0x80, 0xF2, 0x40, 0x02, b"\x4F\x00", 0), h("80F24002024F00"))
        self.assertEqual(apdu.build_apdu(0x80, 0xCA, 0x9F, 0x7F, b"", 256), h("80CA9F7F00"))
        self.assertEqual(apdu.select_aid_apdu(h("A000000151000000")), h("00A4040008A000000151000000"))
        self.assertRaises(DataError, apdu.build_apdu, 0x80, 0xE8, 0, 0, b"\x00" * 256)
        self.assertRaises(DataError, apdu.check_aid, b"\x01\x02\x03")
        self.assertRaises(DataError, apdu.check_aid, b"\x01" * 17)
        self.assertEqual(apdu.check_aid(bytearray(b"\x01" * 5)), b"\x01" * 5)

    def test_expect_collects_61xx_and_raises(self):
        class Conn(object):
            def __init__(self, answers):
                self.answers = answers
                self.sent = []

            def transmit(self, apdu):
                self.sent.append(apdu)
                return self.answers.pop(0)

        conn = Conn([[h("AABB"), 0x61, 0x02], [h("CC"), 0x61, 0x00], [b"", 0x61, 0x05], [h("DD"), 0x90, 0x00]])
        self.assertEqual(apdu.expect(conn, b"\x00", "x"), h("AABBCCDD"))
        self.assertEqual(conn.sent[1:], [h("00C0000002"), h("00C0000000"), h("00C0000005")])
        conn = Conn([[h("AA"), 0x6A, 0x82]])
        self.assertEqual(apdu.expect(conn, b"\x00", "x", ok_sw=((0x6A, 0x82),)), h("AA"))
        conn = Conn([[b"", 0x63, 0x10]])
        try:
            apdu.expect(conn, b"\x00", "GET STATUS")
            self.fail("63 10 must raise")
        except CardError as e:
            self.assertEqual((e.sw1, e.sw2, e.what), (0x63, 0x10, "GET STATUS"))
            self.assertEqual(str(e), "GET STATUS: SW=6310 more data available")
        conn = Conn([])
        conn.transmit = lambda apdu: (_ for _ in ()).throw(OSError("no card"))
        self.assertRaises(TransportError, apdu.transmit, conn, b"\x00")

    def test_status_text(self):
        self.assertEqual(apdu.sw_text(0x6A, 0x82), "file or application not found")
        self.assertEqual(apdu.sw_text(0x90, 0x00), "")


class CplcTests(TestCase):
    # 42-byte CPLC value: the first 16 bytes identify the card, bytes
    # 12..15 the ICF serial, 16..17 the ICF batch.
    VALUE = h("3060" + "1018" + "8183" + "2100" + "FA00" + "00" + "00" + "0A1B2C3D" + "0001" + "00" * 24)

    def test_parse(self):
        identity = cplc.parse_cplc(h("9F7F") + apdu.encode_length(len(self.VALUE)) + self.VALUE)
        self.assertEqual(identity["icf_serial"], "0A1B2C3D")
        self.assertEqual(identity["icf_batch"], "0001")
        self.assertEqual(identity["registry_key"], "0A1B2C3D/0001")
        self.assertEqual(identity["identity_hex"], apdu.hexs(self.VALUE[:16]).upper())
        self.assertEqual(identity["os_id"], "8183")
        self.assertEqual(len(identity["identity_hex"]), 32)

    def test_fail_closed(self):
        for data in (b"", h("9F7F"), h("9F7F050102030405"), h("9F0002ABCD"), h("9F7F80")):
            self.assertRaises(DataError, cplc.parse_cplc, data)
        self.assertEqual(cplc.get_cplc_apdu(), h("80CA9F7F00"))


class RegistryTests(TestCase):
    ENTRY_ISD = h("4F05B00B5111CB") + h("9F700101") + h("CE020101")
    ENTRY_APP = (h("4F06B00B5111CB01") + h("9F700107") + h("C50100")
                  + h("CC05B00B5111CB") + h("CE020100"))
    RESPONSE = apdu.encode_tlv(0xE3, ENTRY_ISD) + apdu.encode_tlv(0xE3, ENTRY_APP)

    def test_parse(self):
        entries = registry.parse_response(self.RESPONSE)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["aid"], h("B00B5111CB"))
        self.assertEqual(entries[0]["version"], "1.1")
        self.assertEqual(entries[1]["lifecycle"], 0x07)
        self.assertEqual(entries[1]["sd_aid"], h("B00B5111CB"))
        self.assertEqual(entries[1]["privileges"], b"\x00")
        text = registry.format_registry({"isd": [entries[0]], "apps": [entries[1]], "load_files": []})
        self.assertIn("B00B5111CB01 SELECTABLE v1.0 priv=00", text)
        self.assertRaises(DataError, registry.parse_response, h("E302C500"))

    def test_life_cycle_names_by_kind(self):
        # the same byte means different things for the ISD and for an application
        def entry(aid, byte, kind):
            data = apdu.encode_tlv(0xE3, h(aid) + h("9F7001") + bytes([byte]))
            return registry.parse_response(data, kind)[0]
        isd = entry("4F05B00B5111CB", 0x07, "isd")
        app = entry("4F06B00B5111CB01", 0x07, "apps")
        load_file = entry("4F05B00B5111CB", 0x01, "load_files")
        installed = entry("4F06B00B5111CB01", 0x03, "apps")
        unnamed = entry("4F06B00B5111CB01", 0x55, "apps")
        self.assertEqual(isd["lifecycle_name"], "INITIALIZED")
        self.assertEqual(load_file["lifecycle_name"], "LOADED")
        self.assertEqual(installed["lifecycle_name"], "INSTALLED")
        self.assertEqual(app["kind"], "apps")
        self.assertIn("B00B5111CB01 SELECTABLE", registry.format_entry(app))
        self.assertIn("B00B5111CB01 INSTALLED", registry.format_entry(installed))
        self.assertIn("B00B5111CB01 LC=55", registry.format_entry(unnamed))

    def test_continuation(self):
        sent = []
        half = len(self.RESPONSE) // 2
        answers = [[self.RESPONSE[:half], 0x63, 0x10], [self.RESPONSE[half:], 0x90, 0x00], [[], 0x6A, 0x88]]

        class Conn(object):
            def transmit(self, apdu):
                answer = answers.pop(0)
                return [bytes(answer[0]), answer[1], answer[2]]

        class Session(object):
            authenticated = True

            def send_sw(self, conn, ins, p1, p2, data, le, what, ok_sw):
                sent.append((ins, p1, p2))
                answer = conn.transmit(bytes([ins, p1, p2]))
                return answer[0], answer[1], answer[2]

        session = Session()
        self.assertEqual(registry.get_status(session, Conn(), 0x40), self.RESPONSE)
        self.assertEqual(sent, [(0xF2, 0x40, 0x02), (0xF2, 0x40, 0x03)])
        self.assertEqual(registry.get_status(session, Conn(), 0x80), b"")
        self.assertEqual(sent[-1], (0xF2, 0x80, 0x02))


def make_image(package=h("B00B5111CB"), applets=(h("B00B5111CB01"),), body=b"\x00\x11\x22"):
    """A well-formed (if non-functional) load image built by hand."""
    # magic | CAP 2.1 | flags | package version 0.0 | AID length | AID
    header = h("DECAFFED0102040000") + bytes([len(package)]) + package
    out = bytes([0x01]) + len(header).to_bytes(2, "big") + header
    directory = h("0002000200020002000200020000")
    out += bytes([0x02]) + len(directory).to_bytes(2, "big") + directory
    if applets:
        applet = bytes([len(applets)])
        for aid in applets:
            applet += bytes([len(aid)]) + aid + h("0000")
        out += bytes([0x03]) + len(applet).to_bytes(2, "big") + applet
    out += bytes([0x07]) + len(body).to_bytes(2, "big") + body
    return out


class CapfileTests(TestCase):
    def test_parse(self):
        info = capfile.parse_image(make_image())
        self.assertEqual(info["package_aid"], h("B00B5111CB"))
        self.assertEqual(info["applet_aids"], [h("B00B5111CB01")])
        self.assertEqual(info["cap_version"], "2.1")
        self.assertEqual(info["length"], len(make_image()))
        two = make_image(applets=(h("B00B5111CB01"), h("B00B5111CB02")))
        self.assertEqual(len(capfile.parse_image(two)["applet_aids"]), 2)

    def test_refuses(self):
        image = make_image()
        self.assertRaises(DataError, capfile.parse_image, b"PK\x03\x04" + b"\x00" * 40)
        self.assertRaises(DataError, capfile.parse_image, b"")
        self.assertRaises(DataError, capfile.parse_image, image[:-1])
        self.assertRaises(DataError, capfile.parse_image, image + b"\x00")
        # Header first, each component once; the order after the Header is free
        head, directory, rest = image[:18], image[18:35], image[35:]
        self.assertRaises(DataError, capfile.parse_image, directory + head + rest)
        self.assertRaises(DataError, capfile.parse_image, head + rest + directory + directory)
        self.assertEqual(capfile.parse_image(head + rest + directory)["package_aid"], h("B00B5111CB"))
        # Export (0A) is loaded; Descriptor (0B), Debug (0C) and anything else are not
        with_export = image + b"\x0A\x00\x02\x00\x01"
        self.assertEqual(capfile.parse_image(with_export)["length"], len(image) + 5)
        for tag in (0x0B, 0x0C, 0x0D, 0x00, 0x1F):
            self.assertRaises(DataError, capfile.parse_image, image + bytes([tag]) + b"\x00\x01\x00")
        # a package AID length that does not fit; a CAP version this module does not load
        bad_aid = h("DECAFFED010204000002B00B")
        self.assertRaises(DataError, capfile.parse_image, b"\x01" + len(bad_aid).to_bytes(2, "big") + bad_aid)
        bad_aid = h("DECAFFED010304000005B00B5111CB")
        self.assertRaises(DataError, capfile.parse_image, b"\x01" + len(bad_aid).to_bytes(2, "big") + bad_aid)


class LoaderTests(TestCase):
    SD = h("A000000151000000")
    PKG = h("B00B5111CB")
    APP = h("B00B5111CB01")

    def test_install_for_load(self):
        self.assertEqual(loader.install_for_load_data(self.PKG, self.SD), h("05B00B5111CB08A000000151000000000000"))
        apdu_ = loader.install_for_load_apdu(self.PKG, self.SD)
        self.assertEqual(apdu_[:5], h("80E6020012"))
        self.assertEqual(apdu_[-1:], b"\x00")

    def test_block_count(self):
        self.assertEqual(loader.block_count(10, 8), 2)
        self.assertEqual(loader.block_count(240, 240), 2)
        self.assertEqual(loader.block_count(241, 240), 2)
        self.assertEqual(loader.block_count(237, 240), 1)
        self.assertEqual(loader.block_count(10115), 43)
        self.assertRaises(DataError, loader.load_blocks, bytes(10), 250)
        self.assertRaises(DataError, loader.load_blocks, bytes(10), 0)
        self.assertRaises(DataError, loader.load_blocks, bytes(0), 0)

    def test_load_blocks(self):
        image = make_image()
        blocks = list(loader.load_blocks(image, 8))
        self.assertEqual(b"".join([b[2] for b in blocks]), h("C4") + apdu.encode_length(len(image)) + image)
        self.assertEqual([b[1] for b in blocks], list(range(len(blocks))))
        self.assertEqual([b[0] for b in blocks], [0] * (len(blocks) - 1) + [0x80])
        self.assertTrue(all(len(b[2]) <= 8 for b in blocks))

    def test_install_data(self):
        self.assertEqual(loader.install_data(self.PKG, self.APP, self.APP), h("05B00B5111CB06B00B5111CB0106B00B5111CB01" + "03000000" + "02C90000"))
        self.assertEqual(loader.install_data(self.PKG, self.APP, self.APP, privileges=h("09")),
                         h("05B00B5111CB06B00B5111CB0106B00B5111CB01" + "03090000" + "02C90000"))
        self.assertEqual(loader.install_data(self.PKG, self.APP, self.APP, install_params=h("AABBCC")),
                         h("05B00B5111CB06B00B5111CB0106B00B5111CB01" + "03000000" + "05C903AABBCC00"))
        self.assertEqual(loader.install_data(self.PKG, self.APP, self.APP, install_params=h("C903AABBCC")),
                         h("05B00B5111CB06B00B5111CB0106B00B5111CB01" + "03000000" + "05C903AABBCC00"))
        apdu_ = loader.install_apdu(self.PKG, self.APP, self.APP)
        self.assertEqual(apdu_[:5], h("80E60C001C"))
        self.assertRaises(DataError, loader.install_data, self.PKG, self.APP, self.APP, privileges=b"\x01\x02\x03\x04")
        self.assertRaises(DataError, loader.install_data, b"\x01", self.APP, self.APP)

    def test_refuses_before_transmitting(self):
        class Conn(object):
            def transmit(self, apdu):
                raise AssertionError("nothing may be sent")

        class Session(object):
            authenticated = True

        def refuse(*args, **kwargs):
            raise AssertionError("nothing may be sent")

        session = Session()
        session.send = refuse
        session.send_sw = refuse
        self.assertRaises(DataError, loader.install, session, Conn(), b"PK\x03\x04", self.SD)
        self.assertRaises(DataError, loader.install, session, Conn(), make_image(applets=(self.APP, h("B00B5111CB02"))), self.SD)
        self.assertRaises(DataError, loader.install, session, Conn(), make_image(), self.SD, applet_aid=h("B00B5111CB99"))


class DeleterTests(TestCase):
    def test_encoding(self):
        self.assertEqual(deleter.delete_apdu(h("B00B5111CB01")), h("80E40080084F06B00B5111CB0100"))
        self.assertEqual(deleter.delete_apdu(h("B00B5111CB01"), related=False), h("80E40000084F06B00B5111CB0100"))
        self.assertRaises(DataError, deleter.delete_data, b"\x01")


class BudgetTests(TestCase):
    def test_memory_store(self):
        store = budget.MemoryAttemptStore()
        self.assertEqual(store.attempts("A/1"), 0)
        self.assertEqual(store.consume("A/1"), 1)
        self.assertRaises(BudgetExhausted, store.consume, "A/1")
        self.assertEqual(store.consume("B/2"), 1)
        self.assertEqual(store.consume("C/3", 2), 1)
        self.assertEqual(store.consume("C/3", 2), 2)
        self.assertRaises(BudgetExhausted, store.consume, "C/3", 2)
        self.assertRaises(BudgetExhausted, store.consume, "D/4", 0)
        store.reset("A/1")
        self.assertEqual(store.consume("A/1"), 1)

    def test_file_store_survives(self):
        import platform
        base = "testdir/gp_tests"
        platform.maybe_mkdir("testdir")
        platform.maybe_mkdir(base)
        path = base + "/attempts.txt"
        first = budget.FileAttemptStore(path)
        self.assertEqual(first.consume("A/1"), 1)
        again = budget.FileAttemptStore(path)
        self.assertEqual(again.attempts("A/1"), 1)
        self.assertRaises(BudgetExhausted, again.consume, "A/1")
        again.reset("A/1")
        self.assertEqual(budget.FileAttemptStore(path).attempts("A/1"), 0)

    def test_file_store_fail_closed(self):
        import platform
        base = "testdir/gp_tests"
        platform.maybe_mkdir("testdir")
        platform.maybe_mkdir(base)
        path = base + "/broken.txt"
        with open(path, "wb") as f:
            f.write(b"A/1=1\nnot a line\n")
        self.assertRaises(DataError, budget.FileAttemptStore, path)
        with open(path, "wb") as f:
            f.write(b"A/1=x\n")
        self.assertRaises(DataError, budget.FileAttemptStore, path)


class SpyConn(object):
    """Answers from a list; records every APDU it is given."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.log = []

    def transmit(self, apdu):
        self.log.append(bytes(apdu))
        answer = self.answers.pop(0)
        return answer


def ins_list(conn):
    return [apdu[1] for apdu in conn.log]


class ManagerTests(TestCase):
    VALUE = h("3060" + "1018" + "8183" + "2100" + "FA00" + "00" + "00" + "0A1B2C3D" + "0001" + "00" * 24)
    CPLC = [h("9F7F2A") + VALUE, 0x90, 0x00]  # 9F 7F, length 42
    ENTRY = {"registry_key": "0A1B2C3D/0001", "scp": 2, "key_version": 0xFF, "keys": KEYS02}

    def _manager(self, answers, store=None, entry_extra=None):
        conn = SpyConn([[b"", 0x90, 0x00]] + answers)
        store = store or budget.MemoryAttemptStore()
        entry = dict(self.ENTRY)
        entry.update(entry_extra or {})
        card = manager.GPManager(conn, store=store, challenge_bytes=lambda n: HOST_CHALLENGE[:n])
        return conn, store, card, entry

    def test_identify_is_two_plain_commands(self):
        conn, store, gp, entry = self._manager([self.CPLC])
        identity = gp.identify()
        self.assertEqual(identity["registry_key"], "0A1B2C3D/0001")
        self.assertEqual(conn.log, [h("00A4040008A000000151000000"), h("80CA9F7F00")])
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 0)

    def test_identify_refused(self):
        conn = SpyConn([[b"", 0x6A, 0x82]])
        gp = manager.GPManager(conn)
        try:
            gp.identify()
            self.fail("no card manager: must raise")
        except CardError as e:
            self.assertEqual((e.sw1, e.what), (0x6A, "SELECT card manager"))
        self.assertEqual(ins_list(conn), [0xA4])
        conn, store, gp, entry = self._manager([[b"", 0x6A, 0x88]])
        self.assertRaises(CardError, gp.identify)
        self.assertEqual(ins_list(conn), [0xA4, 0xCA])

    def test_other_card_is_refused_without_a_secure_command(self):
        other = h("9F7F2A") + self.VALUE[:12] + h("FFFFFFFF0002") + self.VALUE[18:]
        conn, store, gp, entry = self._manager([[other, 0x90, 0x00]])
        try:
            gp.open(entry)
            self.fail("another card must be refused")
        except IdentityError as e:
            self.assertIn("refusing", str(e))
        self.assertEqual(ins_list(conn), [0xA4, 0xCA])
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 0)
        self.assertEqual(store.attempts("FFFFFFFF/0002"), 0)

    def test_open_sends_exactly_four_more_commands(self):
        conn, store, gp, entry = self._manager([self.CPLC, [scp02_response(card_cryptogram02()), 0x90, 0x00], [b"", 0x90, 0x00]])
        card = gp.open(entry)
        self.assertEqual(ins_list(conn), [0xA4, 0xCA, 0x50, 0x82])
        self.assertEqual(conn.log[2], h("8050FF0008001122334455667700"))
        # EXTERNAL AUTHENTICATE: C-MAC security level, MACed from the zero ICV,
        # Le 256: the reference's bytes exactly
        self.assertEqual(conn.log[3], h("8482010010") + h(SCP02_0001["host"]) + h(SCP02_0001["ext"]) + b"\x00")
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 1)
        self.assertTrue(card.status is not None)
        card.close()
        self.assertRaises(ProtocolError, card.status)
        self.assertRaises(ProtocolError, card.delete, h("B00B5111CB01"))

    def test_budget_is_spent_before_initialize_update(self):
        store = budget.MemoryAttemptStore()
        conn, _, gp, entry = self._manager([self.CPLC, [scp02_response(card_cryptogram02()), 0x90, 0x00], [b"", 0x90, 0x00]], store=store)
        gp.open(entry)
        self.assertEqual(len(conn.log), 4)
        # second time: the card answers the same, nothing is sent
        conn2, _, gp2, entry2 = self._manager([self.CPLC], store=store)
        self.assertRaises(BudgetExhausted, gp2.open, entry2)
        self.assertEqual(ins_list(conn2), [0xA4, 0xCA])

    def test_wrong_keys_are_one_attempt(self):
        conn, store, gp, entry = self._manager([self.CPLC, [scp02_response(b"\x00" * 8), 0x90, 0x00]])
        try:
            gp.open(entry)
            self.fail("wrong keys must fail")
        except AuthError as e:
            self.assertFalse(SCP02_0001["card"][:8] in str(e))
        self.assertEqual(ins_list(conn), [0xA4, 0xCA, 0x50])
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 1)

    def test_card_errors_are_not_retried(self):
        for answer in ([b"", 0x67, 0x00], [b"", 0x69, 0x83],
                       [scp02_response(card_cryptogram02())[:-1], 0x90, 0x00]):
            conn, store, gp, entry = self._manager([self.CPLC, answer])
            self.assertRaises(AuthError, gp.open, entry)
            self.assertEqual(ins_list(conn).count(0x50), 1)
            self.assertEqual(store.attempts("0A1B2C3D/0001"), 1)

    def test_external_authenticate_rejected(self):
        conn, store, gp, entry = self._manager([self.CPLC, [scp02_response(card_cryptogram02()), 0x90, 0x00], [b"", 0x63, 0x00]])
        try:
            gp.open(entry)
            self.fail("63 00 on EXTERNAL AUTHENTICATE must fail")
        except AuthError as e:
            self.assertIn("attempt spent", str(e))
        self.assertEqual(ins_list(conn).count(0x82), 1)
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 1)

    def test_key_version_mismatch(self):
        conn, store, gp, entry = self._manager([self.CPLC, [scp02_response(card_cryptogram02()), 0x90, 0x00]],
                                               entry_extra={"key_version": 0x01})
        self.assertRaises(AuthError, gp.open, entry)
        self.assertEqual(ins_list(conn), [0xA4, 0xCA, 0x50])

    def test_bad_entry(self):
        conn, store, gp, entry = self._manager([])
        for broken in ({"registry_key": "X", "scp": 2}, {"registry_key": "X", "keys": KEYS02},
                       {"registry_key": "X", "scp": 1, "keys": KEYS02}):
            self.assertRaises(DataError, gp.open, broken)
        self.assertEqual(conn.log, [])

    def test_scp03_open(self):
        if not need_aes(self):
            return
        resp = b"\x00" * 10 + bytes([0x02, 0x03, 0x00]) + CARD_CHALLENGE + h(SCP03["card"])
        entry = {"registry_key": "0A1B2C3D/0001", "scp": 3, "key_version": 0x02, "keys": KEYS03}
        conn = SpyConn([[b"", 0x90, 0x00], self.CPLC, [resp, 0x90, 0x00], [b"", 0x90, 0x00]])
        gp = manager.GPManager(conn, store=budget.MemoryAttemptStore(), challenge_bytes=lambda n: HOST_CHALLENGE[:n])
        gp.open(entry)
        self.assertEqual(conn.log[3], h("8482010010") + h(SCP03["host"]) + h(SCP03["ext"][:16]) + b"\x00")
        self.assertEqual(conn.log[2], h("8050020008001122334455667700"))
