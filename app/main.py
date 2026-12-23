import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from .config import POLL_SECONDS
from .live import LiveCity

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    job = asyncio.create_task(app.state.city.run())
    yield
    job.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await job


app = FastAPI(title="TramCast", version="0.1.0", lifespan=lifespan)
app.state.city = LiveCity()
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.get("/api/vehicles")
async def list_vehicles(request: Request) -> dict:
    city: LiveCity = request.app.state.city
    return {
        "ready": city.ready,
        "poll_seconds": POLL_SECONDS,
        "updated": max(city.updated.values(), default=None),
        "history": {
            "rows": city.history.rows if city.history else 0,
            "since": city.history.since if city.history else None,
        },
        "vehicles": [vehicle.summary() for vehicle in city.vehicles()],
    }


@app.get("/api/vehicles/{vehicle_id}")
async def vehicle_details(vehicle_id: str, request: Request) -> dict:
    city: LiveCity = request.app.state.city
    vehicle = city.find(vehicle_id)
    if vehicle is None:
        raise HTTPException(404, "This vehicle is not on the road any more")
    return vehicle.summary() | {
        "stops": [
            {
                "sequence": stop.sequence,
                "name": stop.name,
                "scheduled": stop.scheduled,
                "announced": stop.announced,
                "delay": stop.delay,
            }
            for stop in vehicle.upcoming
        ],
        "shape": city.schedule.shape(vehicle.trip.shape_id),
    }


@app.get("/api/health")
async def health(request: Request) -> dict:
    return {"status": "ok" if request.app.state.city.ready else "starting"}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
