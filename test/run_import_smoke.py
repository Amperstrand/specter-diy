"""Runs the wallet smoke tests in their own interpreter.

The import smoke re-imports main, specter and every app in a fresh module
table. The main suite (run_tests.py) loads every test module into one 2 MB
heap; by the end of it 81 % are taken, and re-importing the app tree on top
of that ran out of heap on a CI runner (feature/port e71d3f6, run
51677801984). Alone, the smoke starts from an empty heap. Same sources and
the same path set-up as run_tests.py.

The console tests share this interpreter because they need main loaded too:
which images start the HIL console (main._attach_test_mode).
"""
import sys

HIL = '../hil'

sys.path.append('../src')
sys.path.append(HIL)
sys.path.append('../f469-disco/libs/common')
sys.path.insert(1, '../f469-disco/libs/common/embit/src')
sys.path.append('../f469-disco/libs/unix')
sys.path.append('../f469-disco/usermods/udisplay_f469/display_unixport')
sys.path.append('../f469-disco/tests')

import unittest
import main


class ImportSmokeTest(unittest.TestCase):
    """The wallet's boot import chain, on the engine that ships it.

    main.py is the first module the board runs, and everything it pulls in at
    import time has to import cleanly or the device is left in the REPL before
    the first screen. The apps are imported after unlock. No other test module
    imports any of it, so a broken import chain passes every other check.

    Written for the MicroPython runner (make test): no f-strings.
    """

    def _import_fresh(self, name):
        loaded = [m for m in sys.modules if m == name or m.startswith(name + ".")]
        for m in loaded:
            del sys.modules[m]
        return __import__(name)

    def test_main_imports(self):
        main = self._import_fresh("main")
        self.assertTrue(callable(main.main))

    def test_specter_imports(self):
        specter = self._import_fresh("specter")
        self.assertTrue(callable(specter.Specter))

    def test_every_app_imports(self):
        apps = __import__("apps")
        for name in apps.__all__:
            self._import_fresh("apps." + name)


class _Specter:
    pass


class _ConfigWithConsole:
    hil_enabled = True


def _forget(name):
    """Drop a module and its submodules, as an image without them would."""
    for m in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[m]


class BootConsoleTest(unittest.TestCase):
    """Which images start the console (main._attach_test_mode).

    A release image carries neither hil/config.py nor hil/test_mode.py; a
    debug, hil or unix image carries both. The release path is the one every
    shipped device takes, and nothing else executes it: on the unix engine
    both modules are importable, so the tests take them off the path the way
    an image without them would.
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


unittest.main()
