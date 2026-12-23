from datetime import date, datetime

import pytest

from app.config import TIMEZONE
from app.delays import (
    LiveStop,
    ScheduledStop,
    UpcomingStop,
    current_delay,
    match_stops,
    parse_gtfs_time,
    service_day_start,
    trip_phase,
)


def at(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=TIMEZONE).timestamp())


def stop(sequence: int, stop_id: str, departure: str) -> ScheduledStop:
    return ScheduledStop(
        sequence, stop_id, stop_id.upper(), parse_gtfs_time(departure), 50.06, 19.94
    )


def upcoming(sequence: int, delay: int | None = 0, announced: int | None = 1000) -> UpcomingStop:
    return UpcomingStop(sequence, "x", "X", 1000, announced, delay, 50.06, 19.94)


TRIP = [stop(1, "a", "10:00:00"), stop(2, "b", "10:05:00"), stop(3, "c", "10:10:00")]


def test_gtfs_time_can_pass_midnight():
    assert parse_gtfs_time("25:10:30") == 25 * 3600 + 10 * 60 + 30


@pytest.mark.parametrize("day", ["2026-12-23", "2026-03-29", "2026-10-25"])
def test_ten_oclock_is_ten_oclock_even_when_clocks_change(day):
    start = service_day_start(date.fromisoformat(day))
    assert start + 10 * 3600 == at(f"{day}T10:00:00")


def test_delay_is_live_time_minus_timetable():
    day, stops = match_stops(TRIP, [LiveStop("b", at("2026-12-23T10:07:00"))])
    assert day == date(2026, 12, 23)
    assert [(s.sequence, s.delay) for s in stops] == [(2, 120)]


def test_trip_after_midnight_belongs_to_the_previous_day():
    night = [stop(1, "a", "24:30:00")]
    day, stops = match_stops(night, [LiveStop("a", at("2026-12-24T00:31:00"))])
    assert day == date(2026, 12, 23)
    assert stops[0].delay == 60


def test_loop_visiting_the_same_stop_twice_is_matched_in_order():
    loop = [stop(1, "a", "10:00:00"), stop(2, "b", "10:05:00"), stop(3, "a", "10:10:00")]
    live = [LiveStop("b", at("2026-12-23T10:05:00")), LiveStop("a", at("2026-12-23T10:11:00"))]
    _, stops = match_stops(loop, live)
    assert [(s.sequence, s.delay) for s in stops] == [(2, 0), (3, 60)]


def test_impossible_delay_and_unknown_stops_are_dropped():
    live = [
        LiveStop("zzz", at("2026-12-23T10:00:00")),
        LiveStop("b", at("2026-12-23T10:05:00")),
        LiveStop("c", at("2026-12-23T13:00:00")),
    ]
    _, stops = match_stops(TRIP, live)
    assert [s.delay for s in stops] == [0, None]


def test_no_live_times_means_no_delay():
    assert match_stops(TRIP, [LiveStop("b", 0)]) == (None, [])
    assert current_delay([]) is None


@pytest.mark.parametrize(
    ("stops", "expected"),
    [
        ([], "unknown"),
        ([upcoming(30, 1500)], "finishing"),  # parked at the terminus or past it
        ([upcoming(1), upcoming(2)], "waiting"),
        ([upcoming(2, -500), upcoming(3)], "waiting"),
        ([upcoming(2, 90), upcoming(3)], "running"),
        ([upcoming(9, 4400, announced=1000 + 4400), upcoming(10)], "unknown"),
        ([upcoming(9, 200, announced=1060), upcoming(10)], "running"),
    ],
)
def test_only_vehicles_on_the_way_have_a_trustworthy_delay(stops, expected):
    assert trip_phase(stops, 50.06, 19.94, now=1000) == expected


@pytest.mark.parametrize(
    ("latitude", "announced", "expected"),
    [
        (50.05, 1000, "running"),
        (50.01, 1000, "unknown"),
        (50.01, 900, "unknown"),
        (50.01, 1000 + 240, "running"),
    ],
)
def test_vehicle_too_far_from_its_next_stop_has_no_delay(latitude, announced, expected):
    stops = [upcoming(9, 300, announced), upcoming(10)]
    assert trip_phase(stops, latitude, 19.94, now=1000) == expected
