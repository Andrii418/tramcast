import sqlite3
from collections.abc import Iterable
from dataclasses import astuple, dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS passages (
    service_date TEXT NOT NULL,
    trip_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    line TEXT NOT NULL,
    vehicle_id TEXT NOT NULL,
    stop_id TEXT NOT NULL,
    scheduled INTEGER NOT NULL,
    delay INTEGER NOT NULL,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    operator_forecast TEXT NOT NULL,
    PRIMARY KEY (service_date, trip_id, sequence)
) WITHOUT ROWID;
"""

UPSERT = """
INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (service_date, trip_id, sequence) DO UPDATE SET
    vehicle_id = excluded.vehicle_id, delay = excluded.delay,
    last_seen = excluded.last_seen, operator_forecast = excluded.operator_forecast
"""


@dataclass(frozen=True, slots=True)
class Passage:
    service_date: str
    trip_id: str
    sequence: int
    line: str
    vehicle_id: str
    stop_id: str
    scheduled: int
    delay: int
    seen: int
    operator_forecast: str

    @property
    def key(self) -> tuple[str, str, int]:
        return self.service_date, self.trip_id, self.sequence


class History:
    def __init__(self, path: Path | str):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._last: dict[str, tuple[tuple[str, str, int], int]] = {}
        self.rows, self.since = self._db.execute(
            "SELECT COUNT(*), MIN(first_seen) FROM passages"
        ).fetchone()

    def record(self, passages: Iterable[Passage]) -> int:
        changed = [p for p in passages if self._last.get(p.vehicle_id) != (p.key, p.delay)]
        if not changed:
            return 0
        with self._db:
            self._db.executemany(
                UPSERT, ((*astuple(p)[:9], p.seen, p.operator_forecast) for p in changed)
            )
        self._last.update((p.vehicle_id, (p.key, p.delay)) for p in changed)
        self.rows, self.since = self._db.execute(
            "SELECT COUNT(*), MIN(first_seen) FROM passages"
        ).fetchone()
        return len(changed)

    def close(self) -> None:
        self._db.close()
