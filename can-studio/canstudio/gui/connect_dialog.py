from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..drivers import KINDS, BusConfig, list_serial_ports
from ..i18n import tr

BITRATES = [0, 125_000, 250_000, 500_000, 1_000_000]


class ConnectDialog(QDialog):
    def __init__(self, parent=None, default_name: str = "CAN1", used_names=()) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("connect_title"))
        self.used = set(used_names)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)

        self.kind = QComboBox()
        for k in KINDS:
            self.kind.addItem(tr(f"kind_{k}"), k)
        form.addRow(tr("device_type"), self.kind)

        # channel pages: 0 = gs_usb list, 1 = serial port list, 2 = demo seed
        self.pages = QStackedWidget()
        self.gs_combo = QComboBox()
        self.ser_combo = QComboBox()
        self.ser_combo.setEditable(True)
        self.demo_seed = QSpinBox()
        self.demo_seed.setRange(1, 4)
        for combo in (self.gs_combo, self.ser_combo):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(combo, 1)
            b = QPushButton(tr("refresh"))
            b.clicked.connect(self.refresh_ports)
            h.addWidget(b)
            self.pages.addWidget(w)
        self.pages.addWidget(self.demo_seed)
        form.addRow(tr("port"), self.pages)

        self.bitrate = QComboBox()
        for b in BITRATES:
            self.bitrate.addItem(tr("auto") if b == 0 else f"{b // 1000} kbit/s", b)
        self.bitrate.setCurrentIndex(BITRATES.index(500_000))
        form.addRow(tr("bitrate"), self.bitrate)

        self.name = QLineEdit(default_name)
        self.name.setPlaceholderText(tr("bus_name_hint"))
        form.addRow(tr("bus_name"), self.name)

        self.lo = QCheckBox(tr("listen_only"))
        self.lo.setChecked(True)
        self.lo.setEnabled(False)          # phase 1: forced
        form.addRow("", self.lo)

        self.note = QLabel(tr("listen_only_note"))
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#a60;")
        lay.addWidget(self.hint)

        self.err = QLabel("")
        self.err.setStyleSheet("color:#c00;")
        lay.addWidget(self.err)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

    def _kind_changed(self) -> None:
        k = self.kind.currentData()
        self.pages.setCurrentIndex({"gs_usb": 0, "slcan": 1, "gvret": 1, "demo": 2}[k])
        # "auto" only makes sense for the ESP32 kit
        auto_item = self.bitrate.model().item(0)
        auto_item.setEnabled(k == "gvret")
        if k != "gvret" and self.bitrate.currentData() == 0:
            self.bitrate.setCurrentIndex(BITRATES.index(500_000))
        self.hint.setText(tr("gs_hint") if k == "gs_usb" else "")
        self.refresh_ports()

    def refresh_ports(self) -> None:
        k = self.kind.currentData()
        if k == "gs_usb":
            from ..drivers.gsusb import scan_devices
            self.gs_combo.clear()
            devs = scan_devices()
            for label in devs:
                self.gs_combo.addItem(label, label.split(":")[0])
            if not devs:
                self.gs_combo.addItem(tr("no_devices"), None)
        elif k in ("slcan", "gvret"):
            cur = self.ser_combo.currentText()
            self.ser_combo.clear()
            for dev, desc in list_serial_ports():
                self.ser_combo.addItem(f"{dev}  {desc}", dev)
            if cur:
                i = self.ser_combo.findText(cur)
                if i >= 0:
                    self.ser_combo.setCurrentIndex(i)

    def _channel(self) -> str | None:
        k = self.kind.currentData()
        if k == "gs_usb":
            return self.gs_combo.currentData()
        if k == "demo":
            return str(self.demo_seed.value())
        data = self.ser_combo.currentData()
        if data and self.ser_combo.currentText().startswith(data):
            return data
        txt = self.ser_combo.currentText().strip()
        return txt.split()[0] if txt else None

    def _accept(self) -> None:
        name = self.name.text().strip()
        if not name or name in self.used:
            self.err.setText(tr("name_used"))
            return
        if self._channel() is None:
            self.err.setText(tr("no_devices"))
            return
        self.accept()

    def config(self) -> BusConfig:
        return BusConfig(name=self.name.text().strip(), kind=self.kind.currentData(),
                         channel=self._channel() or "", bitrate=self.bitrate.currentData(),
                         listen_only=True)
