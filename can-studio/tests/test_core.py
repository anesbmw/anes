import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from canstudio.drivers import BusConfig  # noqa: E402
from canstudio.drivers.gvret import GvretParser  # noqa: E402
from canstudio.bus_manager import BusManager  # noqa: E402
from canstudio.frames import Frame  # noqa: E402
from canstudio.live_model import LiveModel  # noqa: E402
from canstudio.recorder import Recorder, Store  # noqa: E402


def gv_frame(can_id, data, ext=False, ts=1234):
    raw = can_id | (0x80000000 if ext else 0)
    return (b"\xF1\x00" + ts.to_bytes(4, "little") + raw.to_bytes(4, "little")
            + bytes([len(data)]) + bytes(data) + b"\x00")


def test_gvret_parser_frames_split_and_garbage():
    p = GvretParser()
    stream = (b"=== boot text ===\r\n" + gv_frame(0x123, [1, 2, 3])
              + b"\xF1\x09\xDE\xAD" + gv_frame(0x18FEF100, [9] * 8, ext=True)
              + b"\xF1\x06\x11\x20\xA1\x07\x00\x00\x00\x00\x00\x00")
    events = []
    for i in range(0, len(stream), 5):          # arrive in small pieces
        events += p.feed(stream[i:i + 5])
    frames = [e for e in events if e[0] == "frame"]
    replies = [e for e in events if e[0] == "reply"]
    assert frames[0][2] == 0x123 and frames[0][3] is False and frames[0][5] == b"\x01\x02\x03"
    assert frames[1][2] == 0x18FEF100 and frames[1][3] is True and len(frames[1][5]) == 8
    assert [r[1] for r in replies] == [0x09, 0x06]
    assert int.from_bytes(replies[1][2][1:5], "little") == 500_000


def test_live_model_changes_noise_baseline():
    m = LiveModel()
    t = 100.0
    m.update([Frame(t, "A", 0x100, False, 8, bytes(8))])
    # byte 7 is a counter -> learn it as noise
    m.start_noise_learning()
    for i in range(1, 5):
        m.update([Frame(t + i, "A", 0x100, False, 8, bytes(7) + bytes([i]))])
    m.stop_noise_learning()
    st = m.stats[("A", 0x100, False)]
    assert st.noise_byte_mask(7) == 0x07 and st.noise_byte_mask(0) == 0
    m.set_baseline()
    m.update([Frame(t + 6, "A", 0x100, False, 8, bytes(7) + bytes([2]))])
    assert not m.changed_since_baseline(st)       # only noise changed
    m.update([Frame(t + 7, "A", 0x100, False, 8, bytes([0x01]) + bytes(6) + bytes([2]))])
    assert m.changed_since_baseline(st)
    assert st.byte_change_t[0] == t + 7
    assert st.bit_toggles[st.bitpos(0, 0)] == 1
    m.update([Frame(t + 8, "B", 0x200, False, 2, b"\x00\x00")])
    assert m.changed_since_baseline(m.stats[("B", 0x200, False)])


def test_recorder_and_exports(tmp_path):
    db = tmp_path / "t.db"
    mgr = BusManager()
    rec = Recorder(db)
    sink = mgr.add_sink()
    mgr.connect(BusConfig("PT", "demo", "1", 500_000))
    mgr.connect(BusConfig("BODY", "demo", "2", 500_000))
    time.sleep(0.3)
    rec.start(sink, "test", "READY", "", [c.cfg.to_dict() for c in mgr.buses.values()])
    time.sleep(0.6)
    rec.marker("D")
    time.sleep(0.4)
    sid = rec.stop()
    mgr.disconnect_all()
    st = Store(db)
    s = st.sessions()[0]
    assert s["id"] == sid and s["frames"] > 100 and s["markers"] == 1
    assert set(st.buses(sid)) == {"PT", "BODY"}
    n1 = st.export_csv(sid, tmp_path / "a.csv")
    n2 = st.export_savvycan(sid, tmp_path / "b.csv")
    n3 = st.export_candump(sid, tmp_path / "c.log")
    assert n1 == n2 == n3 == s["frames"]
    lines = (tmp_path / "b.csv").read_text().splitlines()
    assert lines[0].startswith("Time Stamp,ID,Extended,Dir,Bus,LEN")
    assert len(lines[1].split(",")) == 14
    import can
    msgs = list(can.LogReader(str(tmp_path / "c.log")))
    assert len(msgs) == n3
    assert (tmp_path / "a_markers.csv").read_text().count("\n") == 2


def test_cars_and_migration(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    # a phase-1 database: sessions without car_id
    old = sqlite3.connect(db)
    old.executescript("""CREATE TABLE sessions(id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, scenario TEXT, notes TEXT, started REAL NOT NULL, ended REAL,
        frame_count INTEGER DEFAULT 0);
        INSERT INTO sessions(name, started) VALUES('old one', 1.0);""")
    old.commit()
    old.close()
    st = Store(db)
    cars = st.cars()
    assert len(cars) == 1 and cars[0]["name"].startswith("Karma") and cars[0]["sessions"] == 1
    karma = cars[0]["id"]
    other = st.add_car("Tahoe", "L99 test", "", "")
    st.save_car_buses(other, [{"name": "HS", "kind": "demo", "channel": "1", "bitrate": 500000}])
    assert st.car_buses(other)[0]["name"] == "HS" and st.car_buses(karma) == []
    st.db.execute("INSERT INTO sessions(name, started, car_id) VALUES('t', 2.0, ?)", (other,))
    st.db.commit()
    assert [s["name"] for s in st.sessions(other)] == ["t"]
    assert [s["name"] for s in st.sessions(karma)] == ["old one"]
    assert len(st.sessions()) == 2
    st.delete_car(other)
    assert len(st.sessions()) == 1 and len(st.cars()) == 1
