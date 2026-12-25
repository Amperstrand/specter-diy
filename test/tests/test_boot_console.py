import sys
from unittest import TestCase
import main

HIL = '../hil'


class _Specter:
    pass


class _ConfigWithConsole:
    hil_enabled = True


def _forget(name):
    """Drop a module and its submodules, as an image without them would."""
    for m in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[m]


class BootConsoleTest(TestCase):
    """Which images start the console (main._attach_test_mode).

    A release image carries neither hil/config.py nor hil/test_mode.py; a
    debug, hil or unix image carries both. The release path is the one every
    shipped device takes, and nothing else executes it: on the unix engine
    both modules are importable, so the tests take them off the path the way
    an image without them would.

    Runs in its own interpreter (test/run_wallet_smoke.py): it imports main.
    """

    def setUp(self):
        self._hil_on_path = HIL in sys.path
        if self._hil_on_path:
            sys.path.remove(HIL)
        _forget("config")
        _forget("test_mode")

    def tearDown(self):
        if sys.modules.get("config") is _ConfigWithConsole:
            del sys.modules["config"]
        _forget("config")
        _forget("test_mode")
        if self._hil_on_path and HIL not in sys.path:
            sys.path.append(HIL)

    def test_release_image_starts_no_console(self):
        specter = _Specter()
        main._attach_test_mode(specter)
        self.assertIsNone(specter.test_mode)

    def test_config_without_the_console_module_starts_none(self):
        sys.modules["config"] = _ConfigWithConsole
        specter = _Specter()
        main._attach_test_mode(specter)
        self.assertIsNone(specter.test_mode)

    def test_image_with_both_starts_the_console(self):
        sys.modules["config"] = _ConfigWithConsole
        sys.path.append(HIL)
        specter = _Specter()
        main._attach_test_mode(specter)
        self.assertIsNotNone(specter.test_mode)
