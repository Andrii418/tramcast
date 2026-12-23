from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import cos, hypot, radians

from .config import TIMEZONE

MIN_PLAUSIBLE = -15 * 60
MAX_PLAUSIBLE = 90 * 60

MAX_WAIT_FOR_NEXT_STOP = 15 * 60

MAX_SPEED = 25
POSITION_TOLERANCE = 1500
METRES_PER_DEGREE = 111_200


@dataclass(frozen=True, slots=True)
class ScheduledStop:
    sequence: int
    stop_id: str
    name: str
    departure: int
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class LiveStop:
    stop_id: str
    time: int


@dataclass(frozen=True, slots=True)
class UpcomingStop:
    sequence: int
    stop_id: str
    name: str
    scheduled: int
    announced: int | None
    delay: int | None
    latitude: float
    longitude: float


def parse_gtfs_time(value: str) -> int:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def service_day_start(day: date) -> int:
    noon = datetime.combine(day, time(12), TIMEZONE)
    return int(noon.timestamp()) - 12 * 3600


def find_service_day(departure: int, live_time: int) -> date:
    today = datetime.fromtimestamp(live_time, TIMEZONE).date()
    candidates = (today + timedelta(days=offset) for offset in (-1, 0, 1))
    return min(candidates, key=lambda d: abs(service_day_start(d) + departure - live_time))


def match_stops(
    scheduled: Sequence[ScheduledStop], live: Sequence[LiveStop]
) -> tuple[date | None, list[UpcomingStop]]:
    pairs: list[tuple[ScheduledStop, LiveStop]] = []
    position = 0
    for update in live:
        found = next(
            (i for i in range(position, len(scheduled)) if scheduled[i].stop_id == update.stop_id),
            None,
        )
        if found is None:
            continue
        pairs.append((scheduled[found], update))
        position = found + 1

    first_timed = next(((s, u) for s, u in pairs if u.time), None)
    if first_timed is None:
        return None, []

    day = find_service_day(first_timed[0].departure, first_timed[1].time)
    start = service_day_start(day)
    upcoming = []
    for stop, update in pairs:
        planned = start + stop.departure
        delay = update.time - planned if update.time else None
        if delay is not None and not MIN_PLAUSIBLE <= delay <= MAX_PLAUSIBLE:
            delay = None
        upcoming.append(
            UpcomingStop(
                stop.sequence,
                stop.stop_id,
                stop.name,
                planned,
                update.time or None,
                delay,
                stop.latitude,
                stop.longitude,
            )
        )
    return day, upcoming


def current_delay(upcoming: Sequence[UpcomingStop]) -> int | None:
    return next((stop.delay for stop in upcoming if stop.delay is not None), None)


def is_reachable(stop: UpcomingStop, latitude: float, longitude: float, now: int) -> bool:
    north = (stop.latitude - latitude) * METRES_PER_DEGREE
    east = (stop.longitude - longitude) * METRES_PER_DEGREE * cos(radians(latitude))
    seconds_left = max(stop.announced - now, 0)
    return hypot(north, east) <= POSITION_TOLERANCE + MAX_SPEED * seconds_left


def trip_phase(
    upcoming: Sequence[UpcomingStop], latitude: float, longitude: float, now: int
) -> str:
    if not upcoming:
        return "unknown"
    nearest = upcoming[0]
    if len(upcoming) == 1:
        return "finishing"
    if nearest.sequence == 1 or (nearest.sequence == 2 and (nearest.delay or 0) < -60):
        return "waiting"
    if nearest.announced and nearest.announced - now > MAX_WAIT_FOR_NEXT_STOP:
        return "unknown"
    timed = next((stop for stop in upcoming if stop.delay is not None), None)
    if timed and not is_reachable(timed, latitude, longitude, now):
        return "unknown"
    return "running"
