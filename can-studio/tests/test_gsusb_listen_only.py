"""The CANable must be started in LISTEN-ONLY, or we refuse to connect."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gs_usb import gs_usb as gs_mod  # noqa: E402
from gs_usb.constants import GS_CAN_MODE_LISTEN_ONLY  # noqa: E402

from canstudio.drivers import gsusb  # noqa: E402


class FakeUsbDev:
    def __init__(self):
        self.modes = []

    def reset(self):
        pass

    def is_kernel_driver_active(self, _):
        return False

    def ctrl_transfer(self, req_type, req, value, index, data=None, *a):
        if req == 2:                     # _GS_USB_BREQ_MODE
            self.modes.append(bytes(data))
        return b""


def make_fake(feature):
    dev = FakeUsbDev()
    g = gs_mod.GsUsb(dev)
    g.__class__ = type("FakeGsUsb", (gs_mod.GsUsb,), {
        "device_capability": property(lambda self: SimpleNamespace(feature=feature, fclk_can=48_000_000)),
        "set_timing": lambda self, **kw: None,
    })
    return g, dev


@pytest.mark.parametrize("feature,ok", [(0xFF, True), (0x00, False)])
def test_listen_only(monkeypatch, feature, ok):
    g, dev = make_fake(feature)
    monkeypatch.setattr(gs_mod.GsUsb, "scan", classmethod(lambda cls: [g]))
    import can.interfaces.gs_usb as pc
    monkeypatch.setattr(pc.GsUsb, "scan", classmethod(lambda cls: [g]))
    if ok:
        bus = gsusb.open_gs_usb(0, 500_000)
        assert bus.gs_usb.device_flags & GS_CAN_MODE_LISTEN_ONLY
        bus._is_shutdown = True          # skip real USB shutdown
    else:
        with pytest.raises(Exception, match="LISTEN-ONLY"):
            gsusb.open_gs_usb(0, 500_000)
    # the class patch must be removed again
    assert gs_mod.GsUsb.start.__name__ == "start"
