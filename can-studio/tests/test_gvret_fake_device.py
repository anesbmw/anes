"""Talk to a fake ESP32 (pseudo-terminal) that answers like the kit firmware."""
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from canstudio.drivers.gvret import GvretBus  # noqa: E402

pytestmark = pytest.mark.skipif(not hasattr(os, "openpty"), reason="needs a pty")


def fake_kit(master: int, stop: threading.Event, seen: list):
    os.write(master, b"=== ESP32 + MCP2515 CAN sniffer (listen-only) ===\r\n")
    binary = False
    speed = 500_000
    buf = b""
    while not stop.is_set():
        try:
            import select
            r, _, _ = select.select([master], [], [], 0.01)
            if r:
                buf += os.read(master, 256)
        except OSError:
            return
        if not binary and b"\xE7\xE7" in buf:
            binary = True
            buf = buf.split(b"\xE7\xE7", 1)[1]
        while binary and len(buf) >= 2 and buf[0] == 0xF1:
            cmd = buf[1]
            if cmd == 0x05 and len(buf) >= 10:
                speed = int.from_bytes(buf[2:6], "little") & 0xFFFFF
                seen.append(("speed", speed, int.from_bytes(buf[2:6], "little") >> 29))
                buf = buf[10:]
            elif cmd == 0x06:
                os.write(master, b"\xF1\x06\x11" + speed.to_bytes(4, "little") + bytes(5))
                buf = buf[2:]
            elif cmd == 0x07:
                os.write(master, b"\xF1\x07\x01\x00\x20\x00\x00\x00")
                buf = buf[2:]
            elif cmd == 0x00:
                seen.append(("TX!",))      # must never happen
                buf = b""
            else:
                break
        if binary:
            os.write(master, b"\xF1\x00" + (1234).to_bytes(4, "little")
                     + (0x1F5).to_bytes(4, "little") + b"\x03\x0E\x00\x01\x00")


def test_gvret_bus_against_fake_kit():
    master, slave = os.openpty()
    stop = threading.Event()
    seen: list = []
    th = threading.Thread(target=fake_kit, args=(master, stop, seen), daemon=True)
    th.start()
    bus = GvretBus(os.ttyname(slave), bitrate=250_000)
    try:
        msgs = [bus.recv(0.5) for _ in range(5)]
        assert all(m is not None and m.arbitration_id == 0x1F5 for m in msgs)
        assert msgs[0].data == bytes([0x0E, 0x00, 0x01])
        assert bus.device_info["listen_only"] is True
        assert bus.device_info["bitrate"] == 250_000
        assert ("speed", 250_000, 0b111) in seen     # enabled + listen-only flags
        with pytest.raises(Exception):
            import can
            bus.send(can.Message(arbitration_id=1, data=[1]))
        assert ("TX!",) not in seen
    finally:
        bus.shutdown()
        stop.set()
