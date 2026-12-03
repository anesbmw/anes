"""GVRET (SavvyCAN serial protocol) adapter for python-can.

Talks to the ESP32 + MCP2515 kit in can-sniffer/esp32_mcp2515_gvret.
Phase 1: RECEIVE ONLY. send() always refuses.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from typing import Optional

import can
from can.exceptions import CanInitializationError, CanOperationError

log = logging.getLogger(__name__)

# Bytes that follow "F1 <cmd>" for every reply the device can send.
# (frames, cmd 0x00, are variable length and handled separately)
_REPLY_LEN = {
    0x01: 4,    # time sync
    0x02: 2,    # digital inputs
    0x03: 10,   # analog inputs
    0x06: 10,   # can bus params
    0x07: 6,    # device info
    0x09: 2,    # keep alive (DE AD)
    0x0C: 1,    # number of buses
    0x0D: 15,   # extended bus info
}


class GvretParser:
    """Byte-stream parser. Feed it raw serial bytes, it returns events.

    Events are tuples:
      ("frame", dev_ts_us, can_id, ext, bus_no, data)
      ("reply", cmd, payload_bytes)
    Anything that is not GVRET (boot text, garbage) is skipped.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self.skipped = 0

    def feed(self, chunk: bytes) -> list:
        self._buf += chunk
        out = []
        b = self._buf
        i = 0
        n = len(b)
        while i < n:
            if b[i] != 0xF1:
                i += 1
                self.skipped += 1
                continue
            if i + 1 >= n:
                break                       # need the command byte
            cmd = b[i + 1]
            if cmd == 0x00:
                if i + 11 > n:
                    break                   # header not complete yet
                dlc = b[i + 10] & 0x0F
                if dlc > 8:                 # not a real frame -> resync
                    i += 1
                    self.skipped += 1
                    continue
                end = i + 12 + dlc          # F1 00 ts4 id4 len1 data chk1
                if end > n:
                    break
                ts = int.from_bytes(b[i + 2:i + 6], "little")
                raw_id = int.from_bytes(b[i + 6:i + 10], "little")
                ext = bool(raw_id & 0x80000000)
                can_id = raw_id & (0x1FFFFFFF if ext else 0x7FF)
                bus_no = b[i + 10] >> 4
                data = bytes(b[i + 11:i + 11 + dlc])
                out.append(("frame", ts, can_id, ext, bus_no, data))
                i = end
            elif cmd in _REPLY_LEN:
                end = i + 2 + _REPLY_LEN[cmd]
                if end > n:
                    break
                out.append(("reply", cmd, bytes(b[i + 2:end])))
                i = end
            else:
                i += 1                      # unknown command: resync
                self.skipped += 1
        del self._buf[:i]
        return out


class GvretBus(can.BusABC):
    """python-can bus for a GVRET serial device (ESP32 kit, M2, Due...).

    channel : serial port, e.g. "COM5" or "/dev/ttyUSB0"
    bitrate : 0 = auto-detect (uses the kit's text command 'a'), else bps
    """

    SERIAL_BAUD = 1_000_000

    def __init__(self, channel: str, bitrate: int = 500_000,
                 serial_baud: int = SERIAL_BAUD, **kwargs) -> None:
        import serial  # pyserial

        self.channel_info = f"GVRET {channel}"
        self._rx: deque[can.Message] = deque()
        self._parser = GvretParser()
        self._lock = threading.Lock()
        self.device_info: dict = {}
        self.detected_bitrate: Optional[int] = None

        try:
            ser = serial.Serial()
            ser.port = channel
            ser.baudrate = serial_baud
            ser.timeout = 0.05
            ser.dtr = False      # try not to reset the ESP32 when opening
            ser.rts = False
            ser.open()
        except Exception as exc:  # noqa: BLE001
            raise CanInitializationError(f"Cannot open {channel}: {exc}") from exc
        self._ser = ser

        # The ESP32 may still reboot when the port opens: wait for the banner.
        time.sleep(1.5)
        ser.reset_input_buffer()

        if bitrate == 0:
            self.detected_bitrate = self._text_autobaud()
        # enter binary GVRET mode
        ser.write(b"\xE7\xE7")
        time.sleep(0.05)
        if bitrate:
            # bit31 = flags valid, bit30 = enabled, bit29 = listen-only
            v = (bitrate & 0xFFFFF) | 0x80000000 | 0x40000000 | 0x20000000
            ser.write(b"\xF1\x05" + v.to_bytes(4, "little") + b"\x00\x00\x00\x00")
            time.sleep(0.3)   # the kit re-inits the MCP2515
        ser.write(b"\xF1\x07\xF1\x06")   # ask device info + bus params

        if not self._wait_for_reply(0x06, 2.0):
            ser.close()
            raise CanInitializationError(
                f"{channel}: no GVRET reply. Is it the ESP32 kit? Close Arduino "
                "Serial Monitor / SavvyCAN, then try again.")
        super().__init__(channel=channel, **kwargs)

    # ------------------------------------------------------------ helpers
    def _text_autobaud(self) -> Optional[int]:
        """Use the kit's text-mode 'a' command before switching to binary."""
        self._ser.write(b"a")
        deadline = time.time() + 6.0
        text = b""
        while time.time() < deadline:
            text += self._ser.read(256)
            m = re.search(rb"Bus speed detected: (\d+)", text)
            if m:
                return int(m.group(1))
            if b"No clean traffic" in text:
                return None
        return None

    def _wait_for_reply(self, cmd: int, timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._pump(0.05, want_reply=cmd):
                return True
        return False

    def _pump(self, timeout: float, want_reply: Optional[int] = None) -> bool:
        """Read serial, parse, queue frames. Returns True if want_reply seen."""
        self._ser.timeout = timeout
        first = self._ser.read(1)
        if not first:
            return False
        chunk = first + self._ser.read(self._ser.in_waiting or 0)
        got = False
        now = time.time()
        for ev in self._parser.feed(chunk):
            if ev[0] == "frame":
                _, ts, can_id, ext, bus_no, data = ev
                self._rx.append(can.Message(
                    timestamp=now, arbitration_id=can_id, is_extended_id=ext,
                    dlc=len(data), data=data, channel=bus_no, is_rx=True))
            else:
                _, rcmd, payload = ev
                if rcmd == 0x06 and len(payload) >= 5:
                    self.device_info["enabled"] = bool(payload[0] & 1)
                    self.device_info["listen_only"] = bool(payload[0] & 0x10)
                    self.device_info["bitrate"] = int.from_bytes(payload[1:5], "little")
                elif rcmd == 0x07 and len(payload) >= 2:
                    self.device_info["build"] = payload[0] | (payload[1] << 8)
                if rcmd == want_reply:
                    got = True
        return got

    # ---------------------------------------------------------- python-can
    def _recv_internal(self, timeout: Optional[float]):
        if self._rx:
            return self._rx.popleft(), False
        with self._lock:
            try:
                self._pump(timeout if timeout else 0.001)
            except Exception as exc:  # noqa: BLE001 - device unplugged etc.
                raise CanOperationError(f"serial error: {exc}") from exc
        if self._rx:
            return self._rx.popleft(), False
        return None, False

    def send(self, msg: can.Message, timeout: Optional[float] = None) -> None:
        raise CanOperationError("Transmit is disabled (phase 1: listen-only)")

    def shutdown(self) -> None:
        super().shutdown()
        try:
            self._ser.close()
        except Exception:  # noqa: BLE001
            pass
