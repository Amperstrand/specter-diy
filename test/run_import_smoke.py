"""Runs the import smoke tests in their own interpreter.

The main suite (run_tests.py) loads every test module into one 2 MB
heap and has little room left; the smoke tests re-import the wallet
(main, specter, every app), which alone takes about 1.3 MB of that
heap. Together they ran out of memory on CI (MemoryError in
apps/wallets/app.py). Same sources and path set-up as run_tests.py.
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

unittest.main('test_import_smoke')
