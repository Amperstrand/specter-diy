"""Runs the import smoke in its own interpreter.

It re-imports main, specter and every app in a fresh module table. The
main suite (run_tests.py) loads every test module into one 2 MB heap; by
the end of it 81 % are taken, and re-importing the app tree on top of that
ran out of heap on a CI runner (feature/port e71d3f6, run 51677801984).
Alone, the smoke starts from an empty heap. Same sources and the same path
set-up as run_tests.py.
"""
import sys
sys.path.append('../src')
sys.path.append('../f469-disco/libs/common')
sys.path.insert(1, '../f469-disco/libs/common/embit/src')
sys.path.append('../f469-disco/libs/unix')
sys.path.append('../f469-disco/usermods/udisplay_f469/display_unixport')
sys.path.append('../f469-disco/tests')

import unittest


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


unittest.main()
