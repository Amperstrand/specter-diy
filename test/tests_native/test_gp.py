"""GlobalPlatform card manager: host-only tests (CPython).

What the MicroPython run cannot do:

  - the portable tests again, with AES by pycryptodome behind the
    ucryptolib stub;
  - the MemoryCard fixture, which is byte-identical to the load file
    the reference implementation builds from the same CAP file;
  - the host tool that builds load images;
  - an end-to-end run against an in-process model of a card
    (tests_native/gp_support.py), whose crypto is pycryptodome's and so
    independent of the code under test;
  - the static and dynamic proof that nothing outside gp/manager.py
    can start a secure channel.

All keys are synthetic test keys (test/tools/GpKat.java).
"""
import importlib.util
import io
import os
import sys
import tempfile
import unittest
import zipfile

from tests_native import gp_support

HAVE_AES = gp_support.install_real_aes()

from keystore.javacard.gp import apdu, budget, capfile, loader, manager  # noqa: E402
from keystore.javacard.gp.errors import (AuthError, BudgetExhausted, CardError, DataError,  # noqa: E402
                                         ProtocolError, TransportError)
from tests.test_gp import *  # noqa: E402,F401,F403  (the portable tests, run again here)
from tests.test_gp import SCP02_0001, h, make_image  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
FIXTURE = os.path.join(REPO, "test", "fixtures", "gp", "memorycard.cap")
TOOL = os.path.join(REPO, "tools", "gp", "capimage.py")
PACKAGE = h("B00B5111CB")
APPLET = h("B00B5111CB01")
ISD = h("A000000151000000")
# The fixture is the MemoryCard CAP file (MIT), the release asset of
# Amperstrand/specter-javacard, with its components laid out as a load
# image by tools/gp/capimage.py. This is the SHA-256 of what the
# reference library (pro.javacard:capfile) builds from the same file;
# test/tools/CapReference.java prints it.
REFERENCE_SHA256 = "c26a22d86c77b888de122b4c4039a6f53deb73d87bdc18fe1d79ffdf2879ed46"

KEYS02 = {"enc": h("101112131415161718191A1B1C1D1E1F"), "mac": h("202122232425262728292A2B2C2D2E2F")}
KEYS03 = {"enc": h("000102030405060708090A0B0C0D0E0F"), "mac": h("101112131415161718191A1B1C1D1E1F")}


def cplc_value(serial=b"\x0A\x1B\x2C\x3D", batch=b"\x00\x01"):
    return h("3060101881832100FA000000") + serial + batch + bytes(24)


def card(scp=2, keys=None, cls=None, **kwargs):
    keys = keys or (KEYS02 if scp == 2 else KEYS03)
    return (cls or gp_support.VirtualCard)(cplc_value(), {0xFF: dict(keys, scp=scp)}, **kwargs)


def entry(scp=2, keys=None, **extra):
    e = {"registry_key": "0A1B2C3D/0001", "scp": scp, "key_version": 0xFF,
         "keys": dict(keys or (KEYS02 if scp == 2 else KEYS03))}
    e.update(extra)
    return e


def open_card(vc, scp=2, store=None, **extra):
    """GPManager over a card model, authenticated with the matching entry."""
    gp = manager.GPManager(vc, store=store or budget.MemoryAttemptStore())
    return gp, gp.open(entry(scp, **extra))


def fixture_image():
    with open(FIXTURE, "rb") as f:
        return f.read()


def component_tags(image):
    tags, pos = [], 0
    while pos < len(image):
        size = int.from_bytes(image[pos + 1:pos + 3], "big")
        tags.append(image[pos])
        pos += 3 + size
    return sorted(tags)


def load_tool():
    spec = importlib.util.spec_from_file_location("capimage", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FixtureTests(unittest.TestCase):
    def test_fixture_is_the_reference_load_file(self):
        import hashlib
        image = fixture_image()
        self.assertEqual(len(image), 10115)
        self.assertEqual(hashlib.sha256(image).hexdigest(), REFERENCE_SHA256)
        info = capfile.parse_image(image)
        self.assertEqual(info["package_aid"], PACKAGE)
        self.assertEqual(info["applet_aids"], [APPLET])
        self.assertEqual(info["cap_version"], "2.1")
        self.assertEqual(loader.block_count(len(image)), 43)
        self.assertEqual(b"".join(b[2] for b in loader.load_blocks(image)),
                         b"\xC4\x82\x27\x83" + image)

    def test_tool_writes_load_file_order(self):
        capimage = load_tool()
        image = fixture_image()
        # a ZIP whose entries are not in load-file order, plus the two
        # components that are never loaded
        by_tag = {1: "Header", 2: "Directory", 3: "Applet", 4: "Import", 5: "ConstantPool",
                  6: "Class", 7: "Method", 8: "StaticField", 9: "RefLocation", 10: "Export"}
        self.assertEqual(sorted(by_tag.values()),
                         sorted(set(capimage.ORDER) - set(capimage.NOT_LOADED)))
        parts, pos = {}, 0
        while pos < len(image):
            tag = image[pos]
            size = int.from_bytes(image[pos + 1:pos + 3], "big")
            parts["javacard/%s.cap" % by_tag[tag]] = image[pos:pos + 3 + size]
            pos += 3 + size
        self.assertEqual(len(parts), 9)
        parts["javacard/Export.cap"] = b"\x0A\x00\x02\x00\x01"
        parts["javacard/Descriptor.cap"] = b"\x0B\x00\x04\x00\x00\x00\x00"   # tags as the SDK numbers them
        parts["javacard/Debug.cap"] = b"\x0C\x00\x02\x00\x00"
        order = list(parts)
        order.reverse()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for name in order:
                archive.writestr(name, parts[name])
        rebuilt = capimage.read_image(buf.getvalue())
        # the fixture has no Export component; the tool puts one before the ConstantPool
        at, pos = None, 0
        while pos < len(rebuilt):
            if rebuilt[pos] == 10:
                at = pos
            pos += 3 + int.from_bytes(rebuilt[pos + 1:pos + 3], "big")
        self.assertEqual(rebuilt[:at] + rebuilt[at + 5:], image)  # was inserted before the ConstantPool
        self.assertEqual(rebuilt[at + 5], 0x05)
        self.assertEqual(capimage.describe(rebuilt), (PACKAGE, [APPLET], 2, 1))
        # load-file order, with Export after StaticField and before ConstantPool
        pos, seen = 0, []
        while pos < len(rebuilt):
            size = int.from_bytes(rebuilt[pos + 1:pos + 3], "big")
            seen.append(rebuilt[pos])
            pos += 3 + size
        self.assertEqual(seen, [1, 2, 4, 3, 6, 7, 8, 10, 5, 9])
        self.assertEqual(component_tags(rebuilt), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        self.assertEqual(capfile.parse_image(rebuilt)["length"], len(rebuilt))
        # an image given as is passes through unchanged
        self.assertEqual(capimage.read_image(image), image)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "image.bin")
            script = subprocess_run([sys.executable, TOOL, FIXTURE, out])
            self.assertEqual(script.returncode, 0, script.stderr)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), image)
            self.assertIn(REFERENCE_SHA256, script.stdout)

    def test_tool_refuses_other_files(self):
        capimage = load_tool()
        for data in (b"", b"PK\x03\x04" + bytes(40), b"\x50\x4b\x05\x06", h("DECAFFED010204000005B00B5111CB")):
            self.assertRaises(ValueError, capimage.read_image, data)


# the only source files allowed to name the parts that open a secure channel
GP_DIR = os.path.join("keystore", "javacard", "gp")
GP_MANAGER_FILES = [os.path.join(GP_DIR, n) for n in
                    ("__init__.py", "apdu.py", "session.py", "scp02.py", "scp03.py", "manager.py")]


def subprocess_run(argv):
    import subprocess
    return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


class LongImageTests(unittest.TestCase):
    def test_long_image(self):
        # over 65535 bytes: three length bytes, more blocks than a byte counts
        # the longest image one LOAD can carry at 240-byte blocks (P2 is one byte)
        image = make_image(body=bytes(50000)) + b"\x06" + (10960).to_bytes(2, "big") + bytes(10960)
        self.assertEqual(len(image), 61014)
        count, first, last = 0, None, None
        for p1, p2, block in loader.load_blocks(image):
            if first is None:
                first = block[:5]
            last = (p1, p2, len(block))
            count += 1
        self.assertEqual(first, b"\xC4\x82" + len(image).to_bytes(2, "big") + image[:1])
        self.assertEqual(count, (len(image) + 4 + 239) // 240)
        self.assertEqual(last, (0x80, count - 1, (len(image) + 4) - 240 * (count - 1)))
        self.assertEqual(count, 255)
        # one block more than P2 can count, at 240 and at the largest block size
        self.assertEqual(loader.block_count(61500, 240), 257)
        self.assertRaises(DataError, loader.load_blocks, bytes(61500), 240)
        self.assertEqual(loader.block_count(63240, 247), 257)
        self.assertRaises(DataError, loader.load_blocks, bytes(63240), 247)
        self.assertEqual(loader.block_count(65536, 247), 266)  # three length bytes: beyond one LOAD
        self.assertRaises(DataError, loader.load_blocks, bytes(10), 250)      # Lc would not fit a MAC
        self.assertRaises(DataError, loader.load_blocks, bytes(10), 0)


class GuardedCard(gp_support.VirtualCard):
    """Records, for every secure-channel APDU, which source files were on
    the stack when it was handed to the card."""

    def __init__(self, *args, **kwargs):
        gp_support.VirtualCard.__init__(self, *args, **kwargs)
        self.callers = []

    def transmit(self, apdu):
        apdu = bytes(apdu)
        if apdu[0] == 0x84 or apdu[1] in (0x50, 0x82):
            files, frame = [], sys._getframe(1)
            while frame:
                files.append(frame.f_code.co_filename.replace("\\", "/").split("/")[-2:])
                frame = frame.f_back
            self.callers.append((apdu[1], files))
        return gp_support.VirtualCard.transmit(self, apdu)


@unittest.skipUnless(HAVE_AES and gp_support.HAVE_PYCRYPTODOME,
                   "needs pycryptodome (test/integration/requirements.txt)")
class VirtualCardTests(unittest.TestCase):

    open = staticmethod(open_card)

    def test_scp02_lifecycle(self):
        vc = card(cls=GuardedCard)
        gp, auth = self.open(vc)
        self.assertEqual(auth.status()["apps"], [])
        result = auth.install(fixture_image())
        self.assertEqual(result["instance_aid"], "B00B5111CB01")
        self.assertEqual(result["blocks"], 43)
        self.assertEqual(vc.aids("loadfile"), [PACKAGE])
        self.assertEqual(vc.aids("app"), [APPLET])
        text = auth.format_status()
        self.assertIn("B00B5111CB01 SELECTABLE v1.0", text)
        self.assertIn("apps: 1", text)
        self.assertIn("load_files: 1", text)
        # again: looked up, refused; no INSTALL, LOAD or DELETE is sent
        sent = len(vc.log)
        self.assertRaises(DataError, auth.install, fixture_image())
        self.assertRaises(DataError, auth.delete, h("B00B5111CB99"))
        self.assertEqual([a for a in vc.log[sent:] if a[1] in (0xE6, 0xE8, 0xE4)], [])
        self.assertTrue(all(a[1] == 0xF2 for a in vc.log[sent:]))
        self.assertTrue(auth.delete(APPLET))
        self.assertEqual(vc.aids("app"), [])
        self.assertTrue(auth.delete(PACKAGE))
        self.assertEqual(vc.aids("loadfile"), [])
        # what went over the wire: two plain commands, INITIALIZE UPDATE,
        # EXTERNAL AUTHENTICATE, then MACed commands only
        self.assertEqual([a[:4] for a in vc.log[:4]],
                         [h("00A40400"), h("80CA9F7F"), h("8050FF00"), h("84820100")])
        self.assertTrue(all(a[0] == 0x84 for a in vc.log[4:]))
        loads = vc.sent(0xE8)
        self.assertEqual(len(loads), 43)
        self.assertEqual(loads[-1][2:4], b"\x80\x2a")  # last-block flag, block 42
        self.assertTrue(all(a[4] <= 248 for a in loads))  # Lc with the MAC stays under 255
        self.assertTrue(all(a[3] == i for i, a in enumerate(loads)))
        self.assertEqual(b"".join(a[5:5 + a[4] - 8] for a in loads), b"\xC4\x82\x27\x83" + fixture_image())
        for ins, files in vc.callers:
            self.assertIn(["gp", "manager.py"], files, "INS %02X left the manager" % ins)

    def test_scp03_lifecycle(self):
        for ch_len, extra in ((8, {}), (16, {"challenge_len": 16})):
            vc = card(scp=3, cls=GuardedCard, challenge_len=ch_len)
            gp, auth = self.open(vc, scp=3, **extra)
            auth.install(make_image())
            self.assertEqual(vc.aids("app"), [APPLET])
            mac_len = ch_len
            ext_auth = vc.sent(0x82)[0]
            self.assertEqual(ext_auth[:5], h("84820100") + bytes([2 * ch_len]))  # cryptogram + MAC
            self.assertEqual(len(ext_auth), 6 + 2 * ch_len)  # Le 256 follows the MAC, as the reference sends it
            install_for_load = vc.sent(0xE6)[0]
            self.assertEqual(install_for_load[4], 18 + mac_len)  # two AIDs and three empty fields
            self.assertTrue(all(a[0] == 0x84 for a in vc.log[4:]))
            for ins, files in vc.callers:
                self.assertIn(["gp", "manager.py"], files)

    def test_continuation(self):
        vc = card(status_block=7)
        vc.add_app(h("A000000001"))
        vc.add_app(h("A000000002"))
        gp, auth = self.open(vc)
        self.assertEqual([e["aid"] for e in auth.status()["apps"]], [h("A000000001"), h("A000000002")])
        statuses = [a for a in vc.log if a[1] == 0xF2]
        self.assertGreater(len(statuses), 3)
        self.assertEqual([a[3] & 1 for a in statuses[:3]], [0, 1, 1])

    def test_wrong_keys_are_one_attempt(self):
        vc = card()
        wrong = {"enc": bytes(16), "mac": bytes(16)}
        gp = manager.GPManager(vc, store=budget.MemoryAttemptStore())
        try:
            gp.open(entry(keys=wrong))
            self.fail("wrong keys must fail")
        except AuthError as e:
            self.assertIn("card cryptogram", str(e))
        # the card never saw an EXTERNAL AUTHENTICATE; the counter did move
        self.assertEqual([a[1] for a in vc.log], [0xA4, 0xCA, 0x50])
        self.assertEqual(vc.retries, 2)
        self.assertEqual(gp._store.attempts("0A1B2C3D/0001"), 1)
        self.assertRaises(BudgetExhausted, gp.open, entry())
        # identify() is free and comes first; nothing secure follows it
        self.assertEqual([a[1] for a in vc.log], [0xA4, 0xCA, 0x50, 0xA4, 0xCA])

    def test_rejected_host_cryptogram_burns_a_try(self):
        class BurnCard(gp_support.VirtualCard):
            def _host_cryptogram(self, s):
                return bytes(8)

        vc = BurnCard(cplc_value(), {0xFF: dict(KEYS02, scp=2)}, retries=2)
        store = budget.MemoryAttemptStore()
        gp = manager.GPManager(vc, store=store)
        self.assertRaises(AuthError, gp.open, entry())
        self.assertEqual([a[1] for a in vc.log], [0xA4, 0xCA, 0x50, 0x82])
        self.assertEqual(vc.retries, 1)
        self.assertEqual(store.attempts("0A1B2C3D/0001"), 1)
        self.assertRaises(BudgetExhausted, gp.open, entry())

    def test_burned_card(self):
        vc = card(retries=0)
        gp = manager.GPManager(vc)
        try:
            gp.open(entry())
            self.fail("a locked card must fail")
        except AuthError as e:
            self.assertIn("6983", str(e))
        self.assertEqual([a[1] for a in vc.log], [0xA4, 0xCA, 0x50])

    def test_no_key_version(self):
        vc = card()
        gp = manager.GPManager(vc)
        self.assertRaises(AuthError, gp.open, entry(key_version=0x01))

    def test_plain_commands_are_refused(self):
        vc = card()
        self.assertEqual(vc.transmit(h("80F24002024F0000"))[1:], [0x90, 0x00])  # GET STATUS is open
        self.assertEqual(vc.transmit(h("80E6020012" + "05B00B5111CB08A000000151000000000000" + "00"))[1:],
                         [0x69, 0x82])

    def test_load_failure(self):
        vc = card()
        vc.fail[0xE8] = {"sw": (0x6A, 0x84), "left": 1}
        gp, auth = self.open(vc)
        try:
            auth.install(make_image())
            self.fail("LOAD failure must surface")
        except CardError as e:
            self.assertEqual((e.sw1, e.sw2, e.what), (0x6A, 0x84, "LOAD block 0"))
        self.assertEqual(vc.aids("app"), [])
        self.assertEqual(vc.aids("loadfile"), [])
        # one failure only: the next command on the same session works
        self.assertEqual(auth.status()["load_files"], [])

    def test_rejected_mac_ends_the_session(self):
        vc = card()
        gp, auth = self.open(vc)
        vc.session["s_mac"] = h("FEDCBA98765432100123456789ABCDEF")  # out of step with the host
        try:
            auth.status()
            self.fail("a rejected MAC must surface")
        except CardError as e:
            self.assertEqual((e.sw1, e.sw2), (0x69, 0x82))
        # nothing more goes out over that channel
        self.assertRaises(ProtocolError, auth.status)
        self.assertRaises(ProtocolError, auth.install, make_image())

    def test_transport_error_ends_the_session(self):
        vc = card()
        gp, auth = self.open(vc)
        real_transmit = vc.transmit

        def gone(apdu):
            raise OSError("reader unplugged")

        vc.transmit = gone
        self.assertRaises(TransportError, auth.status)
        vc.transmit = real_transmit
        self.assertRaises(ProtocolError, auth.status)

    def test_taken_instance_aid_costs_nothing(self):
        # the factory applet owns the AID the new instance would take
        vc = card()
        vc.add_app(APPLET)
        gp, auth = self.open(vc)
        sent = len(vc.log)
        try:
            auth.install(fixture_image())
            self.fail("a taken instance AID must be refused")
        except DataError as e:
            self.assertIn("already on the card: delete it first", str(e))
        self.assertEqual(vc.aids("loadfile"), [])
        self.assertTrue(all(a[1] == 0xF2 for a in vc.log[sent:]))  # lookups only, no LOAD

    def test_delete_missing(self):
        vc = card()
        gp, auth = self.open(vc)
        self.assertRaises(DataError, auth.delete, h("A000000001"))
        self.assertEqual(vc.sent(0xE4), [])  # looked up, never sent

    def test_budget_file_store_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "attempts.txt")
            first = budget.FileAttemptStore(path)
            vc = card()
            gp = manager.GPManager(vc, store=first)
            gp.open(entry())
            second = budget.FileAttemptStore(path)
            self.assertEqual(second.attempts("0A1B2C3D/0001"), 1)
            gp2 = manager.GPManager(card(), store=second)
            self.assertRaises(BudgetExhausted, gp2.open, entry())


# The NTAG424 applet is GPL-3.0, so its CAP is not in this repository.
# Build it where the GPL is acceptable and point GP_NTAG_CAP at the file:
#   git submodule update --init --recursive && JAVA_HOME=<JDK 17> ant build
# (kits older than v25 refuse JDK 25; the CAP comes out as format 2.1).
NTAG_CAP = os.environ.get("GP_NTAG_CAP")
NTAG_PACKAGE = h("D2760000850101")
NTAG_APPLET = h("D276000085010101")


@unittest.skipUnless(NTAG_CAP and HAVE_AES and gp_support.HAVE_PYCRYPTODOME, "GP_NTAG_CAP not set")
class NtagCapTests(unittest.TestCase):
    """The real NTAG424 CAP on the card model, plus the collision its
    AID has with the factory NDEF applet (charter F7)."""

    def test_load_file_and_lifecycle(self):
        capimage = load_tool()
        with open(NTAG_CAP, "rb") as f:
            cap = f.read()
        self.assertTrue(cap.startswith(b"PK\x03\x04"))  # a CAP file is a ZIP
        image = capimage.read_image(cap)
        self.assertEqual(capimage.describe(image), (NTAG_PACKAGE, [NTAG_APPLET], 2, 1))
        self.assertLessEqual(len(image), 256 * 240 - 4)  # one LOAD at 240-byte blocks
        # no Export component (the applet exports nothing), the rest once each
        self.assertEqual(component_tags(image), [1, 2, 3, 4, 5, 6, 7, 8, 9])
        self.assertEqual(image[3:7], h("DECAFFED"))
        vc = card()
        vc.add_app(NTAG_APPLET)  # the factory NDEF applet instance
        gp, auth = open_card(vc)
        self.assertRaises(DataError, auth.install, image)
        self.assertEqual(vc.aids("loadfile"), [])
        self.assertTrue(auth.delete(NTAG_APPLET))
        result = auth.install(image, install_params=h("C900"))
        self.assertEqual(result["instance_aid"], "D276000085010101")
        self.assertEqual(result["blocks"], (len(image) + 4 + 239) // 240)
        self.assertEqual(vc.aids("app"), [NTAG_APPLET])
        self.assertEqual(vc.aids("loadfile"), [NTAG_PACKAGE])
        # package | applet | instance | privileges (three zero bytes, as the reference sends) | install parameters C9 00 | token length
        data = h("07D2760000850101" + "08D276000085010101" + "08D276000085010101" + "03" + "000000" + "02C900" + "00")
        apdu = vc.sent(0xE6)[1]  # MACed: Lc counts the 8-byte SCP02 MAC that follows the data
        self.assertEqual(apdu[:6], h("84E60C00") + bytes([len(data) + 8, len(NTAG_PACKAGE)]))
        self.assertEqual(apdu[5:5 + len(data)], data)
        self.assertTrue(auth.delete(NTAG_PACKAGE))
        self.assertEqual((vc.aids("app"), vc.aids("loadfile")), ([], []))


class ExplicitOnlyTests(unittest.TestCase):
    """Nothing outside the manager may be able to start a secure channel."""

    # names that open, wrap or parse a secure channel
    TOKENS = ("INS_INITIALIZE_UPDATE", "INS_EXTERNAL_AUTHENTICATE", "build_initialize_update",
              "parse_initialize_update", "SCP02Session", "SCP03Session", "SecureSession",
              "GPManager", "AuthenticatedCard", "external_authenticate",
              "javacard.gp", "keystore.javacard import gp", "from .gp ", "import gp")
    ALLOWED = set(GP_MANAGER_FILES)

    def sources(self):
        root = os.path.join(REPO, "src")
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.endswith(".py"):
                    full = os.path.join(dirpath, name)
                    yield full, os.path.relpath(full, root).replace("\\", "/")

    def test_no_secure_channel_outside_the_manager(self):
        offenders = []
        for full, rel in self.sources():
            if rel in self.ALLOWED:
                continue
            with open(full, "r", encoding="utf-8") as f:
                text = f.read()
            for token in self.TOKENS:
                if token in text:
                    offenders.append((rel, token))
        self.assertEqual(offenders, [])

    def test_the_scan_sees_the_manager(self):
        # the scan must be able to fail: the manager itself has the tokens
        full = os.path.join(REPO, "src", GP_DIR, "manager.py")
        with open(full, "r", encoding="utf-8") as f:
            text = f.read()
        found = [t for t in self.TOKENS if t in text]
        self.assertIn("build_initialize_update", found)
        self.assertIn("GPManager", found)

    # by name: the modules that run before the user has said anything. On
    # this line there is no detector class — each keystore class probes its
    # own card in is_available().
    EARLY = ("main.py", os.path.join("keystore", "javacard", "__init__.py"),
             os.path.join("keystore", "javacard_keystore.py"),
             os.path.join("keystore", "memorycard.py"),
             os.path.join("keystore", "satochip.py"), "test_mode.py")

    def test_boot_and_detect_paths_do_not_import_it(self):
        for rel in self.EARLY:
            full = os.path.join(REPO, "src", rel)
            # the test console leaves the release image: it is frozen from hil/
            # in the HIL, debug and unix builds, so it is still an early path
            if not os.path.exists(full) and os.path.exists(os.path.join(REPO, "hil", rel)):
                full = os.path.join(REPO, "hil", rel)
            with open(full, "r", encoding="utf-8") as f:
                text = f.read()
            for token in self.TOKENS:
                self.assertNotIn(token, text, "%s references %s" % (rel, token))

    # What only the card manager may send: its instructions (INITIALIZE
    # UPDATE, GET DATA, DELETE, INSTALL, LOAD) and a SELECT of anything under
    # the GP RID A000000003.
    CARD_MANAGER_INS = (0x50, 0xE2, 0xE4, 0xE6, 0xE8, 0xCA)
    GP_RID = b"\xA0\x00\x00\x00\x03"

    @classmethod
    def card_manager_commands(cls, apdus):
        found = []
        for apdu in apdus:
            if apdu[1] in cls.CARD_MANAGER_INS:
                found.append("INS %02X" % apdu[1])
            elif apdu[1] == 0xA4 and apdu[5:5 + apdu[4]].startswith(cls.GP_RID):
                found.append("SELECT under the GP RID")
        return found

    def test_detection_never_reaches_the_card_manager(self):
        from keystore.memorycard import MemoryCard
        from keystore.satochip import Satochip

        class Conn(object):
            T1_protocol = 1

            def __init__(self):
                self.log = []

            def isCardInserted(self):
                return True

            def connect(self, *args):
                pass

            def disconnect(self):
                pass

            def transmit(self, apdu):
                apdu = bytes(apdu)
                self.log.append(apdu)
                # a SELECT is answered, everything else is refused
                if apdu[1] == 0xA4:
                    return [b"", 0x90, 0x00]
                return [b"", 0x6A, 0x82]

        import time
        # on the board `time` is utime; under CPython the probe's sleep_ms
        # would raise before anything is sent
        saved_sleep_ms = getattr(time, "sleep_ms", None)
        time.sleep_ms = lambda ms: None
        try:
            for keystore in (MemoryCard, Satochip):
                with self.subTest(keystore=keystore.__name__):
                    conn = Conn()
                    own = "connection" in vars(keystore)
                    saved = vars(keystore).get("connection")
                    keystore.connection = conn
                    try:
                        keystore.is_available()
                    finally:
                        if own:
                            keystore.connection = saved
                        else:
                            del keystore.connection
                    self.assertNotEqual([], conn.log, "the probe sent nothing")
                    self.assertEqual([], self.card_manager_commands(conn.log))
        finally:
            if saved_sleep_ms is None:
                del time.sleep_ms
            else:
                time.sleep_ms = saved_sleep_ms

    def test_the_scan_sees_a_card_manager_command(self):
        # the check must be able to fail
        selects_card_manager = h("00A4040007A0000000030000")
        install = h("84E60C00")
        applet_selects_and_status = [h("00A40400085361746F6368697000"), h("003D000000")]
        self.assertEqual(["SELECT under the GP RID"], self.card_manager_commands([selects_card_manager]))
        self.assertEqual(["INS E6"], self.card_manager_commands([install]))
        self.assertEqual([], self.card_manager_commands(applet_selects_and_status))

    def test_sessions_refuse_to_be_used_before_external_authenticate(self):
        from keystore.javacard.gp import scp02
        session = scp02.SCP02Session(KEYS02, h("0011223344556677"))
        session.s_mac = h(SCP02_0001["s_mac"])
        conn = card()
        self.assertRaises(ProtocolError, session.send, conn, 0xF2, 0x40, 0x02, b"\x4F\x00")


if __name__ == "__main__":
    unittest.main()
