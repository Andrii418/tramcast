import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.config import TIMEZONE
from app.delays import LiveStop, ScheduledStop, service_day_start
from app.live import LiveCity, join, to_passage
from app.main import app
from app.realtime import VehiclePosition
from app.schedule import Trip


def make_vehicle(seen: int):
    start = service_day_start(datetime.fromtimestamp(seen, TIMEZONE).date())
    second = seen - start - 120
    stops = tuple(
        ScheduledStop(number, f"T:{name}", name, second + (number - 2) * 300, 50.06, 19.95)
        for number, name in enumerate(("Start", "Rondo", "Koniec"), 1)
    )
    position = VehiclePosition("T:301", "301", "T", "T:trip", 50.06, 19.95, 90, 2, False, seen)
    live = [LiveStop("T:Rondo", seen + 60), LiveStop("T:Koniec", seen + 360)]
    return join(position, Trip("50", "Koniec", None, stops), live)


class NoShapes:
    def shape(self, shape_id):
        return []


@pytest.fixture
def client():
    now = int(time.time())
    city = LiveCity(schedule=NoShapes())
    city.feeds["T"] = {"T:301": make_vehicle(now)}
    city.updated["T"] = now
    city.ready = True
    app.state.city = city
    return TestClient(app)


def test_vehicle_list(client):
    data = client.get("/api/vehicles").json()
    [tram] = data["vehicles"]
    assert data["ready"] is True
    assert (tram["line"], tram["type"], tram["delay"], tram["phase"]) == (
        "50",
        "tram",
        180,
        "running",
    )


def test_vehicle_details_list_only_stops_ahead(client):
    stops = client.get("/api/vehicles/T:301").json()["stops"]
    assert [stop["name"] for stop in stops] == ["Rondo", "Koniec"]


def test_unknown_vehicle_is_404(client):
    assert client.get("/api/vehicles/T:999").status_code == 404


def test_silent_vehicle_disappears(client):
    app.state.city.feeds["T"]["T:301"] = make_vehicle(int(time.time()) - 600)
    assert client.get("/api/vehicles").json()["vehicles"] == []


def test_page_is_served(client):
    assert "TramCast" in client.get("/").text


def test_only_trustworthy_delays_go_to_history():
    now = int(time.time())
    vehicle = make_vehicle(now)
    saved = to_passage(vehicle)
    assert (saved.sequence, saved.delay, saved.line) == (2, 180, "50")
    assert saved.operator_forecast == "[180, 180]"

    parked = join(
        vehicle.position.__class__("T:1", "1", "T", "T:trip", 50.0, 19.95, 0, 3, True, now),
        vehicle.trip,
        [LiveStop("T:Koniec", now + 360)],
    )
    assert (parked.phase, parked.delay, to_passage(parked)) == ("finishing", None, None)
