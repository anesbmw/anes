"""Recording sessions to SQLite + export to CSV / SavvyCAN / candump.

One database file holds every session:
  sessions(id, name, scenario, notes, started, ended, frame_count)
  markers(id, session_id, t, label)
  frames(session_id, t, bus, can_id, ext, dlc, data, rx)
  session_buses(session_id, bus, kind, channel, bitrate)
"""
from __future__ import annotations

import csv
import logging
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

from .frames import Frame

log = logging.getLogger(__name__)

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, scenario TEXT, notes TEXT,
  started REAL NOT NULL, ended REAL, frame_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS markers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL, t REAL NOT NULL, label TEXT);
CREATE TABLE IF NOT EXISTS frames(
  session_id INTEGER NOT NULL, t REAL NOT NULL, bus TEXT NOT NULL,
  can_id INTEGER NOT NULL, ext INTEGER NOT NULL, dlc INTEGER NOT NULL,
  data BLOB NOT NULL, rx INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS frames_session_t ON frames(session_id, t);
CREATE TABLE IF NOT EXISTS session_buses(
  session_id INTEGER NOT NULL, bus TEXT, kind TEXT, channel TEXT, bitrate INTEGER);
"""


def default_db_path() -> Path:
    p = Path.home() / "CANStudio"
    p.mkdir(parents=True, exist_ok=True)
    return p / "canstudio.db"


class Store:
    """Thin wrapper for reading / managing sessions (GUI thread)."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def sessions(self) -> list[dict]:
        cur = self.db.execute(
            "SELECT s.id, s.name, s.scenario, s.notes, s.started, s.ended, s.frame_count,"
            " (SELECT COUNT(*) FROM markers m WHERE m.session_id = s.id)"
            " FROM sessions s ORDER BY s.id DESC")
        keys = ("id", "name", "scenario", "notes", "started", "ended", "frames", "markers")
        return [dict(zip(keys, r)) for r in cur.fetchall()]

    def markers(self, session_id: int) -> list[tuple[float, str]]:
        return self.db.execute("SELECT t, label FROM markers WHERE session_id=? ORDER BY t",
                               (session_id,)).fetchall()

    def buses(self, session_id: int) -> list[str]:
        rows = self.db.execute("SELECT DISTINCT bus FROM frames WHERE session_id=? ORDER BY bus",
                               (session_id,)).fetchall()
        return [r[0] for r in rows]

    def frames(self, session_id: int, t0: float | None = None, t1: float | None = None):
        q = "SELECT t, bus, can_id, ext, dlc, data, rx FROM frames WHERE session_id=?"
        args: list = [session_id]
        if t0 is not None:
            q += " AND t >= ?"
            args.append(t0)
        if t1 is not None:
            q += " AND t <= ?"
            args.append(t1)
        q += " ORDER BY t"
        for t, bus, cid, ext, dlc, data, rx in self.db.execute(q, args):
            yield Frame(t, bus, cid, bool(ext), dlc, bytes(data), bool(rx))

    def delete_session(self, session_id: int) -> None:
        with self.db:
            for tbl in ("frames", "markers", "session_buses"):
                self.db.execute(f"DELETE FROM {tbl} WHERE session_id=?", (session_id,))
            self.db.execute("DELETE FROM sessions WHERE id=?", (session_id,))

    def update_session(self, session_id: int, name: str, scenario: str, notes: str) -> None:
        with self.db:
            self.db.execute("UPDATE sessions SET name=?, scenario=?, notes=? WHERE id=?",
                            (name, scenario, notes, session_id))

    # ----------------------------------------------------------- exports
    def export_csv(self, session_id: int, out: Path | str) -> int:
        """Plain CSV for Excel. Markers go to <name>_markers.csv next to it."""
        sess = self._session(session_id)
        t0 = sess["started"]
        n = 0
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["time_s", "abs_time", "bus", "id_hex", "extended", "dlc", "data_hex",
                        "dir"] + [f"b{i}" for i in range(8)])
            for f in self.frames(session_id):
                w.writerow([f"{f.t - t0:.6f}", f"{f.t:.6f}", f.bus, f.id_text(), int(f.ext),
                            f.dlc, f.data.hex(" ").upper(), "Rx" if f.rx else "Tx"]
                           + [f"{b:02X}" for b in f.data])
                n += 1
        mk = Path(out).with_name(Path(out).stem + "_markers.csv")
        with open(mk, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["time_s", "abs_time", "label"])
            for t, label in self.markers(session_id):
                w.writerow([f"{t - t0:.6f}", f"{t:.6f}", label])
        return n

    def export_savvycan(self, session_id: int, out: Path | str) -> int:
        """SavvyCAN native 'GVRET' CSV (File > Load Log File > GVRET)."""
        sess = self._session(session_id)
        t0 = sess["started"]
        bus_no = {b: i for i, b in enumerate(self.buses(session_id))}
        n = 0
        with open(out, "w", newline="", encoding="utf-8") as fh:
            fh.write("Time Stamp,ID,Extended,Dir,Bus,LEN,D1,D2,D3,D4,D5,D6,D7,D8\n")
            for f in self.frames(session_id):
                us = int(round((f.t - t0) * 1_000_000))
                cols = [str(us), f"{f.can_id:08X}", "true" if f.ext else "false",
                        "Rx" if f.rx else "Tx", str(bus_no.get(f.bus, 0)), str(f.dlc)]
                cols += [f"{b:02X}" for b in f.data] + [""] * (8 - len(f.data))
                fh.write(",".join(cols) + "\n")
                n += 1
        return n

    def export_candump(self, session_id: int, out: Path | str) -> int:
        """Linux candump -L format, read by SavvyCAN, python-can, cantools."""
        bus_no = {b: i for i, b in enumerate(self.buses(session_id))}
        n = 0
        with open(out, "w", encoding="utf-8") as fh:
            for f in self.frames(session_id):
                cid = f"{f.can_id:08X}" if f.ext else f"{f.can_id:03X}"
                fh.write(f"({f.t:.6f}) can{bus_no.get(f.bus, 0)} {cid}#{f.data.hex().upper()}\n")
                n += 1
        return n

    def _session(self, session_id: int) -> dict:
        for s in self.sessions():
            if s["id"] == session_id:
                return s
        raise KeyError(session_id)


class Recorder:
    """Writes frames in a background thread. Use start() / marker() / stop()."""

    FLUSH_EVERY = 0.25

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        Store(self.path).close()            # make sure the schema exists
        self._q: Optional[deque] = None
        self.session_id: Optional[int] = None
        self.started: float = 0.0
        self.count = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._markers: deque = deque()

    @property
    def active(self) -> bool:
        return self.session_id is not None

    def start(self, sink: deque, name: str, scenario: str, notes: str,
              buses: list[dict]) -> int:
        if self.active:
            raise RuntimeError("already recording")
        db = sqlite3.connect(self.path)
        self.started = time.time()
        with db:
            cur = db.execute("INSERT INTO sessions(name, scenario, notes, started) VALUES(?,?,?,?)",
                             (name, scenario, notes, self.started))
            sid = cur.lastrowid
            for b in buses:
                db.execute("INSERT INTO session_buses VALUES(?,?,?,?,?)",
                           (sid, b["name"], b["kind"], b["channel"], b["bitrate"]))
        db.close()
        sink.clear()          # only frames from now on
        self._q = sink
        self.session_id = sid
        self.count = 0
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="recorder")
        self._thread.start()
        return sid

    def marker(self, label: str, t: Optional[float] = None) -> None:
        if self.active:
            self._markers.append((t or time.time(), label))

    def stop(self) -> Optional[int]:
        if not self.active:
            return None
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
        sid = self.session_id
        self.session_id = None
        self._q = None
        return sid

    def _run(self) -> None:
        db = sqlite3.connect(self.path)
        sid = self.session_id
        q = self._q
        try:
            while True:
                stopping = self._stop.wait(self.FLUSH_EVERY)
                rows = []
                while q:
                    f = q.popleft()
                    rows.append((sid, f.t, f.bus, f.can_id, int(f.ext), f.dlc, f.data, int(f.rx)))
                marks = []
                while self._markers:
                    t, label = self._markers.popleft()
                    marks.append((sid, t, label))
                if rows or marks:
                    with db:
                        db.executemany("INSERT INTO frames VALUES(?,?,?,?,?,?,?,?)", rows)
                        db.executemany("INSERT INTO markers(session_id, t, label) VALUES(?,?,?)",
                                       marks)
                    self.count += len(rows)
                if stopping:
                    break
            with db:
                db.execute("UPDATE sessions SET ended=?, frame_count=? WHERE id=?",
                           (time.time(), self.count, sid))
        except Exception:  # noqa: BLE001
            log.exception("recorder failed")
        finally:
            db.close()
