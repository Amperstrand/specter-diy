"""Runs the GlobalPlatform card manager tests in their own interpreter.

The main suite (run_tests.py) loads every test module into one 2 MB
heap and has little room left; the GP tests are kept out of the
`tests` package for that reason and run here, over the same sources
and the same path set-up as run_tests.py.
"""
import sys
sys.path.append('../src')
sys.path.append('../f469-disco/libs/common')
sys.path.insert(1, '../f469-disco/libs/common/embit/src')
sys.path.append('../f469-disco/libs/unix')
sys.path.append('../f469-disco/usermods/udisplay_f469/display_unixport')
sys.path.append('../f469-disco/tests')
sys.path.append('tests')

import unittest

unittest.main('test_gp')
