"""Live table: one row per (bus, ID), coloured bytes, plus a bit grid."""
from __future__ import annotations

import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QPushButton, QSplitter, QTableView,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from ..live_model import IdStat, LiveModel

FADE_S = 3.0           # how long a change stays coloured
COL_BUS, COL_ID, COL_DLC = 0, 1, 2
COL_B0 = 3
COL_COUNT, COL_HZ, COL_PERIOD, COL_CHG = 11, 12, 13, 14
NCOLS = 15


def mono_font() -> QFont:
    f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    f.setPointSize(max(f.pointSize(), 10))
    return f


def fade(color: QColor, age: float) -> QColor:
    a = min(1.0, max(0.0, 1.0 - age / FADE_S))
    c = QColor(color)
    c.setAlphaF(0.15 + 0.85 * a)
    return c


YELLOW = QColor(255, 200, 0)
GREY = QColor(170, 170, 170)
RED = QColor(200, 0, 0)


def parse_filter(text: str):
    """'1F5' -> exact, '100-1FF' -> range, '' -> all. Returns predicate."""
    text = text.strip().upper().replace("0X", "")
    if not text:
        return None
    try:
        if "-" in text:
            a, b = text.split("-", 1)
            lo, hi = int(a, 16), int(b, 16)
            return lambda i: lo <= i <= hi
        parts = [int(p, 16) for p in text.replace(",", " ").split()]
        s = set(parts)
        return lambda i: i in s
    except ValueError:
        return lambda i: text in f"{i:X}"


class LiveTableModel(QAbstractTableModel):
    def __init__(self, live: LiveModel) -> None:
        super().__init__()
        self.live = live
        self.rows: list = []
        self.font = mono_font()
        self.bold = QFont(self.font)
        self.bold.setBold(True)
        self.now = time.time()
        self.headers = [tr("col_bus"), tr("col_id"), tr("col_dlc")] + \
            [f"B{i}" for i in range(8)] + \
            [tr("col_count"), tr("col_hz"), tr("col_period"), tr("col_changes")]

    # -------------------------------------------------- Qt model plumbing
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return NCOLS

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.headers[section]
        return None

    def stat(self, row: int) -> IdStat | None:
        if 0 <= row < len(self.rows):
            return self.live.stats.get(self.rows[row])
        return None

    def data(self, index, role=Qt.DisplayRole):
        st = self.stat(index.row())
        if st is None:
            return None
        c = index.column()
        if role == Qt.DisplayRole:
            if c == COL_BUS:
                return st.bus
            if c == COL_ID:
                return st.id_text()
            if c == COL_DLC:
                return str(st.dlc) + ("*" if st.dlc_changed else "")
            if COL_B0 <= c < COL_B0 + 8:
                i = c - COL_B0
                return f"{st.data[i]:02X}" if i < len(st.data) else ""
            if c == COL_COUNT:
                return str(st.count)
            if c == COL_HZ:
                return f"{st.hz:.1f}"
            if c == COL_PERIOD:
                return f"{st.period_ms:.1f}" if st.period_ms else ""
            if c == COL_CHG:
                if st.baseline is None and not st.new_after_baseline:
                    return ""
                return "NEW" if st.new_after_baseline else str(bin(st.diff_from_baseline()).count("1"))
        elif role == Qt.FontRole:
            if COL_B0 <= c < COL_B0 + 8 and self._byte_diff_baseline(st, c - COL_B0):
                return self.bold
            return self.font
        elif role == Qt.TextAlignmentRole:
            return Qt.AlignCenter
        elif role == Qt.BackgroundRole and COL_B0 <= c < COL_B0 + 8:
            return self._byte_brush(st, c - COL_B0)
        elif role == Qt.ForegroundRole and COL_B0 <= c < COL_B0 + 8:
            if self._byte_diff_baseline(st, c - COL_B0):
                return QBrush(RED)
        elif role == Qt.ToolTipRole and COL_B0 <= c < COL_B0 + 8:
            i = c - COL_B0
            if i < len(st.data):
                return f"B{i} = 0x{st.data[i]:02X} = {st.data[i]} = {st.data[i]:08b}"
        return None

    def _byte_diff_baseline(self, st: IdStat, i: int) -> bool:
        if st.baseline is None or i >= len(st.data):
            return False
        return bool((st.diff_from_baseline() >> ((7 - i) * 8)) & 0xFF)

    def _byte_brush(self, st: IdStat, i: int):
        if i >= len(st.data):
            return None
        best_real = 0.0
        best_noise = 0.0
        base = (7 - i) * 8
        for b in range(8):
            p = base + b
            t = st.bit_change_t[p]
            if not t:
                continue
            if (st.noise >> p) & 1:
                best_noise = max(best_noise, t)
            else:
                best_real = max(best_real, t)
        if best_real and self.now - best_real < FADE_S:
            return QBrush(fade(YELLOW, self.now - best_real))
        if best_noise and self.now - best_noise < FADE_S:
            return QBrush(fade(GREY, FADE_S))      # noise: always dim
        return None

    # ---------------------------------------------------------- refresh
    def refresh(self, keys: list) -> bool:
        """Show 'keys'. Returns True if the row list changed."""
        self.now = time.time()
        if keys != self.rows:
            self.beginResetModel()
            self.rows = keys
            self.endResetModel()
            return True
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, NCOLS - 1))
        return False


class BitGrid(QWidget):
    """8 x 8 bits of the selected message."""

    def __init__(self) -> None:
        super().__init__()
        self.st: IdStat | None = None
        self.setMinimumSize(300, 260)
        self.setMouseTracking(True)
        self.setLayoutDirection(Qt.LeftToRight)
        self._cells: list = []

    def set_stat(self, st: IdStat | None) -> None:
        self.st = st
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setFont(mono_font())
        w, h = self.width(), self.height()
        left, top = 36, 22
        cw = (w - left - 4) / 8
        ch = (h - top - 4) / 8
        pal = self.palette()
        p.setPen(pal.text().color())
        for b in range(8):                         # column header: bit 7..0
            p.drawText(QRect(int(left + b * cw), 0, int(cw), top), Qt.AlignCenter, str(7 - b))
        st = self.st
        now = time.time()
        self._cells = []
        for row in range(8):
            p.setPen(pal.text().color())
            p.drawText(QRect(0, int(top + row * ch), left, int(ch)), Qt.AlignCenter, f"B{row}")
            for col in range(8):
                bit = 7 - col
                rect = QRect(int(left + col * cw) + 1, int(top + row * ch) + 1,
                             int(cw) - 2, int(ch) - 2)
                if st is None or row >= len(st.data):
                    p.fillRect(rect, pal.window().color().darker(110))
                    continue
                pos = IdStat.bitpos(row, bit)
                val = (st.data[row] >> bit) & 1
                noisy = (st.noise >> pos) & 1
                t = st.bit_change_t[pos]
                if noisy:
                    p.fillRect(rect, QBrush(GREY, Qt.BDiagPattern))
                elif t and now - t < FADE_S:
                    p.fillRect(rect, fade(YELLOW, now - t))
                else:
                    p.fillRect(rect, pal.base().color())
                if st.baseline is not None and row < len(st.baseline) and not noisy and \
                        ((st.baseline[row] >> bit) & 1) != val:
                    p.setPen(QPen(RED, 2))
                    p.drawRect(rect)
                p.setPen(pal.text().color())
                p.drawText(rect, Qt.AlignCenter, str(val))
                self._cells.append((rect, row, bit, st.bit_toggles[pos]))
        p.end()

    def mouseMoveEvent(self, ev) -> None:
        for rect, row, bit, n in self._cells:
            if rect.contains(ev.position().toPoint()):
                self.setToolTip(f"B{row} bit{bit}  (bit #{row * 8 + bit})  toggles: {n}")
                return
        self.setToolTip("")


class LiveView(QWidget):
    status = Signal(str)

    def __init__(self, live: LiveModel) -> None:
        super().__init__()
        self.live = live
        self.paused = False
        lay = QVBoxLayout(self)

        bar = QHBoxLayout()
        lay.addLayout(bar)
        self.bus_combo = QComboBox()
        self.bus_combo.addItem(tr("bus_all"), None)
        bar.addWidget(self.bus_combo)
        bar.addWidget(QLabel(tr("filter")))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("filter_hint"))
        self.filter.setMaximumWidth(160)
        bar.addWidget(self.filter)
        self.only_changed = QCheckBox(tr("only_changed"))
        bar.addWidget(self.only_changed)
        bar.addStretch(1)

        bar2 = QHBoxLayout()
        lay.addLayout(bar2)
        self.btn_learn = QPushButton(tr("learn_noise"))
        self.btn_learn.setCheckable(True)
        self.btn_learn.setToolTip(tr("learn_noise_tip"))
        self.btn_learn.toggled.connect(self._learn)
        self.btn_clear_noise = QPushButton(tr("clear_noise"))
        self.btn_clear_noise.clicked.connect(self.live.clear_noise)
        self.btn_base = QPushButton(tr("set_baseline"))
        self.btn_base.setToolTip(tr("set_baseline_tip"))
        self.btn_base.clicked.connect(self._baseline)
        self.btn_clear_base = QPushButton(tr("clear_baseline"))
        self.btn_clear_base.clicked.connect(self._clear_baseline)
        self.btn_clear = QPushButton(tr("clear_table"))
        self.btn_clear.clicked.connect(self._clear)
        self.btn_pause = QPushButton(tr("pause"))
        self.btn_pause.setCheckable(True)
        self.btn_pause.toggled.connect(self._pause)
        for b in (self.btn_learn, self.btn_clear_noise, self.btn_base, self.btn_clear_base,
                  self.btn_clear, self.btn_pause):
            bar2.addWidget(b)
        bar2.addStretch(1)

        split = QSplitter(Qt.Horizontal)
        split.setLayoutDirection(Qt.LeftToRight)
        lay.addWidget(split, 1)
        self.model = LiveTableModel(live)
        self.table = QTableView()
        self.table.setLayoutDirection(Qt.LeftToRight)   # hex bytes always left->right
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        for c in range(COL_B0, COL_B0 + 8):
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
            self.table.setColumnWidth(c, 34)
        split.addWidget(self.table)

        right = QWidget()
        rl = QVBoxLayout(right)
        self.bit_title = QLabel(tr("bits_title"))
        rl.addWidget(self.bit_title)
        self.bits = BitGrid()
        rl.addWidget(self.bits, 1)
        help_lbl = QLabel(tr("bits_help"))
        help_lbl.setWordWrap(True)
        rl.addWidget(help_lbl)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)

        self.selected_key = None
        self.table.selectionModel().selectionChanged.connect(self._sel_changed)

    # ------------------------------------------------------------ actions
    def _learn(self, on: bool) -> None:
        if on:
            self.live.start_noise_learning()
            self.btn_learn.setText(tr("learning"))
        else:
            self.live.stop_noise_learning()
            self.btn_learn.setText(tr("learn_noise"))

    def _baseline(self) -> None:
        self.live.set_baseline()

    def _clear_baseline(self) -> None:
        self.live.clear_baseline()
        self.only_changed.setChecked(False)

    def reset_all(self) -> None:
        """New car: forget everything (rows, noise, baseline, bus list)."""
        self.btn_learn.setChecked(False)
        self.live.clear_baseline()
        self.only_changed.setChecked(False)
        while self.bus_combo.count() > 1:
            self.bus_combo.removeItem(1)
        self._clear()

    def _clear(self) -> None:
        self.live.clear()
        self.selected_key = None
        self.bits.set_stat(None)
        self.refresh()

    def _pause(self, on: bool) -> None:
        self.paused = on
        self.btn_pause.setText(tr("resume") if on else tr("pause"))

    def _sel_changed(self, *_):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            r = rows[0].row()
            if r < len(self.model.rows):
                self.selected_key = self.model.rows[r]
                st = self.live.stats.get(self.selected_key)
                self.bit_title.setText(f"{tr('bits_title')}: {st.bus} {st.id_text()}")
                self.bits.set_stat(st)

    def set_bus_names(self, names: list[str]) -> None:
        cur = self.bus_combo.currentData()
        have = [self.bus_combo.itemData(i) for i in range(1, self.bus_combo.count())]
        for n in names:
            if n not in have:
                self.bus_combo.addItem(n, n)
        if cur:
            i = self.bus_combo.findData(cur)
            if i >= 0:
                self.bus_combo.setCurrentIndex(i)

    # ------------------------------------------------------------ refresh
    def visible_keys(self) -> list:
        bus = self.bus_combo.currentData()
        pred = parse_filter(self.filter.text())
        only = self.only_changed.isChecked()
        out = []
        for k in self.live.order:
            if bus and k[0] != bus:
                continue
            if pred and not pred(k[1]):
                continue
            if only and not self.live.changed_since_baseline(self.live.stats[k]):
                continue
            out.append(k)
        return out

    def refresh(self) -> None:
        if self.paused:
            return
        if self.model.refresh(self.visible_keys()) and self.selected_key in self.model.rows:
            r = self.model.rows.index(self.selected_key)
            self.table.selectRow(r)
        self.bits.update()
