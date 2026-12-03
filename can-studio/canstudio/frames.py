"""The basic object that moves through the whole program: one CAN frame."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class Frame:
    t: float          # host time (time.time()), same clock for every bus
    bus: str          # bus name chosen by the user, e.g. "PT-CAN"
    can_id: int
    ext: bool         # 29-bit extended id
    dlc: int
    data: bytes
    rx: bool = True   # False = frame we transmitted (later phases)

    def id_text(self) -> str:
        return f"{self.can_id:08X}" if self.ext else f"{self.can_id:03X}"

    def data_text(self) -> str:
        return " ".join(f"{b:02X}" for b in self.data)
