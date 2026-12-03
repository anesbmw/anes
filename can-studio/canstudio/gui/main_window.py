from __future__ import annotations

import datetime as dt
import sys
import time

from PySide6.QtCore import QProcess, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDockWidget, QFormLayout, QGridLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget, QApplication)

from .. import i18n
from ..bus_manager import BusManager
from ..i18n import QUICK_MARKERS, scenario_names, tr
from ..live_model import LiveModel
from ..drivers import BusConfig
from ..recorder import Recorder, Store, default_db_path
from .cars_dialog import CarsDialog
from .connect_dialog import ConnectDialog
from .live_view import LiveView
from .sessions_view import SessionsView, fmt_dur


class MainWindow(QMainWindow):
    def __init__(self, db_path: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle(tr("app_title"))
        self.resize(1400, 850)
        self.db_path = str(db_path or default_db_path())

        self.mgr = BusManager()
        self.live = LiveModel()
        self.live_sink = self.mgr.add_sink(maxlen=200_000)
        self.rec_sink = None
        self.recorder = Recorder(self.db_path)
        self.store = Store(self.db_path)
        self.car_id: int | None = None
        self._shown_errors: set = set()
        self._fps = 0.0
        self._last_total = 0
        self._last_fps_t = time.time()

        # ------------------------------------------------ TX-locked banner
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(4, 4, 4, 4)
        self.banner = QLabel(tr("tx_locked"))
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.setStyleSheet("background:#1b5e20;color:white;font-weight:bold;padding:4px;")
        cl.addWidget(self.banner)
        cl.addLayout(self._build_car_bar())

        self.tabs = QTabWidget()
        cl.addWidget(self.tabs, 1)
        self.live_view = LiveView(self.live)
        self.tabs.addTab(self.live_view, tr("live"))
        self.sessions_view = SessionsView(self.db_path)
        self.tabs.addTab(self.sessions_view, tr("sessions"))
        self.tabs.currentChanged.connect(
            lambda i: self.sessions_view.refresh() if self.tabs.widget(i) is self.sessions_view else None)
        self.setCentralWidget(central)

        self._build_devices_dock()
        self._build_record_dock()
        self._build_menu()
        self._load_cars(select=self._remembered_car())

        self.stat_lbl = QLabel()
        self.statusBar().addPermanentWidget(self.stat_lbl)

        sc = QShortcut(QKeySequence("F2"), self)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(lambda: self.add_marker(None))

        # timers
        self.t_drain = QTimer(self, interval=50, timeout=self._drain)
        self.t_view = QTimer(self, interval=200, timeout=self._refresh_view)
        self.t_slow = QTimer(self, interval=500, timeout=self._slow)
        for t in (self.t_drain, self.t_view, self.t_slow):
            t.start()

    # ================================================================ UI
    def _build_menu(self) -> None:
        m = self.menuBar().addMenu(tr("file_menu"))
        a = QAction(tr("quit"), self)
        a.triggered.connect(self.close)
        m.addAction(a)
        lm = self.menuBar().addMenu(tr("lang_menu"))
        for code, label in (("ar", "العربية"), ("en", "English")):
            act = QAction(label, self, checkable=True, checked=(i18n.LANG == code))
            act.triggered.connect(lambda _=False, c=code: self._set_lang(c))
            lm.addAction(act)
        hm = self.menuBar().addMenu(tr("help_menu"))
        ab = QAction(tr("about"), self)
        ab.triggered.connect(lambda: QMessageBox.information(self, tr("about"), tr("about_text")))
        hm.addAction(ab)

    # ============================================================== cars
    def _build_car_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        lbl = QLabel(tr("car"))
        lbl.setStyleSheet("font-weight:bold;")
        row.addWidget(lbl)
        self.car_combo = QComboBox()
        self.car_combo.setMinimumWidth(260)
        self.car_combo.activated.connect(self._car_chosen)
        row.addWidget(self.car_combo)
        for key, fn in (("cars_manage", self.manage_cars), ("save_devices", self.save_devices),
                        ("connect_saved", self.connect_saved)):
            b = QPushButton(tr(key))
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        return row

    def _remembered_car(self) -> int | None:
        v = QSettings("KarmaCAN", "CANStudio").value("car_id")
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    def _load_cars(self, select: int | None = None) -> None:
        cars = self.store.cars()
        ids = [c["id"] for c in cars]
        if select not in ids:
            select = self.car_id if self.car_id in ids else ids[0]
        self.car_combo.blockSignals(True)
        self.car_combo.clear()
        for c in cars:
            self.car_combo.addItem(c["name"] + (f"  ({c['model']})" if c["model"] else ""), c["id"])
        self.car_combo.setCurrentIndex(ids.index(select))
        self.car_combo.blockSignals(False)
        self._apply_car(select)

    def _apply_car(self, car_id: int) -> None:
        self.car_id = car_id
        QSettings("KarmaCAN", "CANStudio").setValue("car_id", car_id)
        car = self.store.car(car_id)
        self.setWindowTitle(f"{tr('app_title')} — {car['name'] if car else ''}")
        self.sessions_view.set_car(car_id)

    def _car_chosen(self, index: int) -> None:
        new_id = self.car_combo.itemData(index)
        if new_id == self.car_id:
            return
        back = self.car_combo.findData(self.car_id)
        if self.recorder.active:
            QMessageBox.warning(self, tr("record"), tr("switch_while_rec"))
            self.car_combo.setCurrentIndex(back)
            return
        if self.mgr.buses:
            if QMessageBox.question(self, tr("car"), tr("switch_disconnect")) != QMessageBox.Yes:
                self.car_combo.setCurrentIndex(back)
                return
            self.mgr.disconnect_all()
        self.live_sink.clear()           # drop frames from the previous car
        self.live_view.reset_all()
        self._last_total = 0
        self._apply_car(new_id)
        saved = self.store.car_buses(new_id)
        car = self.store.car(new_id)
        if saved and QMessageBox.question(
                self, tr("car"), tr("switch_connect_saved", name=car["name"], n=len(saved))) \
                == QMessageBox.Yes:
            self.connect_saved()
        self._refresh_devices()

    def manage_cars(self) -> None:
        CarsDialog(self.store, self).exec()
        self._load_cars(select=self.car_id)

    def save_devices(self) -> None:
        buses = [st.cfg.to_dict() for st in self.mgr.buses.values()]
        self.store.save_car_buses(self.car_id, buses)
        car = self.store.car(self.car_id)
        QMessageBox.information(self, tr("car"),
                                tr("saved_devices_n", n=len(buses), name=car["name"]))

    def connect_saved(self) -> None:
        saved = self.store.car_buses(self.car_id)
        if not saved:
            QMessageBox.information(self, tr("car"), tr("no_saved_devices"))
            return
        for b in saved:
            if b["name"] in self.mgr.buses:
                continue
            self.mgr.connect(BusConfig(b["name"], b["kind"], b["channel"] or "",
                                       int(b["bitrate"] or 0), listen_only=True))
        self._refresh_devices()

    def _build_devices_dock(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        b_add = QPushButton(tr("add_device"))
        b_add.clicked.connect(self.add_device)
        b_dis = QPushButton(tr("disconnect"))
        b_dis.clicked.connect(self.disconnect_selected)
        b_all = QPushButton(tr("disconnect_all"))
        b_all.clicked.connect(self.disconnect_all)
        for b in (b_add, b_dis, b_all):
            row.addWidget(b)
        lay.addLayout(row)
        self.dev_table = QTableWidget(0, 6)
        self.dev_table.setHorizontalHeaderLabels(
            [tr("col_name"), tr("col_type"), tr("col_channel"), tr("col_bitrate"),
             tr("col_status"), tr("col_frames")])
        self.dev_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.dev_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.dev_table.verticalHeader().setVisible(False)
        self.dev_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        lay.addWidget(self.dev_table)
        dock = QDockWidget(tr("devices"), self)
        dock.setObjectName("devices")
        dock.setWidget(w)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

    def _build_record_dock(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        form = QFormLayout()
        lay.addLayout(form)
        self.scenario = QComboBox()
        self.scenario.setEditable(True)
        self.scenario.addItems(scenario_names())
        form.addRow(tr("scenario"), self.scenario)
        self.sess_name = QLineEdit()
        self.sess_name.setPlaceholderText(tr("session_name"))
        form.addRow(tr("session_name"), self.sess_name)
        self.notes = QLineEdit()
        form.addRow(tr("notes"), self.notes)

        self.btn_rec = QPushButton(tr("rec_start"))
        self.btn_rec.setMinimumHeight(36)
        self.btn_rec.clicked.connect(self.toggle_record)
        lay.addWidget(self.btn_rec)
        self.rec_lbl = QLabel(tr("rec_idle"))
        lay.addWidget(self.rec_lbl)

        mrow = QHBoxLayout()
        self.marker_text = QLineEdit()
        self.marker_text.setPlaceholderText(tr("marker_label"))
        self.marker_text.returnPressed.connect(lambda: self.add_marker(None))
        mrow.addWidget(self.marker_text, 1)
        b_mark = QPushButton(tr("marker"))
        b_mark.clicked.connect(lambda: self.add_marker(None))
        mrow.addWidget(b_mark)
        lay.addLayout(mrow)
        lay.addWidget(QLabel(tr("quick_markers")))
        grid = QGridLayout()
        for i, label in enumerate(QUICK_MARKERS):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, lb=label: self.add_marker(lb))
            grid.addWidget(b, i // 5, i % 5)
        lay.addLayout(grid)
        lay.addStretch(1)
        dock = QDockWidget(tr("record"), self)
        dock.setObjectName("record")
        dock.setWidget(w)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)

    # ============================================================ devices
    def add_device(self) -> None:
        used = list(self.mgr.buses.keys())
        n = len(used) + 1
        dlg = ConnectDialog(self, default_name=f"CAN{n}", used_names=used)
        if dlg.exec():
            cfg = dlg.config()
            try:
                self.mgr.connect(cfg)
            except ValueError as exc:
                QMessageBox.warning(self, tr("connect_failed"), str(exc))
            self._refresh_devices()

    def _selected_bus(self) -> str | None:
        rows = self.dev_table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.dev_table.item(rows[0].row(), 0).text()

    def disconnect_selected(self) -> None:
        name = self._selected_bus()
        if name:
            self.mgr.disconnect(name)
            self._refresh_devices()

    def disconnect_all(self) -> None:
        self.mgr.disconnect_all()
        self._refresh_devices()

    def _refresh_devices(self) -> None:
        states = list(self.mgr.buses.values())
        self.dev_table.setRowCount(len(states))
        for r, st in enumerate(states):
            c = st.cfg
            br = tr("auto") if c.bitrate == 0 else f"{c.bitrate // 1000}k"
            status = tr(f"st_{st.status}")
            vals = [c.name, tr(f"kind_{c.kind}"), c.channel, br, status, str(st.frames)]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if col == 4:
                    it.setToolTip(st.error or st.info)
                    if st.status == "error":
                        it.setForeground(Qt.red)
                    elif st.status == "connected":
                        it.setForeground(Qt.darkGreen)
                self.dev_table.setItem(r, col, it)
            if st.status == "error" and id(st) not in self._shown_errors:
                self._shown_errors.add(id(st))
                QMessageBox.warning(self, tr("connect_failed"), f"{c.name}: {st.error}")
        self.live_view.set_bus_names([s.cfg.name for s in states if s.status == "connected"])

    # ========================================================== recording
    def toggle_record(self) -> None:
        if self.recorder.active:
            sid = self.recorder.stop()
            self.mgr.remove_sink(self.rec_sink)
            self.rec_sink = None
            self.btn_rec.setText(tr("rec_start"))
            self.btn_rec.setStyleSheet("")
            self.rec_lbl.setText(tr("saved_session", sid=sid))
            self.sessions_view.refresh()
            return
        connected = [s for s in self.mgr.buses.values() if s.status == "connected"]
        if not connected:
            QMessageBox.information(self, tr("record"), tr("need_bus"))
            return
        scen = self.scenario.currentText().strip()
        name = self.sess_name.text().strip() or \
            f"{scen} {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        self.rec_sink = self.mgr.add_sink(maxlen=2_000_000)
        self.recorder.start(self.rec_sink, name, scen, self.notes.text().strip(),
                            [s.cfg.to_dict() for s in connected], car_id=self.car_id)
        self.btn_rec.setText(tr("rec_stop"))
        self.btn_rec.setStyleSheet("background:#c62828;color:white;font-weight:bold;")
        self.sess_name.clear()

    def add_marker(self, label: str | None) -> None:
        if label is None:
            label = self.marker_text.text().strip() or "F2"
            self.marker_text.clear()
        if not self.recorder.active:
            self.statusBar().showMessage(tr("rec_idle"), 3000)
            return
        t = time.time()
        self.recorder.marker(label, t)
        self.statusBar().showMessage(f"🚩 {fmt_dur(t - self.recorder.started)}  {label}", 4000)

    # ============================================================= timers
    def _drain(self) -> None:
        q = self.live_sink
        if not q:
            return
        n = len(q)
        batch = [q.popleft() for _ in range(n)]
        self.live.update(batch)

    def _refresh_view(self) -> None:
        if self.tabs.currentWidget() is self.live_view:
            self.live_view.refresh()

    def _slow(self) -> None:
        now = time.time()
        self.live.tick(now)
        dtt = now - self._last_fps_t
        if dtt > 0:
            self._fps = (self.live.total - self._last_total) / dtt
        self._last_total, self._last_fps_t = self.live.total, now
        self.stat_lbl.setText(tr("ids_count", n=len(self.live.stats), fps=self._fps))
        self._refresh_devices()
        if self.recorder.active:
            self.rec_lbl.setText(tr("rec_status", t=fmt_dur(now - self.recorder.started),
                                    n=self.recorder.count))

    # ============================================================== misc
    def _set_lang(self, code: str) -> None:
        if code == i18n.LANG:
            return
        QSettings("KarmaCAN", "CANStudio").setValue("lang", code)
        QMessageBox.information(self, "Language / اللغة", tr("restart_lang"))
        if self.close():
            QProcess.startDetached(sys.executable, sys.argv)

    def closeEvent(self, ev) -> None:
        if self.recorder.active:
            self.toggle_record()
        self.mgr.disconnect_all()
        super().closeEvent(ev)


def main(argv=None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Karma CAN Studio")
    lang = QSettings("KarmaCAN", "CANStudio").value("lang", "ar")
    i18n.LANG = lang if lang in ("ar", "en") else "ar"
    if i18n.LANG == "ar":
        app.setLayoutDirection(Qt.RightToLeft)
    w = MainWindow()
    w.show()
    return app.exec()
