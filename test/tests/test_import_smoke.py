import sys
import unittest


class ImportSmokeTest(unittest.TestCase):
    """The wallet's boot import chain, on the engine that ships it.

    main.py is the first module the board runs, and everything it pulls in at
    import time has to import cleanly or the device is left in the REPL before
    the first screen. The apps are imported after unlock. No other test module
    imports any of it, so a broken import chain passes every other check.

    Written for the MicroPython runner (make test): no f-strings.

    Runs in its own interpreter (test/run_wallet_smoke.py). Importing the
    wallet takes about 1.3 MB of the engine's 2 MB heap, and the main suite
    has less than that left by the time its tests have loaded.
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
