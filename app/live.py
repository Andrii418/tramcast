import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

import httpx

from .config import (
    DATA_DIR,
    FEEDS,
    POLL_SECONDS,
    RECORD_HISTORY,
    STALE_VEHICLE_SECONDS,
    USER_AGENT,
)
from .delays import (
    LiveStop,
    UpcomingStop,
    current_delay,
    match_stops,
    trip_phase,
)
from .history import History, Passage
from .realtime import VehiclePosition, fetch_feed
from .schedule import Schedule, Trip, load_schedule, remove_old_schedules

log = logging.getLogger(__name__)

SCHEDULE_CHECK_SECONDS = 600
FETCH_ATTEMPTS = 3
RETRY_SECONDS = 1
FORECAST_STOPS = 12


@dataclass(frozen=True, slots=True)
class Vehicle:
    position: VehiclePosition
    trip: Trip
    service_date: str | None
    upcoming: list[UpcomingStop]
    phase: str
    delay: int | None

    def summary(self) -> dict:
        p = self.position
        return {
            "id": p.id,
            "label": p.label,
            "type": FEEDS[p.feed],
            "line": self.trip.line,
            "headsign": self.trip.headsign,
            "lat": p.latitude,
            "lon": p.longitude,
            "bearing": p.bearing,
            "stopped": p.stopped,
            "phase": self.phase,
            "delay": self.delay,
            "seen": p.timestamp,
        }


def join(position: VehiclePosition, trip: Trip, live: list[LiveStop]) -> Vehicle:
    day, upcoming = match_stops(trip.stops, live)
    ahead = [stop for stop in upcoming if stop.sequence >= position.stop_sequence]
    phase = trip_phase(ahead, position.latitude, position.longitude, position.timestamp)
    return Vehicle(
        position=position,
        trip=trip,
        service_date=day.isoformat() if day else None,
        upcoming=ahead,
        phase=phase,
        delay=current_delay(ahead) if phase == "running" else None,
    )


def to_passage(vehicle: Vehicle) -> Passage | None:
    if vehicle.delay is None or vehicle.service_date is None:
        return None
    stop = next(s for s in vehicle.upcoming if s.delay is not None)
    return Passage(
        service_date=vehicle.service_date,
        trip_id=vehicle.position.trip_id,
        sequence=stop.sequence,
        line=vehicle.trip.line,
        vehicle_id=vehicle.position.id,
        stop_id=stop.stop_id,
        scheduled=stop.scheduled,
        delay=stop.delay,
        seen=vehicle.position.timestamp,
        operator_forecast=json.dumps([s.delay for s in vehicle.upcoming[:FORECAST_STOPS]]),
    )


@dataclass
class LiveCity:
    schedule: Schedule | None = None
    history: History | None = None
    feeds: dict[str, dict[str, Vehicle]] = field(default_factory=dict)
    updated: dict[str, float] = field(default_factory=dict)
    ready: bool = False

    def vehicles(self) -> list[Vehicle]:
        oldest = time.time() - STALE_VEHICLE_SECONDS
        return [
            vehicle
            for feed in self.feeds.values()
            for vehicle in feed.values()
            if vehicle.position.timestamp >= oldest
        ]

    def find(self, vehicle_id: str) -> Vehicle | None:
        return self.feeds.get(vehicle_id.partition(":")[0], {}).get(vehicle_id)

    async def _poll_feed(self, client: httpx.AsyncClient, feed: str) -> None:
        for attempt in range(1, FETCH_ATTEMPTS + 1):
            try:
                positions, updates = await fetch_feed(client, feed)
                break
            except Exception as error:
                if attempt == FETCH_ATTEMPTS:
                    log.warning("Feed %s skipped this time: %s", feed, type(error).__name__)
                    return
                await asyncio.sleep(RETRY_SECONDS)
        vehicles = {}
        for position in positions:
            trip = self.schedule.trip(position.trip_id)
            if trip and trip.stops:
                live = updates.get(position.trip_id, [])
                vehicles[position.id] = join(position, trip, live)
        if positions and not vehicles:
            log.warning("Feed %s does not match the timetable yet", feed)
        self.feeds[feed] = vehicles
        self.updated[feed] = time.time()

    async def refresh_schedule(self) -> None:
        fresh = await asyncio.to_thread(load_schedule, self.schedule)
        if fresh:
            old, self.schedule = self.schedule, fresh
            if old:
                old.close()
            remove_old_schedules(keep=fresh.path)
            log.info("Timetable ready: %s", fresh.path.name)

    async def _schedule_loop(self) -> None:
        while True:
            try:
                await self.refresh_schedule()
            except Exception as error:
                log.warning("Timetable check failed, will retry: %s", error)
            await asyncio.sleep(SCHEDULE_CHECK_SECONDS if self.schedule else 15)

    async def _poll_loop(self) -> None:
        headers = {"User-Agent": USER_AGENT}
        async with httpx.AsyncClient(timeout=15, headers=headers) as client:
            while True:
                started = time.monotonic()
                if self.schedule:
                    try:
                        await asyncio.gather(*(self._poll_feed(client, feed) for feed in FEEDS))
                        self.ready = bool(self.updated)
                        if self.history:
                            passages = [to_passage(v) for v in self.vehicles()]
                            self.history.record(p for p in passages if p)
                    except Exception:
                        log.exception("Poll failed, will retry")
                    pause = POLL_SECONDS - (time.monotonic() - started)
                else:
                    pause = 1
                await asyncio.sleep(max(pause, 1))

    async def run(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if RECORD_HISTORY:
            self.history = History(DATA_DIR / "history.db")
        try:
            await asyncio.gather(self._schedule_loop(), self._poll_loop())
        finally:
            if self.history:
                self.history.close()
