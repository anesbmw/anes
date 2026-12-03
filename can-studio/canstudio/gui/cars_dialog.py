"""Manage vehicles: add / edit / delete. Each car owns its sessions and saved devices."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr
from ..recorder import Store


class CarForm(QDialog):
    def __init__(self, parent=None, car: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("car_edit") if car else tr("car_add"))
        lay = QVBoxLayout(self)
        form = QFormLayout()
        lay.addLayout(form)
        car = car or {}
        self.name = QLineEdit(car.get("name") or "")
        self.name.setPlaceholderText(tr("car_name_hint"))
        self.model = QLineEdit(car.get("model") or "")
        self.model.setPlaceholderText(tr("car_model_hint"))
        self.vin = QLineEdit(car.get("vin") or "")
        self.notes = QLineEdit(car.get("notes") or "")
        form.addRow(tr("car_name"), self.name)
        form.addRow(tr("car_model"), self.model)
        form.addRow("VIN", self.vin)
        form.addRow(tr("notes"), self.notes)
        self.err = QLabel("")
        self.err.setStyleSheet("color:#c00;")
        lay.addWidget(self.err)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _ok(self) -> None:
        if not self.name.text().strip():
            self.err.setText(tr("car_name_needed"))
            return
        self.accept()

    def values(self) -> tuple[str, str, str, str]:
        return (self.name.text().strip(), self.model.text().strip(),
                self.vin.text().strip(), self.notes.text().strip())


class CarsDialog(QDialog):
    def __init__(self, store: Store, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(tr("cars_manage"))
        self.resize(700, 380)
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        for key, fn in (("car_add", self._add), ("car_edit", self._edit),
                        ("delete", self._delete)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [tr("car_name"), tr("car_model"), "VIN", tr("notes"), tr("sessions")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.doubleClicked.connect(self._edit)
        lay.addWidget(self.table, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.accept)
        lay.addWidget(bb)
        self.refresh()

    def refresh(self) -> None:
        cars = self.store.cars()
        self.table.setRowCount(len(cars))
        for r, c in enumerate(cars):
            for col, v in enumerate((c["name"], c["model"], c["vin"], c["notes"], c["sessions"])):
                it = QTableWidgetItem("" if v is None else str(v))
                if col == 0:
                    it.setData(Qt.UserRole, c["id"])
                self.table.setItem(r, col, it)

    def _selected(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.store.car(self.table.item(rows[0].row(), 0).data(Qt.UserRole))

    def _add(self) -> None:
        f = CarForm(self)
        if f.exec():
            try:
                self.store.add_car(*f.values())
            except Exception:  # noqa: BLE001 - unique name
                QMessageBox.warning(self, tr("cars_manage"), tr("car_name_used"))
            self.refresh()

    def _edit(self, *_) -> None:
        car = self._selected()
        if not car:
            return
        f = CarForm(self, car)
        if f.exec():
            try:
                self.store.update_car(car["id"], *f.values())
            except Exception:  # noqa: BLE001
                QMessageBox.warning(self, tr("cars_manage"), tr("car_name_used"))
            self.refresh()

    def _delete(self) -> None:
        car = self._selected()
        if not car:
            return
        if len(self.store.cars()) <= 1:
            QMessageBox.information(self, tr("cars_manage"), tr("car_last"))
            return
        if QMessageBox.question(self, tr("delete"),
                                tr("car_confirm_delete", name=car["name"], n=car["sessions"])) \
                == QMessageBox.Yes:
            self.store.delete_car(car["id"])
            self.refresh()
