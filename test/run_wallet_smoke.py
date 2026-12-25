"""Runs the wallet smoke tests in their own interpreter.

Two things need the whole wallet loaded, which takes about 1.3 MB of the
engine's 2 MB heap:

- the boot import chain (main, specter, every app), and
- which images start the HIL console (main._attach_test_mode).

The main suite (run_tests.py) loads every test module into one heap and has
less than that left by the time its tests have loaded; together they ran out
of memory on CI (MemoryError in apps/wallets/app.py). Same sources and path
set-up as run_tests.py.
"""
import sys
sys.path.append('../src')
sys.path.append('../hil')
sys.path.append('../f469-disco/libs/common')
sys.path.insert(1, '../f469-disco/libs/common/embit/src')
sys.path.append('../f469-disco/libs/unix')
sys.path.append('../f469-disco/usermods/udisplay_f469/display_unixport')
sys.path.append('../f469-disco/tests')
sys.path.append('tests')

import unittest
import test_import_smoke
import test_boot_console

suite = unittest.TestSuite()
for module in (test_import_smoke, test_boot_console):
    for name in dir(module):
        case = getattr(module, name)
        if isinstance(case, type) and issubclass(case, unittest.TestCase):
            suite.addTest(case)
result = unittest.TestRunner().run(suite)
sys.exit(result.failuresNum > 0 or result.errorsNum > 0)
