"""CANable 2.0 with candleLight firmware (gs_usb), opened in LISTEN-ONLY mode.

python-can's GsUsbBus always starts the device in normal mode (it ACKs
frames and may send error frames). For sniffing a car we want listen-only,
so we patch the start flags while the bus is being created, and then
verify the device really accepted listen-only.
"""
from __future__ import annotations

import logging
import os
import sys
import threading

from can.exceptions import CanInitializationError

log = logging.getLogger(__name__)
_patch_lock = threading.Lock()
_libusb_ready = False


def ensure_libusb() -> None:
    """On Windows, pyusb needs libusb-1.0.dll. The pip package
    'libusb-package' ships it; load it before gs_usb looks for it."""
    global _libusb_ready
    if _libusb_ready:
        return
    try:
        import usb.backend.libusb1 as libusb1
        try:
            import libusb_package
            libusb1.get_backend(find_library=libusb_package.find_library)
        except ImportError:
            libusb1.get_backend()
    except Exception as exc:  # noqa: BLE001
        log.warning("libusb load problem: %s", exc)
    _libusb_ready = True


def scan_devices() -> list[str]:
    """Return a human label for every gs_usb device found."""
    ensure_libusb()
    try:
        from gs_usb.gs_usb import GsUsb
        devs = GsUsb.scan()
    except Exception as exc:  # noqa: BLE001
        log.info("gs_usb scan failed: %s", exc)
        return []
    out = []
    for i, d in enumerate(devs):
        try:
            serial = d.serial_number
        except Exception:  # noqa: BLE001
            serial = "?"
        out.append(f"{i}: candleLight {serial}")
    return out


def open_gs_usb(index: int, bitrate: int, listen_only: bool = True):
    ensure_libusb()
    from can.interfaces.gs_usb import GsUsbBus
    from gs_usb import gs_usb as gs_mod
    from gs_usb.constants import GS_CAN_MODE_LISTEN_ONLY

    if not listen_only:
        raise CanInitializationError("Phase 1: only listen-only is allowed")

    with _patch_lock:
        original = gs_mod.GsUsb.start

        def start_listen_only(self, flags=None):
            if flags is None:
                flags = gs_mod.GS_CAN_MODE_HW_TIMESTAMP
            return original(self, flags | GS_CAN_MODE_LISTEN_ONLY)

        gs_mod.GsUsb.start = start_listen_only
        try:
            bus = GsUsbBus(channel=index, index=index, bitrate=bitrate)
        except Exception as exc:  # noqa: BLE001
            hint = ""
            if sys.platform == "win32":
                hint = (" (Windows: is the CANable on candleLight firmware? "
                        "If it shows as a COM port it has slcan firmware.)")
            raise CanInitializationError(f"gs_usb open failed: {exc}{hint}") from exc
        finally:
            gs_mod.GsUsb.start = original

    flags = bus.gs_usb.device_flags or 0
    if not flags & GS_CAN_MODE_LISTEN_ONLY:
        try:
            bus.gs_usb.stop()       # take it off the bus immediately
            bus.shutdown()
        except Exception:  # noqa: BLE001 - the refusal below matters more
            pass
        raise CanInitializationError(
            "This device did not accept LISTEN-ONLY mode. Refusing to connect "
            "(it would ACK frames on the car bus). Update candleLight firmware.")
    bus.channel_info = f"gs_usb #{index} (listen-only)"
    return bus


if os.name == "nt":
    # make sure DLL search works even before the first scan
    try:
        ensure_libusb()
    except Exception:  # noqa: BLE001
        pass
