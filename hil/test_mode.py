"""
Test mode for automated Satochip testing via serial.

Commands:
  TEST_PIN:1234           - Unlock with PIN
  TEST_XPUB:m/84h/0h/0h   - Get XPUB at path
  TEST_SIGN:<hex_sighash> - Sign a 32-byte sighash
  TEST_SIGN_AT:<path>:<hex_sighash> - Sign hash at explicit derivation path
  TEST_SET_NETWORK:<net>  - Set device network (main/test/signet/regtest)
  TEST_GET_ADDRESS:<path>:<index> - Get address at derivation path
  TEST_FULL_CHECK         - Comprehensive verification (boot, xpub, sign, address)
  TEST_STATUS             - Get current status
  TEST_BOOT_STATE         - Get detailed boot/readiness state
  TEST_WAIT_READY         - Wait until keystore is ready
  TEST_WALLET_SMOKE       - AEAD roundtrip smoke test using keystore
  TEST_SCREEN             - Get active GUI screen class/title
  TEST_UI_SET:<value>     - Set active screen result value (menus/prompts)
  TEST_UI_PIN:<digits>    - Enter PIN on active PinScreen and submit
  TEST_RESET              - Reset connection

Responses:
  OK:<data>
  ERROR:<message>

A command's argument is never written back to the wire: it may be a PIN, and
the host logs every line it reads. The console echoes the command's name and
reports the name in its result event; the argument reaches the handler only.
"""

import sys
import os
import platform
from binascii import hexlify, unhexlify


class TestMode:
    def __init__(self, specter_ref=None):
        self.specter = specter_ref  # Reference to Specter instance
        self.running = False
        self._current_source = 'stdin'  # Track command source for response routing
        
        # Initialize UART3 VCP for HIL testing on hardware only
        # UART3 uses PB10 (TX) / PB11 (RX) - ST-Link Virtual COM Port
        # NOT the debug UART (platform.py stlk = pyb.UART("YB", 9600))
        self.uart = None
        if not platform.simulator:
            try:
                import pyb
                self.uart = pyb.UART(3, 115200)
                self.uart.init(115200, bits=8, parity=None, stop=1, read_buf_len=512)
            except Exception as e:
                print("[TestMode] UART3 init failed:", e)

        # v2.2.7: UART3-visible exception handler — every task death
        # app-wide writes the traceback to the proven ACM0 carrier
        if self.uart is not None:
            import sys as _sys
            _uart = self.uart  # capture — handler must not touch self
            def _tm_exc_handler(loop, context):
                try:
                    import uio as _uio
                    buf = _uio.StringIO()
                    _sys.print_exception(context.get('exception', context), buf)
                    tb = buf.getvalue()
                    _uart.write(b"[TASK-DIED] " + str(tb)[:200].encode() + b"\r\n")
                except Exception:
                    pass  # last resort: nothing more we can do
            try:
                _sys.set_exception_handler(_tm_exc_handler)
            except Exception:
                pass

        # P6: structured JSON-lines events on the UART channel
        self.jsonl = self.uart is not None
        # V2.2: serialize channel-touching commands (prevents concurrent
        # writers from racing the secure channel — each race costs a session).
        # The vendored f469-disco asyncio (old uasyncio v2) has NO Lock class —
        # asyncio.Lock here killed TestMode's constructor on hardware for all
        # of v2.2.6c-v2.2.9 (AttributeError, caught invisibly in main.py).
        # Shim: serialize where Lock exists (sim), no-op on old asyncio.
        import asyncio as _aio
        if hasattr(_aio, 'Lock'):
            self._ch_lock = _aio.Lock()
        else:
            class _NullLock:
                async def __aenter__(self):
                    pass
                async def __aexit__(self, *a):
                    pass
            self._ch_lock = _NullLock()
        self._last_reply = None
        self._current_cmd = None

        # P6: card hotplug event detection (polled in _command_loop)
        self._card_present = None
        self._hotplug_counter = 0

        # P6 (issue #31): visible HIL indicator - every Menu title gets a badge
        try:
            from gui.screens.menu import Menu
            Menu.HIL_ACTIVE = True
        except Exception as e:
            print("[TestMode] HIL badge unavailable:", e)
        
    def find_javacard_keystore(self):
        """Find any JavaCard keystore instance from active Specter.
        
        Returns the first available JavaCard keystore (Satochip, SeedKeeper, or MemoryCard).
        """
        if self.specter is not None and hasattr(self.specter, 'keystore'):
            ks = self.specter.keystore
            if ks is not None and hasattr(ks, 'NAME'):
                if ks.NAME in ("Satochip", "SeedKeeper", "Smartcard"):
                    return ks
        return None
    
    # Keep backward compatibility alias
    find_satochip = find_javacard_keystore
    def _network_name(self):
        if self.specter is not None and hasattr(self.specter, 'network'):
            return self.specter.network
        return 'main'

    def _coin_type(self):
        from embit.networks import NETWORKS
        net = NETWORKS.get(self._network_name(), NETWORKS['main'])
        return net.get('bip32', 0)

    def _default_account_path(self):
        return "m/84h/%dh/0h" % self._coin_type()
    

    def _uart_write(self, msg):
        """Print-quarantined UART3 write (no-op if UART not available)."""
        if self.uart is not None:
            try:
                self.uart.write((msg + "\r\n").encode())
            except Exception:
                pass

    async def _command_loop(self):
        """Main command processing loop - called from Specter.setup()."""
        import asyncio

        self.running = True
        # v2.2.17: pin the asyncio resolution at boot — the vendored v3.0.0
        # (frozen, has Lock) vs the builtin extmod uasyncio (no Lock) shadowing
        # question caused the v2.2.6c-v2.2.9 silence; surface it on the console
        try:
            import asyncio as _ai
            _a = getattr(_ai, "__version__", "?")
            self.uart and self.uart.write(
                b"[TestMode] asyncio v%s Lock=%s\r\n" % (str(_a).encode(), str(hasattr(_ai, "Lock")).encode()))
        except Exception:
            pass

        # v2.2.15: hardware watchdog — the command loop is the bench health
        # proxy; if it stops feeding for 30s (hang, GC crawl, blocking op),
        # the IWDG reboots the board cleanly instead of leaving a wedge.
        # Fed every loop iteration (~100ms) and per FB-dump chunk.
        self._wdt = None
        try:
            from machine import WDT
            self._wdt = WDT(timeout=30000)
        except Exception:
            pass
        buffer = ""

        # T5: FIRST statement — UART3 write on the proven carrier, no print()
        self._hb_count = 0
        if self.uart is not None:
            self.uart.write(b"[TestMode] ALIVE T5\r\n"); import main as _m; _m._dbg('[T] command loop RUNNING, banner written')

        while self.running:
            self._feed_wdt()
            try:
                # Try to read from stdin using uselect (MicroPython)
                try:
                    import uselect as select
                    poller = select.poll()
                    poller.register(sys.stdin, select.POLLIN)
                    
                    result = poller.poll(100)
                    if result:
                        char = sys.stdin.read(1)
                        if char:
                            if char == '\n' or char == '\r':
                                if buffer.strip().startswith('TEST_'):
                                    self._current_source = 'stdin'
                                    await self._process_command(buffer.strip())
                                buffer = ""
                            else:
                                buffer += char
                    else:
                        await asyncio.sleep_ms(50)
                        
                except Exception as e:
                    self._uart_write("[TestMode] Poll error: " + str(e))
                    await asyncio.sleep_ms(100)

                # heartbeat (100 iterations x ~50ms poll timeout = ~5s)
                self._hb_count += 1
                if self._hb_count >= 100 and self.uart is not None:
                    self._hb_count = 0
                    self.uart.write(b"[TestMode] HB\r\n")

                # P6: card hotplug detection + yield after each card op
                if not platform.simulator:
                    self._hotplug_counter += 1
                    if self._hotplug_counter >= 20:
                        self._hotplug_counter = 0
                        if self._hb_count == 1:
                            self._uart_write("T6a:pre-hotplug")
                        self._poll_card_hotplug()
                        if self._hb_count == 1:
                            self._uart_write("T6b:post-hotplug")
                        await asyncio.sleep_ms(0)

                # Poll UART3 VCP for HIL testing (hardware only).
                # readline() can split long commands (74+ chars) if the
                # last bytes haven't arrived when it fires. Read, then
                # if the line is newline-terminated read again — long
                # commands arrive as 2 chunks at 115200 baud.
                if not platform.simulator and self.uart and self.uart.any():
                    try:
                        line = self.uart.readline()
                        if line and not line.endswith(b'\n'):
                            await asyncio.sleep_ms(5)
                            n = self.uart.any()
                            if n:
                                more = self.uart.read(n)
                                if more:
                                    line = line + more
                        if line:
                            cmd_str = line.decode().strip()
                            if cmd_str.startswith('TEST_'):
                                self._current_source = 'uart'
                                await self._process_command(cmd_str)
                    except Exception as e:
                        self._uart_write("[TestMode] UART error: " + str(e))
                        
            except Exception as e:
                self._uart_write("[TestMode] CmdLoop error: " + str(e))
                await asyncio.sleep_ms(100)
    
    def _feed_wdt(self):
        """Feed the hardware watchdog.

        The command loop feeds once per iteration, but it awaits a command
        for that command's whole duration. A command that waits in a loop
        feeds inside its loop, or the IWDG reboots the board mid-command.
        """
        if self._wdt is not None:
            self._wdt.feed()

    async def _process_command(self, cmd):
        """Process a single command.

        Only the command's NAME goes back to the wire. The argument may be a
        PIN (TEST_PIN:..., TEST_UI_PIN:...) and the host keeps a log of every
        line it reads. The name is also what the host correlates a result
        event by.
        """
        name = cmd.split(":", 1)[0]
        self._current_cmd = name
        self._uart_write("[TestMode] CMD: " + (name if name == cmd else name + ":<arg>"))
        
        try:
            if cmd == "TEST_STATUS":
                await self._cmd_status()
            elif cmd.startswith("TEST_PIN:"):
                pin = cmd[9:]
                await self._cmd_pin(pin)
            elif cmd.startswith("TEST_XPUB:"):
                path = cmd[10:]
                await self._cmd_xpub(path)
            elif cmd.startswith("TEST_SIGN:"):
                sighash_hex = cmd[10:]
                await self._cmd_sign(sighash_hex)
            elif cmd.startswith("TEST_SIGN_AT:"):
                payload = cmd[13:]
                await self._cmd_sign_at(payload)
            elif cmd.startswith("TEST_SET_NETWORK:"):
                net = cmd[17:]
                await self._cmd_set_network(net)
            elif cmd == "TEST_RESET":
                await self._cmd_reset()
            elif cmd == "TEST_GC":
                import gc
                self._respond("OK:GC:free=%d:alloc=%d:frag=%d" % (
                    gc.mem_free(), gc.mem_alloc(), 1 - (gc.mem_free() // max(1, (gc.mem_free() + gc.mem_alloc())))))
            elif cmd == "TEST_BOOT_STATE":
                await self._cmd_boot_state()
            elif cmd == "TEST_WAIT_READY":
                await self._cmd_wait_ready()
            elif cmd == "TEST_WALLET_SMOKE":
                await self._cmd_wallet_smoke()
            elif cmd == "TEST_SCREEN":
                await self._cmd_screen()
            elif cmd.startswith("TEST_UI_SET:"):
                value = cmd[12:]
                await self._cmd_ui_set(value)
            elif cmd.startswith("TEST_UI_PIN:"):
                pin = cmd[12:]
                await self._cmd_ui_pin(pin)
            elif cmd.startswith("TEST_GET_ADDRESS:"):
                # Format: TEST_GET_ADDRESS:m/84h/0h/0h/0/0 or TEST_GET_ADDRESS:m/84h/0h/0h:0
                addr_arg = cmd[17:]
                await self._cmd_get_address(addr_arg)
            elif cmd == "TEST_FULL_CHECK":
                await self._cmd_full_check()
            elif cmd == "TEST_FB_DUMP" or cmd.startswith("TEST_FB_DUMP:"):
                raw = cmd[len("TEST_FB_DUMP"):].lstrip(":")
                rargs = [int(a) if a.strip().isdigit() else None
                         for a in raw.split(",")] if raw else []
                while len(rargs) < 4:
                    rargs.append(None)
                await self._cmd_fb_dump(*rargs)
            elif cmd == "TEST_WIPE_SECRETS":
                await self._cmd_wipe_secrets()
            elif cmd == "TEST_REBOOT":
                self._respond("OK:REBOOTING")
                import pyb
                pyb.hard_reset()
            elif cmd == "TEST_CMD_ECHO":
                await self._cmd_echo()
            elif cmd.startswith("TEST_OPEN_EE"):
                await self._cmd_open_ee()
            else:
                self._respond("ERROR:Unknown command")
        except Exception as e:
            self._respond("ERROR:" + str(e))
        finally:
            self._emit_result_event()

    def _event(self, kind, **fields):
        """Emit a structured JSON-lines event on the UART channel.

        Format: one line per event, 'J:' prefix + compact JSON object with an
        "event" key. Host side parses these alongside legacy OK:/ERROR: lines.
        """
        if not self.jsonl or self.uart is None:
            return
        try:
            import json
            fields["event"] = kind
            self.uart.write(("J:" + json.dumps(fields) + "\n").encode())
        except Exception as e:
            pass  # quarantined: event emit failure is non-fatal

    def _emit_result_event(self):
        if self._current_cmd is None:
            return
        reply = self._last_reply or ""
        self._event(
            "result",
            cmd=self._current_cmd,
            ok=reply.startswith("OK"),
            reply=reply,
        )

    def _poll_card_hotplug(self):
        """Emit card insertion/removal events on connection state changes."""
        ks = None
        try:
            ks = self.find_javacard_keystore()
        except Exception:
            ks = None
        conn = getattr(ks, "connection", None) if ks is not None else None
        if conn is None:
            return
        try:
            present = bool(conn.isCardInserted())
        except Exception:
            return
        if self._card_present is not None and present != self._card_present:
            self._event("card", present=present)
        self._card_present = present

    async def _cmd_fb_dump(self, x=None, y=None, rw=None, rh=None):
        """Dump the display framebuffer as chunked ARGB8888 hex events.

        Emits OK:FB:width:height:chunks first, then one 'fb' JSON event per
        chunk (256 pixels = 2048 hex chars each). The framebuffer address
        and format are read from the LTDC layer registers at runtime —
        L1CFBAR holds the active buffer (0xC0000000 on this bench board;
        the old 0xD0000000/RGB565 defaults were wrong for this build).
        Host reassembles to PNG. Hardware only.
        """
        if platform.simulator:
            self._respond("ERROR:No framebuffer in simulator")
            return
        try:
            import config
        except ImportError:
            import config_default as config
        from machine import mem32
        base = getattr(config, "fb_base_address", None)
        if base is None:
            base = mem32[0x400168AC]  # LTDC L1CFBAR — the live layer buffer
        w = getattr(config, "fb_width", 800)
        h = getattr(config, "fb_height", 480)
        # region: TEST_FB_DUMP:x,y,w,h crops in memory-layout coords
        # (480-wide portrait); a full dump is minutes on the wire, so it
        # feeds the watchdog and yields per chunk
        if x is not None and y is not None and rw and rh:
            x0, y0, x1, y1 = x, y, x + rw, y + rh
        else:
            x0, y0, x1, y1 = 0, 0, w, h
        out_w, out_h = x1 - x0, y1 - y0
        total = out_w * out_h
        chunk = 256
        chunks = (total + chunk - 1) // chunk
        self._respond("OK:FB:%d:%d:%d" % (out_w, out_h, chunks))
        import asyncio as _aio2
        emitted, buf = 0, []
        for yy in range(y0, y1):
            row_start = yy * w + x0
            for i in range(out_w):
                buf.append("%08x" % mem32[base + (row_start + i) * 4])
                if len(buf) == chunk:
                    self._event("fb", seq=emitted, argb="".join(buf))
                    emitted += 1
                    buf = []
                    self._feed_wdt()
                    await _aio2.sleep_ms(0)
        if buf:
            self._event("fb", seq=emitted, argb="".join(buf))

    async def _cmd_echo(self):
        """SC-path echo probe: sends CMD_ECHO through the MemoryCard secure channel.
        Discriminates: SC alive + applet responsive = OK; SC dead = error; applet wedged = timeout/6984."""
        async with self._ch_lock:
            ks = self.find_javacard_keystore()
            if ks is None or not hasattr(ks, 'applet'):
                self._respond("ERROR:No keystore")
                return
            try:
                resp = ks.applet.sc.request(b"\x00\x00ping")
                if bytes(resp) == b"ping":
                    self._respond("OK:ECHO:SC_ALIVE")
                else:
                    self._respond("OK:ECHO:MISMATCH:" + str(resp)[:60])
            except Exception as e:
                self._respond("ERROR:ECHO:" + str(e))

    async def _cmd_open_ee(self):
        """Raw-path probe: sends INS 0xB5 directly (no secure channel).
        Discriminates: card ISD responds = OK; no response = card-floor wedge."""
        ks = self.find_javacard_keystore()
        if ks is None or not hasattr(ks, 'connection'):
            self._respond("ERROR:No keystore")
            return
        try:
            conn = ks.connection
            apdu = bytes([0xB0, 0xB5, 0x00, 0x00])
            resp, sw1, sw2 = conn.transmit(apdu)
            sw = (sw1 << 8) | sw2
            self._respond("OK:EE:SW=%04X:LEN=%d" % (sw, len(bytes(resp))))
        except Exception as e:
            self._respond("ERROR:EE:" + str(e))

    async def _cmd_wipe_secrets(self):
        """Delete all card secrets (issue #22 HIL flow).

        Single explicit wipe command instead of per-secret deletes - avoids
        the EEPROM churn that corrupts the SeedKeeper object manager.
        """
        ks = self.find_javacard_keystore()
        applet = getattr(ks, "applet", None) if ks is not None else None
        if applet is None:
            self._respond("ERROR:No javacard keystore/applet")
            return
        headers_fn = getattr(applet, "list_secret_headers", None)
        delete_fn = getattr(applet, "delete_secret", None)
        if headers_fn is None or delete_fn is None:
            self._respond("ERR:NOT_SUPPORTED")
            return
        headers = headers_fn()
        deleted = 0
        for hdr in headers:
            try:
                delete_fn(hdr["id"])
                deleted += 1
            except Exception as e:
                self._event("wipe_error", id=hdr["id"], error=str(e))
        self._respond("OK:WIPED_SECRETS:%d/%d" % (deleted, len(headers)))
    
    def _respond(self, msg, source=None):
        """Send response to the appropriate transport.
        
        Args:
            msg: Response message to send
            source: 'stdin' or 'uart' - if None, uses _current_source
        """
        actual_source = source if source is not None else self._current_source
        self._last_reply = msg.split('\n', 1)[0]
        
        if actual_source == 'uart' and self.uart is not None:
            # Route to UART3 VCP
            try:
                self.uart.write((msg + '\n').encode())
            except Exception as e:
                pass  # quarantined: UART write error during write
                # Fallback to print
                self._uart_write("[TestMode] RESP: " + str(msg))
        else:
            # Route to stdout (stdin source or fallback)
            self._uart_write("[TestMode] RESP: " + str(msg))
    
    async def _cmd_status(self):
        """Get current status."""
        ks = self.find_javacard_keystore()
        status = {
            "keystore_type": ks.NAME if ks else None,
            "keystore_found": ks is not None,
            "card_inserted": ks.connection.isCardInserted() if ks else False,
            "connected": getattr(ks, 'connected', False) if ks else False,
            "unlocked": getattr(ks, '_pin_unlocked', False) if ks else False,
            "fingerprint": hexlify(ks.fingerprint).decode() if ks and hasattr(ks, 'fingerprint') and ks.fingerprint else None,
        }
        self._respond("OK:" + str(status))
    async def _cmd_boot_state(self):
        """Get detailed readiness state for boot diagnostics."""
        ks = self.find_javacard_keystore()
        state = {
            "keystore_type": ks.NAME if ks else None,
            "keystore_found": ks is not None,
            "card_inserted": ks.connection.isCardInserted() if ks else False,
            "connected": getattr(ks, 'connected', False) if ks else False,
            "unlocked": getattr(ks, '_pin_unlocked', False) if ks else False,
            "is_ready": ks.is_ready if ks else False,
            "fingerprint_set": bool(ks and getattr(ks, 'fingerprint', None)),
            "idkey_set": bool(ks and getattr(ks, 'idkey', None)),
            "secret_set": bool(ks and getattr(ks, 'secret', None)),
        }
        self._respond("OK:" + str(state))

    async def _cmd_wait_ready(self):
        """Wait up to 30s for keystore readiness."""
        import asyncio
        timeout_ms = 30000
        elapsed = 0
        while elapsed < timeout_ms:
            self._feed_wdt()
            ks = self.find_javacard_keystore()
            if ks and ks.is_ready:
                self._respond("OK:ready")
                return
            await asyncio.sleep_ms(500)
            elapsed += 500
        self._respond("ERROR:timeout_waiting_for_ready")
    async def _cmd_wallet_smoke(self):
        """Run AEAD roundtrip to verify keystore encryption key availability."""
        ks = self.find_javacard_keystore()
        if not ks:
            self._respond("ERROR:JavaCard keystore not found")
            return
        if not ks.is_ready:
            self._respond("ERROR:Keystore not ready")
            return

        test_file = "/flash/testmode_wallet_smoke.aead"
        try:
            ks.save_aead(test_file, adata=b"tm", plaintext=b"ok")
            adata, plaintext = ks.load_aead(test_file)
            if adata == b"tm" and plaintext == b"ok":
                self._respond("OK:wallet_smoke_passed")
            else:
                self._respond("ERROR:wallet_smoke_mismatch")
        except Exception as e:
            self._respond("ERROR:" + str(e))
        finally:
            try:
                os.remove(test_file)
            except Exception:
                pass
    async def _cmd_screen(self):
        """Return active GUI screen information."""
        gui = getattr(self.specter, 'gui', None) if self.specter else None
        scr = getattr(gui, 'scr', None) if gui else None
        if scr is None:
            self._respond("ERROR:No active screen")
            return
        title = None
        if hasattr(scr, 'title') and scr.title is not None and hasattr(scr.title, 'get_text'):
            try:
                title = scr.title.get_text()
            except Exception:
                title = None
        waiting = getattr(scr, 'waiting', None)
        self._respond("OK:" + str({
            "screen": type(scr).__name__,
            "title": title,
            "waiting": waiting,
        }))

    async def _cmd_ui_set(self, raw_value):
        """Set active screen value for Menu/Prompt-style screens."""
        gui = getattr(self.specter, 'gui', None) if self.specter else None
        scr = getattr(gui, 'scr', None) if gui else None
        if scr is None:
            self._respond("ERROR:No active screen")
            return
        value = raw_value
        if raw_value.isdigit() or (raw_value.startswith('-') and raw_value[1:].isdigit()):
            value = int(raw_value)
        elif raw_value.lower() == 'true':
            value = True
        elif raw_value.lower() == 'false':
            value = False
        try:
            scr.set_value(value)
            self._respond("OK:UI value set")
        except Exception as e:
            self._respond("ERROR:" + str(e))

    async def _cmd_ui_pin(self, pin):
        """Enter PIN on active PinScreen and submit."""
        gui = getattr(self.specter, 'gui', None) if self.specter else None
        scr = getattr(gui, 'scr', None) if gui else None
        if scr is None:
            self._respond("ERROR:No active screen")
            return
        if not hasattr(scr, 'pin') or not hasattr(scr.pin, 'set_text'):
            self._respond("ERROR:Active screen is not PinScreen")
            return
        try:
            scr.pin.set_text(pin)
            if hasattr(scr, 'submit'):
                scr.submit()
            else:
                scr.release()
            self._respond("OK:PIN entered")
        except Exception as e:
            self._respond("ERROR:" + str(e))
    
    async def _cmd_pin(self, pin):
        """Unlock with PIN."""
        ks = self.find_javacard_keystore()
        if not ks:
            self._respond("ERROR:JavaCard keystore not found")
            return
        
        if not ks.connection.isCardInserted():
            self._respond("ERROR:No card inserted")
            return
        
        try:
            async with self._ch_lock:
                # Connect if needed
                if not getattr(ks, 'connected', False):
                    ks.connection.connect(ks.connection.T1_protocol)
                    ks.applet.select()
                    if hasattr(ks.applet, 'init_secure_channel'):
                        ks.applet.init_secure_channel()
                    ks.connected = True

                # Verify PIN
                ks._unlock(pin)
            self._respond("OK:PIN verified")
            
            # Get keystore-specific identity information
            keystore_type = ks.NAME if hasattr(ks, 'NAME') else 'Unknown'
            
            # For Satochip: get authentikey and derive fingerprint
            if keystore_type == "Satochip":
                authentikey_bytes = ks.applet.get_authentikey()
                self._uart_write("[TestMode] Authentikey len: " + str(len(authentikey_bytes) if authentikey_bytes else 0))
                
                if authentikey_bytes:
                    import hashlib
                    from helpers import tagged_hash
                    # Handle different authentikey formats
                    if len(authentikey_bytes) == 65:
                        x = authentikey_bytes[1:33]
                        y_last = authentikey_bytes[64]
                        prefix = b'\x03' if y_last % 2 else b'\x02'
                        compressed = prefix + x
                    elif len(authentikey_bytes) >= 65:
                        x = authentikey_bytes[1:33]
                        y_last = authentikey_bytes[64]
                        prefix = b'\x03' if y_last % 2 else b'\x02'
                        compressed = prefix + x
                    else:
                        print("[TestMode] Unexpected authentikey length:", len(authentikey_bytes))
                        return
                    
                    sha256_hash = hashlib.sha256(compressed).digest()
                    ripemd160 = hashlib.new('ripemd160', sha256_hash).digest()
                    ks.fingerprint = ripemd160[:4]
                    ks.idkey = tagged_hash("satochip idkey", compressed)
                    print("[TestMode] Fingerprint:", hexlify(ks.fingerprint).decode())
                    print("[TestMode] idkey set:", bool(ks.idkey))
            
            # For SeedKeeper: fingerprint is set when mnemonic is loaded
            elif keystore_type == "SeedKeeper":
                # fingerprint is already set by set_mnemonic()
                if hasattr(ks, 'fingerprint') and ks.fingerprint:
                    print("[TestMode] SeedKeeper fingerprint:", hexlify(ks.fingerprint).decode())
                else:
                    print("[TestMode] SeedKeeper: fingerprint not yet set")
            
            # For MemoryCard: fingerprint is derived from card pubkey
            elif keystore_type == "Smartcard":
                if hasattr(ks, 'fingerprint') and ks.fingerprint:
                    print("[TestMode] MemoryCard fingerprint:", hexlify(ks.fingerprint).decode())
                else:
                    print("[TestMode] MemoryCard: fingerprint not yet set")
        
        except Exception as e:
            self._respond("ERROR:" + str(e))
    async def _cmd_xpub(self, path):
        """Get XPUB at path."""
        ks = self.find_javacard_keystore()
        if not ks or not getattr(ks, '_pin_unlocked', False):
            self._respond("ERROR:Not unlocked")
            return
        
        # Only Satochip supports XPUB derivation from the card
        if ks.NAME != "Satochip":
            self._respond("ERROR:This keystore does not support XPUB derivation")
            return
        
        try:
            xpub = ks.get_xpub(path)
            xpub_str = str(xpub)
            self._respond("OK:" + xpub_str)
        except Exception as e:
            self._respond("ERROR:" + str(e))
    async def _cmd_sign(self, sighash_hex):
        """Sign a sighash."""
        ks = self.find_javacard_keystore()
        if not ks or not getattr(ks, '_pin_unlocked', False):
            self._respond("ERROR:Not unlocked")
            return
        
        # Only Satochip supports signing
        if ks.NAME != "Satochip":
            self._respond("ERROR:This keystore does not support signing")
            return
        
        try:
            sighash = unhexlify(sighash_hex)
            if len(sighash) != 32:
                self._respond("ERROR:Sighash must be 32 bytes")
                return
            
            path = self._default_account_path() + "/0/0"
            signature = ks.sign_hash(path, sighash)
            self._respond("OK:" + hexlify(signature).decode())
        except Exception as e:
            self._respond("ERROR:" + str(e))
    async def _cmd_sign_at(self, payload):
        """Sign a sighash at an explicit path.
        Format: m/84h/1h/0h/0/0:<hex_sighash>
        """
        ks = self.find_javacard_keystore()
        if not ks or not getattr(ks, '_pin_unlocked', False):
            self._respond("ERROR:Not unlocked")
            return
        
        # Only Satochip supports signing
        if ks.NAME != "Satochip":
            self._respond("ERROR:This keystore does not support signing")
            return
        
        if ':' not in payload:
            self._respond("ERROR:Invalid format, expected TEST_SIGN_AT:<path>:<hex_sighash>")
            return
        
        try:
            path, sighash_hex = payload.rsplit(':', 1)
            sighash = unhexlify(sighash_hex)
            if len(sighash) != 32:
                self._respond("ERROR:Sighash must be 32 bytes")
                return
            signature = ks.sign_hash(path, sighash)
            self._respond("OK:" + hexlify(signature).decode())
        except Exception as e:
            self._respond("ERROR:" + str(e))
    async def _cmd_set_network(self, net):
        """Set Specter active network and propagate to keystore/apps."""
        if self.specter is None or not hasattr(self.specter, 'set_network'):
            self._respond("ERROR:Specter reference not available")
            return
        valid = {'main', 'test', 'signet', 'regtest'}
        if net not in valid:
            self._respond("ERROR:Unsupported network")
            return
        try:
            self.specter.set_network(net)
            self._respond("OK:network_set:" + net)
        except Exception as e:
            self._respond("ERROR:" + str(e))
    
    async def _cmd_reset(self):
        """Reset connection."""
        ks = self.find_javacard_keystore()
        if ks:
            try:
                ks.connection.disconnect()
            except:
                pass
            ks.connected = False
            ks._pin_unlocked = False
            self._respond("OK:Reset")
        else:
            self._respond("ERROR:No JavaCard keystore found")
    async def _cmd_get_address(self, addr_arg):
        """Get address at derivation path.
        Format: m/84h/0h/0h/0/0 or m/84h/0h/0h:0 (account_path:index)
        """
        ks = self.find_javacard_keystore()
        if not ks or not ks.is_ready:
            self._respond("ERROR:Keystore not ready")
            return
        
        # Only Satochip supports address generation from card
        if ks.NAME != "Satochip":
            self._respond("ERROR:This keystore does not support address generation")
            return
        
        try:
            # Parse argument
            if ':' in addr_arg and not addr_arg.startswith('m'):
                # Format: account_path:index (e.g., m/84h/0h/0h:0)
                account_path, idx_str = addr_arg.rsplit(':', 1)
                idx = int(idx_str)
                full_path = account_path + "/0/" + str(idx)  # receive branch
            else:
                # Format: full path (e.g., m/84h/0h/0h/0/0)
                full_path = addr_arg
            
            print("[TestMode] Getting address for path:", full_path)
            
            # Get xpub at account level
            path_parts = full_path.split('/')
            if len(path_parts) < 6:
                self._respond("ERROR:Path too short, need at least m/purpose/coin/account/branch/index")
                return
            
            account_path = '/'.join(path_parts[:4])  # m/84h/0h/0h
            branch = int(path_parts[4].replace("'", "").replace("h", ""))
            idx = int(path_parts[5].replace("'", "").replace("h", ""))
            
            # Get account xpub
            xpub = ks.get_xpub(account_path)
            print("[TestMode] Account XPUB:", str(xpub))
            
            # Derive address using embit
            from embit.networks import NETWORKS
            from embit import bip32
            net_name = self._network_name()
            net = NETWORKS.get(net_name, NETWORKS['main'])
            
            # Derive child key at branch/index
            child = xpub.derive([branch, idx])
            
            # Generate address based on purpose (assume native segwit for now)
            # For m/84h paths - native segwit (bc1)
            # For m/49h paths - nested segwit (3)
            # For m/44h paths - legacy (1)
            purpose = int(path_parts[1].replace("'", "").replace("h", ""))
            
            if purpose == 84:
                # Native segwit - P2WPKH
                from embit.script import p2wpkh
                script_pubkey = p2wpkh(child)
                address = script_pubkey.address(net)
            elif purpose == 49:
                # Nested segwit - P2SH-P2WPKH
                from embit.script import p2sh, p2wpkh
                script_pubkey = p2sh(p2wpkh(child))
                address = script_pubkey.address(net)
            elif purpose == 44:
                # Legacy - P2PKH
                from embit.script import p2pkh
                script_pubkey = p2pkh(child)
                address = script_pubkey.address(net)
            else:
                # Default to native segwit
                from embit.script import p2wpkh
                script_pubkey = p2wpkh(child)
                address = script_pubkey.address(net)
            
            self._respond("OK:" + address)
            
        except Exception as e:
            print("[TestMode] _cmd_get_address error:", e)
            import sys
            sys.print_exception(e)
            self._respond("ERROR:" + str(e))

    
    async def _cmd_full_check(self):
        """Run comprehensive verification of JavaCard keystore functionality."""
        results = {}
        
        # 1. Check boot state
        ks = self.find_javacard_keystore()
        results['keystore_type'] = ks.NAME if ks else None
        results['keystore_found'] = ks is not None
        
        if not ks:
            self._respond("ERROR:JavaCard keystore not found")
            return
        
        results['card_inserted'] = ks.connection.isCardInserted() if ks else False
        results['connected'] = getattr(ks, 'connected', False)
        results['is_ready'] = ks.is_ready
        results['fingerprint_set'] = bool(getattr(ks, 'fingerprint', None))
        
        if not ks.is_ready:
            self._respond("ERROR:Keystore not ready - " + str(results))
            return
        
        # Satochip-specific tests (XPUB, signing, address)
        if ks.NAME == "Satochip":
            results['idkey_set'] = bool(getattr(ks, 'idkey', None))
            
            # Test XPUB derivation
            try:
                account_path = self._default_account_path()
                xpub = ks.get_xpub(account_path)
                results['xpub_ok'] = True
                results['xpub'] = str(xpub)[:20] + "..."
                results['account_path'] = account_path
            except Exception as e:
                results['xpub_ok'] = False
                results['xpub_error'] = str(e)
            
            # Test signing
            try:
                test_hash = b'\x00' * 32
                sig = ks.sign_hash(self._default_account_path() + "/0/0", test_hash)
                results['sign_ok'] = len(sig) > 0
                results['sign_len'] = len(sig)
            except Exception as e:
                results['sign_ok'] = False
                results['sign_error'] = str(e)
            
            # Test address generation
            try:
                from embit.networks import NETWORKS
                from embit.script import p2wpkh
                net = NETWORKS.get(self._network_name(), NETWORKS['main'])
                expected_hrp = net.get('bech32', 'bc')
                xpub = ks.get_xpub(self._default_account_path())
                child = xpub.derive([0, 0])
                address = p2wpkh(child).address(net)
                results['address_ok'] = address.startswith(expected_hrp + '1')
                results['address'] = address
            except Exception as e:
                results['address_ok'] = False
                results['address_error'] = str(e)
        
        # SeedKeeper-specific
        elif ks.NAME == "SeedKeeper":
            results['xpub_ok'] = 'N/A'
            results['sign_ok'] = 'N/A'
            results['address_ok'] = 'N/A'
            results['idkey_set'] = 'N/A'
            results['mnemonic_loaded'] = bool(getattr(ks, 'fingerprint', None))
        
        # MemoryCard-specific
        elif ks.NAME == "Smartcard":
            results['xpub_ok'] = 'N/A'
            results['sign_ok'] = 'N/A'
            results['address_ok'] = 'N/A'
            results['idkey_set'] = 'N/A'
            results['is_key_saved'] = getattr(ks, 'is_key_saved', False)
        
        # Test AEAD (available for all keystores)
        try:
            test_file = "/flash/testmode_full_check.aead"
            ks.save_aead(test_file, adata=b"chk", plaintext=b"test")
            adata, plaintext = ks.load_aead(test_file)
            results['aead_ok'] = (adata == b"chk" and plaintext == b"test")
            try:
                os.remove(test_file)
            except:
                pass
        except Exception as e:
            results['aead_ok'] = False
            results['aead_error'] = str(e)
        
        # Summary
        all_ok = all([
            results.get('keystore_found'),
            results.get('is_ready'),
            results.get('aead_ok'),
        ])
        
        # For Satochip, also require other tests
        if results.get('keystore_type') == "Satochip":
            all_ok = all_ok and all([
                results.get('fingerprint_set'),
                results.get('idkey_set'),
                results.get('xpub_ok'),
                results.get('sign_ok'),
                results.get('address_ok'),
            ])
        
        results['ALL_OK'] = all_ok
        
        if all_ok:
            self._respond("OK:FULL_CHECK_PASSED - " + str(results))
        else:
            self._respond("ERROR:FULL_CHECK_FAILED - " + str(results))
