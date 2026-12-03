"""Fake car bus for practising without a car (and for tests).

It is NOT Karma data. It just behaves like a typical bus: fast periodic
frames, a counter + checksum message, a 'gear' message that changes every
few seconds, a 'lights' bit, and some messages that never change.
"""
from __future__ import annotations

import math
import random
import time
from typing import Optional

import can


class DemoBus(can.BusABC):
    def __init__(self, channel: str = "demo", seed: int = 1, **kwargs) -> None:
        self.channel_info = f"demo:{channel}"
        self._rnd = random.Random(seed)
        self._t0 = time.time()
        off = 0x10 * (seed - 1)
        # (id, period_s)
        self._sched = [
            [0x0C9 + off, 0.010],   # engine: rpm + counter + checksum
            [0x1F5 + off, 0.025],   # gear
            [0x3E9 + off, 0.020],   # wheel speed
            [0x4C1 + off, 0.100],   # temperature
            [0x3C1 + off, 0.200],   # body: lights / doors
            [0x120 + off, 0.500],   # static
            [0x18FEF100 + seed, 0.100],  # an extended id
        ]
        now = time.time()
        for s in self._sched:
            s.append(now + self._rnd.random() * s[1])
        self._counter = 0
        super().__init__(channel=channel, **kwargs)

    def _payload(self, can_id: int, t: float) -> bytes:
        base = can_id & 0xFFF if can_id < 0x800 else 0xFFFF
        el = t - self._t0
        if base in (0x0C9, 0x0D9):
            rpm = int(800 + 2200 * max(0.0, math.sin(el / 4)))
            self._counter = (self._counter + 1) & 0x0F
            d = [0x00, (rpm * 4) >> 8 & 0xFF, (rpm * 4) & 0xFF, 0x00, 0x7F, 0x00, 0x00,
                 self._counter]
            d[7] |= ((sum(d) & 0x0F) << 4)          # fake checksum nibble
            return bytes(d)
        if base in (0x1F5, 0x205):
            gear = [0x0F, 0x0E, 0x0D, 0x01][int(el / 6) % 4]   # P R N D
            return bytes([gear, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
        if base in (0x3E9, 0x3F9):
            v = int(max(0.0, math.sin(el / 4)) * 3000)
            return bytes([v >> 8, v & 0xFF] * 4)
        if base in (0x4C1, 0x4D1):
            return bytes([0x00, 40 + 90 - int(90 * math.exp(-el / 60)), 0, 0, 0, 0, 0, 0])
        if base in (0x3C1, 0x3D1):
            lights = 0x04 if int(el / 7) % 2 else 0x00
            return bytes([0x00, lights, 0x00, 0x80])
        if can_id > 0x7FF:
            return bytes([0xFF, 0xFF, 0x12, 0x34, 0xFF, 0xFF, 0xFF, 0xFF])
        return bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])

    def _recv_internal(self, timeout: Optional[float]):
        nxt = min(self._sched, key=lambda s: s[2])
        wait = nxt[2] - time.time()
        if wait > 0:
            if timeout is not None and wait > timeout:
                time.sleep(timeout)
                return None, False
            time.sleep(wait)
        nxt[2] += nxt[1] * (0.98 + 0.04 * self._rnd.random())
        now = time.time()
        data = self._payload(nxt[0], now)
        return can.Message(timestamp=now, arbitration_id=nxt[0],
                           is_extended_id=nxt[0] > 0x7FF, data=data), False

    def send(self, msg, timeout=None):
        raise can.CanOperationError("Transmit is disabled (phase 1: listen-only)")
