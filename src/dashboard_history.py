"""Store the dashboard's recent Chrony measurements and state transitions."""

from contextlib import closing
from pathlib import Path
import sqlite3

WINDOW = 24 * 60 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    minute INTEGER PRIMARY KEY,
    offset_ms REAL,
    uncertainty_ms REAL
);
CREATE TABLE IF NOT EXISTS states (kind TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    timestamp INTEGER NOT NULL,
    kind TEXT NOT NULL,
    previous TEXT NOT NULL,
    current TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_timestamp ON events(timestamp);
"""


class DashboardHistory:
    def __init__(self, path):
        self.path = path
        self.last_minute = None

    def record(self, timestamp, gps, ntp, link):
        minute = timestamp - timestamp % 60
        states = {}
        if gps is not None:
            states["gps"] = gps
        if ntp is not None:
            if not ntp.get("available"):
                states["source"] = "Chrony unavailable"
            elif not ntp["synchronized"]:
                states["source"] = "Unsynchronised"
            elif ntp["gps_active"]:
                states["source"] = "GPS"
            else:
                states["source"] = "NTP · " + (ntp["source"] or ntp["reference"])
        if link is not None:
            states["ethernet"] = "Link up" if link else "Link down"

        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            if self.last_minute is None:
                db.executescript(SCHEMA)
            previous = dict(db.execute("SELECT kind, value FROM states"))
            for kind, value in states.items():
                old = previous.get(kind)
                if old == value:
                    continue
                if old is not None:
                    db.execute("INSERT INTO events(timestamp, kind, previous, current) VALUES (?, ?, ?, ?)",
                               (timestamp, kind, old, value))
                db.execute("INSERT OR REPLACE INTO states VALUES (?, ?)", (kind, value))
            if minute != self.last_minute:
                tracking = (ntp or {}).get("tracking") or {}
                db.execute("INSERT OR REPLACE INTO samples VALUES (?, ?, ?)",
                           (minute, tracking.get("system_offset_ms"), tracking.get("root_distance_ms")))
                db.execute("DELETE FROM samples WHERE minute < ? OR minute > ?", (minute - WINDOW, minute))
                db.execute("DELETE FROM events WHERE timestamp < ? OR timestamp > ?",
                           (timestamp - WINDOW, timestamp))
        self.last_minute = minute

    def read(self, timestamp):
        if not Path(self.path).is_file():
            return {"end": timestamp, "samples": [], "events": []}
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            start = timestamp - WINDOW
            samples = [dict(row) for row in db.execute(
                "SELECT minute, offset_ms, uncertainty_ms FROM samples WHERE minute BETWEEN ? AND ? ORDER BY minute",
                (start, timestamp))]
            events = [dict(row) for row in db.execute(
                """SELECT timestamp, kind, previous, current FROM events
                   WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp DESC, id DESC LIMIT 100""",
                (start, timestamp))]
        return {"end": timestamp, "samples": samples, "events": events}
