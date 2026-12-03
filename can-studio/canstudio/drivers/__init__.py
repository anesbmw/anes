"""One place that knows how to open every kind of device."""
from __future__ import annotations

from dataclasses import asdict, dataclass

KINDS = ("gs_usb", "slcan", "gvret", "demo")


@dataclass
class BusConfig:
    name: str            # user label, e.g. "PT-CAN"
    kind: str            # one of KINDS
    channel: str         # "0" for gs_usb index, "COM5" for serial, "1" for demo seed
    bitrate: int         # bps, 0 = auto (gvret only)
    listen_only: bool = True

    def to_dict(self) -> dict:
        return asdict(self)


def list_serial_ports() -> list[tuple[str, str]]:
    """[(device, description)] e.g. [("COM5", "Silicon Labs CP210x ...")]"""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [(p.device, p.description or "") for p in list_ports.comports()]


def open_bus(cfg: BusConfig):
    """Return a python-can BusABC. Phase 1: everything is receive-only."""
    if not cfg.listen_only:
        raise ValueError("Phase 1: transmit is not available, listen-only only")
    if cfg.kind == "gs_usb":
        from .gsusb import open_gs_usb
        return open_gs_usb(int(cfg.channel or 0), cfg.bitrate or 500_000)
    if cfg.kind == "slcan":
        import can
        return can.Bus(interface="slcan", channel=cfg.channel,
                       bitrate=cfg.bitrate or 500_000, listen_only=True)
    if cfg.kind == "gvret":
        from .gvret import GvretBus
        return GvretBus(channel=cfg.channel, bitrate=cfg.bitrate)
    if cfg.kind == "demo":
        from .demo import DemoBus
        return DemoBus(channel=cfg.name, seed=int(cfg.channel or 1))
    raise ValueError(f"unknown device kind {cfg.kind}")
