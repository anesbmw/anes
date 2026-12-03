"""Runs one reader thread per connected bus and hands frames to 'sinks'.

No Qt in here, so it can be tested and later reused by other tools.
Phase 1: there is NO transmit path in this file at all.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

from .drivers import BusConfig, open_bus
from .frames import Frame

log = logging.getLogger(__name__)


@dataclass
class BusState:
    cfg: BusConfig
    status: str = "connecting"       # connecting / connected / error / closed
    error: str = ""
    frames: int = 0
    error_frames: int = 0
    info: str = ""
    bus: object = None
    thread: Optional[threading.Thread] = None
    stop: threading.Event = field(default_factory=threading.Event)


class BusManager:
    def __init__(self) -> None:
        self.buses: dict[str, BusState] = {}
        self._sinks: list[deque] = []
        self._lock = threading.Lock()
        self.on_change: Optional[Callable[[str], None]] = None   # called from threads

    # ---------------------------------------------------------------- sinks
    def add_sink(self, maxlen: int = 500_000) -> deque:
        """A deque that receives every Frame. Consumers popleft() from it."""
        d: deque = deque(maxlen=maxlen)
        with self._lock:
            self._sinks = self._sinks + [d]     # copy-on-write: readers never lock
        return d

    def remove_sink(self, d: deque) -> None:
        with self._lock:
            self._sinks = [s for s in self._sinks if s is not d]

    # -------------------------------------------------------------- buses
    def connect(self, cfg: BusConfig) -> BusState:
        """Open in a background thread (opening the ESP32 takes ~2 s)."""
        if cfg.name in self.buses and self.buses[cfg.name].status in ("connecting", "connected"):
            raise ValueError(f"bus name '{cfg.name}' already used")
        st = BusState(cfg=cfg)
        self.buses[cfg.name] = st
        st.thread = threading.Thread(target=self._run, args=(st,), daemon=True,
                                     name=f"bus-{cfg.name}")
        st.thread.start()
        return st

    def disconnect(self, name: str) -> None:
        st = self.buses.get(name)
        if not st:
            return
        st.stop.set()
        if st.thread:
            st.thread.join(timeout=2)
        self.buses.pop(name, None)
        self._changed(name)

    def disconnect_all(self) -> None:
        for name in list(self.buses):
            self.disconnect(name)

    def _changed(self, name: str) -> None:
        if self.on_change:
            try:
                self.on_change(name)
            except Exception:  # noqa: BLE001
                log.exception("on_change")

    def _run(self, st: BusState) -> None:
        name = st.cfg.name
        try:
            st.bus = open_bus(st.cfg)
        except Exception as exc:  # noqa: BLE001
            st.status, st.error = "error", str(exc)
            self._changed(name)
            return
        st.status = "connected"
        st.info = getattr(st.bus, "channel_info", "")
        det = getattr(st.bus, "detected_bitrate", None)
        if det:
            st.info += f"  auto={det}"
        self._changed(name)

        bus = st.bus
        failures = 0
        try:
            while not st.stop.is_set():
                try:
                    msg = bus.recv(0.1)
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    if failures > 20:
                        st.status, st.error = "error", f"read failed: {exc}"
                        self._changed(name)
                        return
                    time.sleep(0.05)
                    continue
                failures = 0
                if msg is None:
                    continue
                if msg.is_error_frame:
                    st.error_frames += 1
                    continue
                f = Frame(time.time(), name, msg.arbitration_id, msg.is_extended_id,
                          msg.dlc, bytes(msg.data), rx=msg.is_rx)
                st.frames += 1
                for sink in self._sinks:
                    sink.append(f)
        finally:
            try:
                bus.shutdown()
            except Exception:  # noqa: BLE001
                pass
            if st.status == "connected":
                st.status = "closed"
