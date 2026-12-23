from dataclasses import dataclass

import httpx
from google.transit import gtfs_realtime_pb2

from .config import FEED_URL
from .delays import LiveStop

STOPPED_AT = gtfs_realtime_pb2.VehiclePosition.STOPPED_AT


@dataclass(frozen=True, slots=True)
class VehiclePosition:
    id: str
    label: str
    feed: str
    trip_id: str
    latitude: float
    longitude: float
    bearing: float | None
    stop_sequence: int
    stopped: bool
    timestamp: int


def _decode(content: bytes) -> gtfs_realtime_pb2.FeedMessage:
    if not content:
        raise ValueError("empty feed file")
    message = gtfs_realtime_pb2.FeedMessage()
    message.ParseFromString(content)
    return message


def parse_positions(content: bytes, feed: str) -> list[VehiclePosition]:
    vehicles = []
    for entity in _decode(content).entity:
        item = entity.vehicle
        if not item.trip.trip_id or not item.position.latitude:
            continue
        has_bearing = item.position.HasField("bearing")
        vehicles.append(
            VehiclePosition(
                id=f"{feed}:{item.vehicle.id or entity.id}",
                label=item.vehicle.label or item.vehicle.id,
                feed=feed,
                trip_id=f"{feed}:{item.trip.trip_id}",
                latitude=round(item.position.latitude, 6),
                longitude=round(item.position.longitude, 6),
                bearing=round(item.position.bearing) if has_bearing else None,
                stop_sequence=item.current_stop_sequence,
                stopped=item.current_status == STOPPED_AT,
                timestamp=item.timestamp,
            )
        )
    return vehicles


def parse_trip_updates(content: bytes, feed: str) -> dict[str, list[LiveStop]]:
    trips = {}
    for entity in _decode(content).entity:
        update = entity.trip_update
        trips[f"{feed}:{update.trip.trip_id}"] = [
            LiveStop(f"{feed}:{stop.stop_id}", stop.departure.time or stop.arrival.time)
            for stop in update.stop_time_update
        ]
    return trips


async def fetch_feed(
    client: httpx.AsyncClient, feed: str
) -> tuple[list[VehiclePosition], dict[str, list[LiveStop]]]:
    positions = await client.get(f"{FEED_URL}/VehiclePositions_{feed}.pb")
    positions.raise_for_status()
    updates = await client.get(f"{FEED_URL}/TripUpdates_{feed}.pb")
    updates.raise_for_status()
    return parse_positions(positions.content, feed), parse_trip_updates(updates.content, feed)
