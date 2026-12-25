import asyncio
import sys
from unittest import TestCase
from test_mode import TestMode
import platform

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


def run_on(tm, cmd):
    coro = tm._process_command(cmd)
    try:
        coro.send(None)
    except StopIteration:
        return tm  # finished: nothing on this path had to wait
    # the path yielded: give it a loop
    asyncio.get_event_loop().run_until_complete(coro)
    return tm


def run(cmd):
    return run_on(Recorder(), cmd)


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


class WireUART(FakeUART):
    """The VCP with a clock on it: a byte is 10 bits at 115200 baud.

    Pixel payloads are counted, not kept - a framebuffer is 3 MB."""

    def __init__(self):
        FakeUART.__init__(self)
        self.now = 0.0
        self.fb_events = 0

    def write(self, data):
        data = bytes(data)
        self.now += len(data) * 10.0 / 115200
        if b'"fb"' in data:
            self.fb_events += 1
            return
        FakeUART.write(self, data)


class Watchdog:
    """The board's IWDG: 30 s without a feed is a reset."""

    PERIOD = 30.0

    def __init__(self, uart):
        self.uart = uart
        self.fed_at = [0.0]

    def feed(self):
        self.fed_at.append(self.uart.now)

    def resets(self):
        """Resets so far: one per feedless stretch longer than the period."""
        resets, previous = 0, self.fed_at[0]
        for fed in self.fed_at[1:] + [self.uart.now]:
            if fed - previous > self.PERIOD:
                resets += 1
            previous = fed
        return resets


class _BlackFramebuffer:
    def __getitem__(self, addr):
        return -16777216  # 0xFF000000, opaque black, signed the way the port reads it


class Framebuffer:
    """The machine module of a board: mem32 over that framebuffer."""

    mem32 = _BlackFramebuffer()


class OnTheBoard(Recorder):
    """The console with what the board has: the VCP, the watchdog."""

    def __init__(self):
        Recorder.__init__(self)
        self.uart = WireUART()
        self.wdt = Watchdog(self.uart)
        self._wdt = self.wdt


def restore(name, module):
    if module is None:
        del sys.modules[name]
    else:
        sys.modules[name] = module


def on_the_board(tm, cmd):
    """Run a command with what the board has and the simulator lacks:
    a framebuffer behind machine.mem32."""
    machine, simulator = sys.modules.get("machine"), platform.simulator
    sys.modules["machine"] = Framebuffer()
    platform.simulator = False
    try:
        return run_on(tm, cmd)
    finally:
        restore("machine", machine)
        platform.simulator = simulator


class SleepsOnTheClock:
    """Stands in for asyncio inside a command: sleep_ms passes on the wire's
    clock, not in real time."""

    def __init__(self, uart):
        self.uart = uart

    async def sleep_ms(self, ms):
        self.uart.now += ms / 1000.0


class ConsoleOnTheBoard(TestCase):

    def test_a_full_framebuffer_dump_does_not_starve_the_watchdog(self):
        # 800x480 pixels are 1500 chunks, 4.5 minutes on the wire; the
        # watchdog period is 30 s. On the board the dump died with the
        # 63rd chunk, twice.
        tm = on_the_board(OnTheBoard(), "TEST_FB_DUMP")
        self.assertEqual(0, tm.wdt.resets())
        self.assertEqual(1500, tm.uart.fb_events)

    def test_waiting_for_a_keystore_feeds_the_watchdog(self):
        # The wait is 30 s, the watchdog period is 30 s: unfed, the board
        # reset instead of answering.
        tm = OnTheBoard()
        asyncio_module = sys.modules.get("asyncio")
        sys.modules["asyncio"] = SleepsOnTheClock(tm.uart)
        try:
            run_on(tm, "TEST_WAIT_READY")
        finally:
            restore("asyncio", asyncio_module)
        self.assertTrue(b"ERROR:timeout_waiting_for_ready" in tm.uart.out, repr(tm.uart.out))
        self.assertTrue(len(tm.wdt.fed_at) > 1, "not fed while waiting")

    def test_a_region_dump_dumps_that_region_only(self):
        tm = on_the_board(OnTheBoard(), "TEST_FB_DUMP:8,16,64,32")
        self.assertEqual(1, tm.uart.out.count(b"\nOK:FB:"))  # the result event quotes the reply
        self.assertTrue(b"\nOK:FB:64:32:8\n" in tm.uart.out, repr(tm.uart.out))
        self.assertEqual(8, tm.uart.fb_events)
