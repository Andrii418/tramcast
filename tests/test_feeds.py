import gzip
import sqlite3
import zipfile
from datetime import date

import httpx
import pytest
from google.transit import gtfs_realtime_pb2

from app import schedule
from app.realtime import parse_positions, parse_trip_updates


def live_message() -> gtfs_realtime_pb2.FeedMessage:
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    return message


def test_position_is_read_and_prefixed_with_the_feed():
    message = live_message()
    entity = message.entity.add(id="1")
    entity.vehicle.trip.trip_id = "trip"
    entity.vehicle.vehicle.id = "301"
    entity.vehicle.position.latitude = 50.06
    entity.vehicle.position.longitude = 19.94
    entity.vehicle.current_status = entity.vehicle.STOPPED_AT
    message.entity.add(id="2").vehicle.vehicle.id = "no trip, so skipped"

    [vehicle] = parse_positions(message.SerializeToString(), "T")
    assert (vehicle.id, vehicle.trip_id, vehicle.stopped) == ("T:301", "T:trip", True)
    assert vehicle.bearing is None


def test_departure_time_wins_over_arrival_time():
    message = live_message()
    update = message.entity.add(id="1").trip_update
    update.trip.trip_id = "trip"
    both = update.stop_time_update.add(stop_id="a")
    both.arrival.time, both.departure.time = 100, 120
    update.stop_time_update.add(stop_id="b").arrival.time = 200

    stops = parse_trip_updates(message.SerializeToString(), "T")["T:trip"]
    assert [(s.stop_id, s.time) for s in stops] == [("T:a", 120), ("T:b", 200)]


def test_empty_file_is_an_error_not_an_empty_city():
    with pytest.raises(ValueError):
        parse_positions(b"", "T")


FILES = {
    "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
    "start_date,end_date\nweekly,0,0,1,0,0,0,0,20260101,20261231\n"
    "off,1,1,1,1,1,1,1,20260101,20261231\nother,0,0,0,0,0,0,0,20260101,20261231\n",
    "calendar_dates.txt": "service_id,date,exception_type\noff,20261223,2\nother,20261230,1\n",
    "routes.txt": "route_id,route_short_name\nr1,50\n",
    "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\n"
    "a,Rondo Mogilskie,50.06,19.96\nb,Kurdwanów,50.0,19.95\n",
    "trips.txt": "trip_id,route_id,service_id,trip_headsign,shape_id\n"
    "t1,r1,weekly,Kurdwanów,s1\nt2,r1,off,Nie dziś,s1\nt3,r1,other,Nie dziś,s1\n",
    "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    "t1,10:09:00,10:10:00,b,2\nt1,10:00:00,10:00:00,a,1\nt2,11:00:00,11:00:00,a,1\n",
    "shapes.txt": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
    "s1,50.0,19.95,2\ns1,50.06,19.96,1\n",
}


def test_only_trips_running_that_day_are_imported(tmp_path):
    with zipfile.ZipFile(tmp_path / "gtfs.zip", "w") as archive:
        for name, text in FILES.items():
            archive.writestr(name, text)

    db = sqlite3.connect(tmp_path / "schedule.db")
    db.executescript(schedule.SCHEMA)
    with zipfile.ZipFile(tmp_path / "gtfs.zip") as archive:
        assert schedule.import_feed(db, archive, "T", [date(2026, 12, 23)]) == 1
    db.execute("INSERT INTO meta VALUES ('version', 'test')")
    db.commit()
    db.close()

    timetable = schedule.Schedule(tmp_path / "schedule.db")
    trip = timetable.trip("T:t1")
    assert (trip.line, trip.headsign) == ("50", "Kurdwanów")
    assert [(s.sequence, s.name, s.departure) for s in trip.stops] == [
        (1, "Rondo Mogilskie", 36000),
        (2, "Kurdwanów", 36600),
    ]
    assert timetable.shape(trip.shape_id) == [[19.96, 50.06], [19.95, 50.0]]
    assert timetable.trip("T:t2") is None
    timetable.close()


FILES_STAMP = "Tue, 22 Dec 2026|Mon, 21 Dec 2026|Mon, 21 Dec 2026"


@pytest.mark.parametrize(
    ("wanted", "valid"),
    [
        (f"2026-12-23|{FILES_STAMP}", True),
        (f"2026-12-24|{FILES_STAMP}", True),
        (f"2026-12-25|{FILES_STAMP}", False),
        (f"2026-12-22|{FILES_STAMP}", False),
        ("2026-12-23|Wed, 23 Dec 2026|Mon, 21 Dec 2026|Mon, 21 Dec 2026", False),
    ],
)
def test_timetable_is_valid_for_two_days_unless_ztp_changes_it(wanted, valid):
    assert schedule.still_valid(f"2026-12-23|{FILES_STAMP}", wanted) is valid


def packed_timetable(folder, version: str) -> bytes:
    db = sqlite3.connect(folder / "packed.db")
    db.executescript(schedule.SCHEMA)
    db.execute("INSERT INTO meta VALUES ('version', ?)", (version,))
    db.commit()
    db.close()
    return gzip.compress((folder / "packed.db").read_bytes())


@pytest.mark.parametrize("problem", [None, "missing", "cut", "old"])
def test_ready_timetable_is_used_only_when_it_is_good(tmp_path, monkeypatch, problem):
    monkeypatch.setattr(schedule, "TIMETABLE_URL", "https://example.test/timetable.db.gz")
    version = f"2026-12-23|{FILES_STAMP}"
    body = packed_timetable(tmp_path, "2026-12-01|old files" if problem == "old" else version)
    if problem == "cut":
        body = body[: len(body) // 2]
    status = 404 if problem == "missing" else 200
    transport = httpx.MockTransport(lambda request: httpx.Response(status, content=body))
    with httpx.Client(transport=transport) as client:
        used = schedule.download_ready(client, version, tmp_path / "ready.db")
    assert used is (problem is None)
