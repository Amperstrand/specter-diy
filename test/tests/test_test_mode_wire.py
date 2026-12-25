import asyncio
from unittest import TestCase
from test_mode import TestMode

PIN = "471908"


class FakeUART:
    def __init__(self):
        self.out = b""

    def write(self, data):
        self.out += bytes(data)


class Recorder(TestMode):
    """The console with its two PIN handlers replaced: they only record."""

    def __init__(self):
        TestMode.__init__(self, None)
        self.got = None
        self.uart = FakeUART()
        self.jsonl = True
        self._current_source = 'uart'

    async def _cmd_pin(self, pin):
        self.got = pin
        self._respond("OK:PIN verified")

    async def _cmd_ui_pin(self, pin):
        self.got = pin
        self._respond("OK:PIN entered")


def run(cmd):
    tm = Recorder()
    coro = tm._process_command(cmd)
    try:
        coro.send(None)
    except StopIteration:
        return tm  # finished: nothing on this path had to wait
    # the path yielded: give it a loop
    asyncio.get_event_loop().run_until_complete(coro)
    return tm


def result_event(tm):
    """The one J:{...} result event the console wrote, or None."""
    for line in tm.uart.out.split(b"\n"):
        line = line.strip()
        if line.startswith(b"J:"):
            return line
    return None


class TestModeWire(TestCase):

    def test_pin_argument_never_reaches_the_wire(self):
        for cmd in ("TEST_PIN:" + PIN, "TEST_UI_PIN:" + PIN):
            tm = run(cmd)
            self.assertEqual(PIN, tm.got)  # the handler still gets the argument
            self.assertFalse(PIN.encode() in tm.uart.out,
                             cmd + " was written back: " + repr(tm.uart.out))

    def test_echo_carries_the_command_name(self):
        tm = run("TEST_PIN:" + PIN)
        self.assertTrue(b"[TestMode] CMD: TEST_PIN:<arg>" in tm.uart.out, repr(tm.uart.out))
        tm = run("TEST_GC")
        self.assertTrue(b"[TestMode] CMD: TEST_GC" in tm.uart.out, repr(tm.uart.out))

    def test_result_event_is_reported_under_the_command_name(self):
        # the host correlates a result by cmd == 'TEST_PIN' or cmd starting 'TEST_PIN:'
        tm = run("TEST_PIN:" + PIN)
        event = result_event(tm)
        self.assertTrue(event is not None, repr(tm.uart.out))
        self.assertTrue(b'"cmd": "TEST_PIN"' in event or b'"cmd":"TEST_PIN"' in event, repr(event))
