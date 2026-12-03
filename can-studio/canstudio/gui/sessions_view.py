from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QListWidget, QMessageBox, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..recorder import Store


def fmt_dur(s: float) -> str:
    s = int(max(0, s))
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


class SessionsView(QWidget):
    def __init__(self, db_path: str) -> None:
        super().__init__()
        self.store = Store(db_path)
        self.car_id: int | None = None
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        lay.addLayout(bar)
        b = QPushButton(tr("refresh"))
        b.clicked.connect(self.refresh)
        bar.addWidget(b)
        for key, fn in (("export_csv", self._exp_csv), ("export_savvy", self._exp_savvy),
                        ("export_candump", self._exp_candump), ("delete", self._delete)):
            btn = QPushButton(tr(key))
            btn.clicked.connect(fn)
            bar.addWidget(btn)
        bar.addStretch(1)
        self.all_cars = QCheckBox(tr("all_cars"))
        self.all_cars.toggled.connect(self.refresh)
        bar.addWidget(self.all_cars)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["#", tr("col_name"), tr("col_car"), tr("col_scenario"), tr("col_start"),
             tr("col_duration"), tr("col_frames"), tr("col_markers"), tr("notes")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._show_markers)
        split.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(QLabel(tr("markers_of")))
        self.markers = QListWidget()
        rl.addWidget(self.markers)
        split.addWidget(right)
        split.setStretchFactor(0, 3)

        lay.addWidget(QLabel(tr("db_path", p=db_path)))
        self.refresh()

    def set_car(self, car_id: int | None) -> None:
        self.car_id = car_id
        self.refresh()
        self.markers.clear()

    def refresh(self) -> None:
        rows = self.store.sessions(None if self.all_cars.isChecked() else self.car_id)
        self.table.setRowCount(len(rows))
        for r, s in enumerate(rows):
            start = dt.datetime.fromtimestamp(s["started"]).strftime("%Y-%m-%d %H:%M:%S")
            dur = fmt_dur((s["ended"] or s["started"]) - s["started"])
            vals = [s["id"], s["name"], s["car"] or "", s["scenario"] or "", start, dur,
                    s["frames"],
                    s["markers"], s["notes"] or ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if c == 0:
                    it.setData(Qt.UserRole, s["id"])
                self.table.setItem(r, c, it)

    def _sid(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            QMessageBox.information(self, tr("sessions"), tr("select_session"))
            return None
        return self.table.item(rows[0].row(), 0).data(Qt.UserRole)

    def _show_markers(self) -> None:
        self.markers.clear()
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        sid = self.table.item(rows[0].row(), 0).data(Qt.UserRole)
        s = next((x for x in self.store.sessions() if x["id"] == sid), None)
        if not s:
            return
        for t, label in self.store.markers(sid):
            self.markers.addItem(f"{t - s['started']:9.3f} s   {label}")

    def _export(self, method, ext: str, filt: str) -> None:
        sid = self._sid()
        if sid is None:
            return
        name = self.table.item(self.table.currentRow(), 1).text()
        safe = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_") or "session"
        default = str(Path(self.store.path).parent / f"{sid}_{safe}{ext}")
        path, _ = QFileDialog.getSaveFileName(self, tr(filt), default, f"*{ext}")
        if not path:
            return
        n = method(sid, path)
        QMessageBox.information(self, tr("sessions"), tr("exported", n=n, path=path))

    def _exp_csv(self):
        self._export(self.store.export_csv, ".csv", "export_csv")

    def _exp_savvy(self):
        self._export(self.store.export_savvycan, "_savvycan.csv", "export_savvy")

    def _exp_candump(self):
        self._export(self.store.export_candump, ".log", "export_candump")

    def _delete(self):
        sid = self._sid()
        if sid is None:
            return
        if QMessageBox.question(self, tr("delete"), tr("confirm_delete", sid=sid)) \
                == QMessageBox.Yes:
            self.store.delete_session(sid)
            self.refresh()
            self.markers.clear()
