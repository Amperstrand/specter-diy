"""The test console is frozen only where it is meant to be.

hil/ holds the test console (test_mode.py) and the config that turns it on
(config.py). A release image must carry neither; the HIL, debug and unix
images carry both. The manifests decide that, so this reads the manifests the
way the build does — by executing them — and the Makefile that wires them.
"""
import os
import re
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_DIR = ROOT / "manifests"
CONSOLE = {"test_mode", "config"}


def read_manifest(name):
    """Return (includes, freezes) of one of our manifests. Includes are not followed.

    freeze() arguments are returned as they are written, so two manifests can
    be compared without resolving anything.
    """
    includes, freezes = [], []

    def freeze(root, modules=None):
        freezes.append((root, modules))

    previous = os.getcwd()
    os.chdir(MANIFEST_DIR)
    try:
        exec((MANIFEST_DIR / name).read_text(), {"freeze": freeze, "include": includes.append})
    finally:
        os.chdir(previous)
    return includes, freezes


def resolve(root):
    """Directory a freeze() argument in manifests/ points to, relative to the repo root."""
    return os.path.relpath(os.path.normpath(os.path.join(str(MANIFEST_DIR), root)), ROOT)


def top_level_modules(directory):
    return {path.stem for path in (ROOT / directory).glob("*.py")}


def console_in_frozen_dirs(manifest):
    """Names of console modules that `manifest` would freeze, with the directory holding them."""
    found = []
    for root, _ in read_manifest(manifest)[1]:
        directory = resolve(root)
        for name in top_level_modules(directory) & CONSOLE:
            found.append("%s/%s.py" % (directory, name))
    return sorted(found)


class HilManifestTest(TestCase):
    def test_release_image_carries_neither_the_console_nor_its_config(self):
        self.assertEqual([], console_in_frozen_dirs("disco.py"))

    def test_hil_debug_and_unix_images_carry_both(self):
        for manifest in ("hil.py", "debug.py", "unix.py"):
            with self.subTest(manifest=manifest):
                self.assertEqual(["hil/config.py", "hil/test_mode.py"], console_in_frozen_dirs(manifest))

    def test_hil_is_the_release_image_plus_the_console(self):
        release_includes, release_freezes = read_manifest("disco.py")
        hil_includes, hil_freezes = read_manifest("hil.py")
        self.assertEqual(release_includes, hil_includes)
        self.assertEqual(release_freezes + [("../hil", None)], hil_freezes)

    def test_make_hil_uses_the_hil_manifest_and_its_own_build_directory(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("FROZEN_MANIFEST_HIL ?= ../../../../manifests/hil.py\n", makefile)
        targets = dict(re.findall(r"^([a-z-]*):.*?\n(.*?)(?=\n\n|\Z)", makefile, re.S | re.M))
        hil, disco = targets["hil"], targets["disco"]
        self.assertIn("FROZEN_MANIFEST=$(FROZEN_MANIFEST_HIL)", hil)
        self.assertIn("BUILD=build-$(BOARD)-hil", hil)
        self.assertIn("specter-diy-hil.bin", hil)
        self.assertIn("FROZEN_MANIFEST=$(FROZEN_MANIFEST_DISCO)", disco)
        self.assertNotIn("hil", disco)

    def test_make_debug_uses_its_own_build_directory(self):
        # debug freezes more than disco. In one shared build directory the
        # frozen content is not re-frozen when the manifest shrinks, so
        # `make debug` then `make disco` left the debug image as the release.
        makefile = (ROOT / "Makefile").read_text()
        targets = dict(re.findall(r"^([a-z-]*):.*?\n(.*?)(?=\n\n|\Z)", makefile, re.S | re.M))
        debug, disco = targets["debug"], targets["disco"]
        self.assertIn("FROZEN_MANIFEST=$(FROZEN_MANIFEST_DEBUG)", debug)
        self.assertIn("BUILD=build-$(BOARD)-debug", debug)
        self.assertIn("build-$(BOARD)-debug/firmware", debug)
        self.assertNotIn("debug", disco)
        # the target parser above folds clean: into all: (a recipe-less
        # target ends one newline short), so the clean rule is read whole
        self.assertIn("BUILD=build-$(BOARD)-debug \\\n"
                      "\t\tUSER_C_MODULES=$(USER_C_MODULES) \\\n"
                      "\t\tFROZEN_MANIFEST=$(FROZEN_MANIFEST_DEBUG) clean", makefile)


if __name__ == "__main__":
    for name in ("disco.py", "debug.py", "unix.py"):
        print(name, console_in_frozen_dirs(name))
