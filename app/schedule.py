import csv
import gzip
import io
import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from operator import itemgetter
from pathlib import Path

import httpx

from .config import DATA_DIR, FEED_URL, FEEDS, TIMETABLE_URL, TIMEZONE, USER_AGENT
from .delays import ScheduledStop, parse_gtfs_time

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE stops (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL
) WITHOUT ROWID;
CREATE TABLE shapes (id TEXT PRIMARY KEY, points TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE trips (
    number INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
    line TEXT NOT NULL, headsign TEXT NOT NULL, shape_id TEXT
);
CREATE TABLE stop_times (
    trip INTEGER NOT NULL, sequence INTEGER NOT NULL,
    stop_id TEXT NOT NULL, departure INTEGER NOT NULL,
    PRIMARY KEY (trip, sequence)
) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@dataclass(frozen=True, slots=True)
class Trip:
    line: str
    headsign: str
    shape_id: str | None
    stops: tuple[ScheduledStop, ...]


def read_columns(archive: zipfile.ZipFile, name: str, *columns: str) -> Iterator[tuple[str, ...]]:
    if name not in archive.namelist():
        return
    with archive.open(name) as raw:
        rows = csv.reader(io.TextIOWrapper(raw, "utf-8-sig"))
        header = next(rows)
        yield from map(itemgetter(*(header.index(column) for column in columns)), rows)


def active_services(archive: zipfile.ZipFile, days: list[date]) -> set[str]:
    running: set[tuple[str, str]] = set()
    stamps = {day.strftime("%Y%m%d"): day for day in days}
    calendar = read_columns(
        archive, "calendar.txt", "service_id", "start_date", "end_date", *WEEKDAYS
    )
    for service, start, end, *weekdays in calendar:
        for stamp, day in stamps.items():
            if start <= stamp <= end and weekdays[day.weekday()] == "1":
                running.add((service, stamp))
    exceptions = read_columns(archive, "calendar_dates.txt", "service_id", "date", "exception_type")
    for service, stamp, kind in exceptions:
        if stamp in stamps:
            (running.add if kind == "1" else running.discard)((service, stamp))
    return {service for service, _ in running}


def import_feed(
    db: sqlite3.Connection, archive: zipfile.ZipFile, feed: str, days: list[date]
) -> int:
    services = active_services(archive, days)
    lines = dict(read_columns(archive, "routes.txt", "route_id", "route_short_name"))
    db.executemany(
        "INSERT INTO stops VALUES (?, ?, ?, ?)",
        (
            (f"{feed}:{stop}", name, float(lat), float(lon))
            for stop, name, lat, lon in read_columns(
                archive, "stops.txt", "stop_id", "stop_name", "stop_lat", "stop_lon"
            )
        ),
    )

    numbers: dict[str, int] = {}
    shapes: set[str] = set()
    next_number = db.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM trips").fetchone()[0]
    trips = read_columns(
        archive, "trips.txt", "trip_id", "route_id", "service_id", "trip_headsign", "shape_id"
    )
    for trip, route, service, headsign, shape in trips:
        if service not in services:
            continue
        number = next_number + len(numbers)
        numbers[trip] = number
        if shape:
            shapes.add(shape)
        db.execute(
            "INSERT INTO trips VALUES (?, ?, ?, ?, ?)",
            (
                number,
                f"{feed}:{trip}",
                lines.get(route, "?"),
                headsign,
                f"{feed}:{shape}" if shape else None,
            ),
        )

    seconds = lru_cache(maxsize=None)(parse_gtfs_time)
    db.executemany(
        "INSERT INTO stop_times VALUES (?, ?, ?, ?)",
        (
            (numbers[trip], int(sequence), f"{feed}:{stop}", seconds(departure or arrival))
            for trip, sequence, stop, arrival, departure in read_columns(
                archive,
                "stop_times.txt",
                "trip_id",
                "stop_sequence",
                "stop_id",
                "arrival_time",
                "departure_time",
            )
            if trip in numbers and (departure or arrival)
        ),
    )

    points: dict[str, list[tuple[int, float, float]]] = {shape: [] for shape in shapes}
    for shape, sequence, lon, lat in read_columns(
        archive, "shapes.txt", "shape_id", "shape_pt_sequence", "shape_pt_lon", "shape_pt_lat"
    ):
        if shape in points:
            points[shape].append((int(sequence), round(float(lon), 5), round(float(lat), 5)))
    db.executemany(
        "INSERT INTO shapes VALUES (?, ?)",
        (
            (f"{feed}:{shape}", json.dumps([[lon, lat] for _, lon, lat in sorted(path)]))
            for shape, path in points.items()
        ),
    )
    return len(numbers)


class Schedule:
    def __init__(self, path: Path):
        self.path = path
        self._db = sqlite3.connect(path, check_same_thread=False)
        self.version = self._db.execute("SELECT value FROM meta WHERE key='version'").fetchone()[0]
        self.trip = lru_cache(maxsize=3000)(self._load_trip)

    def _load_trip(self, trip_id: str) -> Trip | None:
        row = self._db.execute(
            "SELECT number, line, headsign, shape_id FROM trips WHERE id = ?", (trip_id,)
        ).fetchone()
        if row is None:
            return None
        stops = self._db.execute(
            """
            SELECT st.sequence, st.stop_id, s.name, st.departure, s.latitude, s.longitude
            FROM stop_times AS st JOIN stops AS s ON s.id = st.stop_id
            WHERE st.trip = ? ORDER BY st.sequence
            """,
            (row[0],),
        ).fetchall()
        return Trip(row[1], row[2], row[3], tuple(ScheduledStop(*stop) for stop in stops))

    def shape(self, shape_id: str | None) -> list[list[float]]:
        row = self._db.execute("SELECT points FROM shapes WHERE id = ?", (shape_id,)).fetchone()
        return json.loads(row[0]) if row else []

    def close(self) -> None:
        self._db.close()


def remote_version(client: httpx.Client) -> str:
    stamps = [datetime.now(TIMEZONE).date().isoformat()]
    for feed in FEEDS:
        response = client.head(f"{FEED_URL}/GTFS_KRK_{feed}.zip")
        response.raise_for_status()
        stamps.append(response.headers.get("last-modified", ""))
    return "|".join(stamps)


def still_valid(built: str, wanted: str) -> bool:
    built_day, _, built_files = built.partition("|")
    wanted_day, _, wanted_files = wanted.partition("|")
    age = date.fromisoformat(wanted_day) - date.fromisoformat(built_day)
    return built_files == wanted_files and 0 <= age.days <= 1


def download_ready(client: httpx.Client, wanted: str, target: Path) -> bool:
    if not TIMETABLE_URL:
        return False
    try:
        with tempfile.TemporaryFile() as file:
            with client.stream("GET", TIMETABLE_URL, follow_redirects=True) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    file.write(chunk)
            file.seek(0)
            with gzip.open(file) as packed, target.open("wb") as unpacked:
                shutil.copyfileobj(packed, unpacked)
        ready = Schedule(target)
        ready.close()
        return still_valid(ready.version, wanted)
    except (httpx.HTTPError, OSError, EOFError, zlib.error, sqlite3.Error) as error:
        log.info("No ready timetable: %s", type(error).__name__)
        return False


def build(client: httpx.Client, version: str, target: Path) -> None:
    today = datetime.now(TIMEZONE).date()
    days = [today + timedelta(days=offset) for offset in (-1, 0, 1)]
    db = sqlite3.connect(target)
    try:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
        for feed in FEEDS:
            with tempfile.TemporaryFile() as file:
                with client.stream("GET", f"{FEED_URL}/GTFS_KRK_{feed}.zip") as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes():
                        file.write(chunk)
                with zipfile.ZipFile(file) as archive:
                    trips = import_feed(db, archive, feed, days)
            log.info("Timetable %s: imported %d trips", feed, trips)
        db.execute("INSERT INTO meta VALUES ('version', ?)", (version,))
        db.commit()
    finally:
        db.close()


def load_schedule(current: Schedule | None = None) -> Schedule | None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT}) as client:
        version = remote_version(client)
        if current and still_valid(current.version, version):
            return None

        for path in sorted(DATA_DIR.glob("schedule-*.db"), reverse=True):
            saved = Schedule(path)
            if still_valid(saved.version, version):
                return saved
            saved.close()

        name = f"schedule-{datetime.now(TIMEZONE):%Y%m%d-%H%M%S}.db"
        building = DATA_DIR / f"{name}.building"
        if download_ready(client, version, building):
            log.info("Downloaded a ready timetable")
        else:
            building.unlink(missing_ok=True)
            build(client, version, building)

    building.rename(DATA_DIR / name)
    return Schedule(DATA_DIR / name)


def remove_old_schedules(keep: Path) -> None:
    for path in DATA_DIR.glob("schedule-*"):
        if path != keep:
            try:
                path.unlink()
            except OSError:
                log.info("Old timetable %s is still in use, leaving it", path.name)
