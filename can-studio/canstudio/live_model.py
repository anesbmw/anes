"""Per-ID statistics for the live view, kept free of Qt so it can be tested.

Discovery helpers:
  * byte_change_t / bit_change_t : when each byte / bit last changed
  * noise mask : "learn noise" for a few seconds while doing nothing in the
    car; bits that change by themselves (counters, checksums, sensors) are
    remembered and ignored afterwards.
  * baseline   : snapshot of all data; "changed since baseline" then shows
    only IDs whose NON-noise bits differ from the snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .frames import Frame

Key = tuple  # (bus, can_id, ext)


@dataclass
class IdStat:
    bus: str
    can_id: int
    ext: bool
    dlc: int = 0
    data: bytes = b""
    count: int = 0
    first_t: float = 0.0
    last_t: float = 0.0
    hz: float = 0.0
    period_ms: float = 0.0
    _count_at_tick: int = 0
    byte_change_t: list = field(default_factory=lambda: [0.0] * 8)
    bit_change_t: list = field(default_factory=lambda: [0.0] * 64)
    bit_toggles: list = field(default_factory=lambda: [0] * 64)
    noise: int = 0          # 64-bit mask, bit (byte*8 + bit) = noisy
    baseline: bytes | None = None
    dlc_changed: bool = False
    new_after_baseline: bool = False   # ID appeared after the baseline snapshot

    def id_text(self) -> str:
        return f"{self.can_id:08X}" if self.ext else f"{self.can_id:03X}"

    @staticmethod
    def to_int(data: bytes) -> int:
        return int.from_bytes(data.ljust(8, b"\0")[:8], "big")

    @staticmethod
    def bitpos(byte_i: int, bit_i: int) -> int:
        """Position in our 64-bit integer for byte_i (0..7), bit_i (0=LSB)."""
        return (7 - byte_i) * 8 + bit_i

    def diff_from_baseline(self) -> int:
        """Mask of non-noise bits that differ from the baseline (0 = none)."""
        if self.baseline is None:
            return 0
        return (self.to_int(self.data) ^ self.to_int(self.baseline)) & ~self.noise

    def noise_byte_mask(self, byte_i: int) -> int:
        return (self.noise >> ((7 - byte_i) * 8)) & 0xFF


class LiveModel:
    def __init__(self) -> None:
        self.stats: dict[Key, IdStat] = {}
        self.order: list[Key] = []          # sorted keys (table rows)
        self.learning_noise = False
        self.baseline_active = False
        self.total = 0
        self._last_tick = 0.0

    def clear(self) -> None:
        self.stats.clear()
        self.order.clear()
        self.total = 0

    # ---------------------------------------------------------- updating
    def update(self, frames: Iterable[Frame]) -> list[Key]:
        """Feed frames. Returns keys that are NEW (for row insertion)."""
        new_keys = []
        stats = self.stats
        for f in frames:
            k = (f.bus, f.can_id, f.ext)
            st = stats.get(k)
            if st is None:
                st = IdStat(f.bus, f.can_id, f.ext, dlc=f.dlc, data=f.data, first_t=f.t)
                st.new_after_baseline = self.baseline_active
                stats[k] = st
                new_keys.append(k)
            else:
                if f.dlc != st.dlc:
                    st.dlc_changed = True
                old = st.data
                if f.data != old:
                    x = self_xor(old, f.data)
                    t = f.t
                    for i in range(8):
                        if (x >> ((7 - i) * 8)) & 0xFF:
                            st.byte_change_t[i] = t
                    bits = x
                    while bits:
                        low = bits & -bits
                        p = low.bit_length() - 1
                        st.bit_change_t[p] = t
                        st.bit_toggles[p] += 1
                        bits ^= low
                    if self.learning_noise:
                        st.noise |= x
                if st.count:
                    gap = (f.t - st.last_t) * 1000.0
                    st.period_ms = gap if st.period_ms == 0 else st.period_ms * 0.9 + gap * 0.1
                st.dlc = f.dlc
                st.data = f.data
            st.count += 1
            st.last_t = f.t
            self.total += 1
        if new_keys:
            self.order = sorted(stats.keys(), key=lambda k: (k[0], k[2], k[1]))
        return new_keys

    def tick(self, now: float) -> None:
        """Recompute rates (call ~2x per second)."""
        if self._last_tick == 0:
            self._last_tick = now
            for st in self.stats.values():
                st._count_at_tick = st.count
            return
        dt = now - self._last_tick
        if dt <= 0:
            return
        for st in self.stats.values():
            st.hz = (st.count - st._count_at_tick) / dt
            st._count_at_tick = st.count
        self._last_tick = now

    # ---------------------------------------------------------- discovery
    def start_noise_learning(self, reset: bool = True) -> None:
        if reset:
            for st in self.stats.values():
                st.noise = 0
        self.learning_noise = True

    def stop_noise_learning(self) -> None:
        self.learning_noise = False

    def clear_noise(self) -> None:
        for st in self.stats.values():
            st.noise = 0

    def set_baseline(self) -> None:
        self.baseline_active = True
        for st in self.stats.values():
            st.baseline = st.data
            st.new_after_baseline = False

    def clear_baseline(self) -> None:
        self.baseline_active = False
        for st in self.stats.values():
            st.baseline = None
            st.new_after_baseline = False

    def changed_since_baseline(self, st: IdStat) -> bool:
        return st.new_after_baseline or st.diff_from_baseline() != 0


def self_xor(a: bytes, b: bytes) -> int:
    return IdStat.to_int(a) ^ IdStat.to_int(b)
