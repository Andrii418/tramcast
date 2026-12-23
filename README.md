<div align="center">

<img src="app/static/icon.svg" width="72" alt="">

# TramCast

**Live map of Kraków's trams and buses with their real delays.**

[![tests](https://github.com/Andrii418/tramcast/actions/workflows/tests.yml/badge.svg)](https://github.com/Andrii418/tramcast/actions/workflows/tests.yml)
[![timetable](https://github.com/Andrii418/tramcast/actions/workflows/timetable.yml/badge.svg)](https://github.com/Andrii418/tramcast/actions/workflows/timetable.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

### [Open the live map](https://tramcast.onrender.com)

<sub>After a quiet period the server needs about a minute to wake up.</sub>

</div>

![Live map of Kraków with every vehicle coloured by its delay](docs/map.png)

TramCast combines the open data of Kraków's transport authority (ZTP) into one picture: where
each vehicle is, where it is heading and how late it is. The raw feeds contain many false
delays, so the app checks each one before showing it.

## Features

- **Whole city at once.** More than 600 vehicles on a weekday morning, refreshed every 10 seconds.
- **Delay at a glance.** Green is on time, yellow is 2–5 minutes late, red is over 5 minutes late.
- **Vehicle details.** Click a vehicle to see its route, its next stops, and planned and expected times.
- **Search and filters.** Find a line, show only trams or buses, or open the most delayed vehicles.
- **Delay history.** Every measured delay is stored in SQLite, one row per trip and stop.
- **Desktop and mobile.** The interface is in Polish and adapts to small screens.

![A selected tram with its route and next stops](docs/tram.png)

## How it works

```mermaid
flowchart LR
    live["ZTP live feeds<br/>GTFS-Realtime"] -->|every 10 s| realtime["realtime.py<br/>decode"]
    static["ZTP timetable<br/>GTFS"] -->|checked hourly| actions["GitHub Actions<br/>build database"]
    actions -->|ready SQLite file| schedule["schedule.py<br/>timetable"]
    realtime --> city["live.py + delays.py<br/>match and measure"]
    schedule --> city
    city --> api["main.py<br/>FastAPI"]
    city --> history[("history.db")]
    api --> map["MapLibre map<br/>in the browser"]
```

A background task downloads vehicle positions and stop times for trams and two bus operators,
matches each vehicle to its trip in the timetable and calculates the delay. The browser gets
the prepared result, so the number of visitors does not affect the load on ZTP servers.

## Making the data reliable

| What the feeds contain | How TramCast handles it |
|---|---|
| A vehicle parked at the terminus keeps "arriving", so its delay grows every second | Ignores delays on the last leg of a trip |
| A vehicle can be announced as arriving at a stop that is several kilometres away | Compares the distance with the time left and hides the delay if it is impossible |
| A vehicle waiting to depart looks several minutes early | Marks it as waiting |
| Files are replaced while being read, so a download can be empty or cut in half | Retries, then keeps the last good data |
| Trams send no stop numbers, and some trips visit the same stop twice | Matches stops in travel order |
| Night trips use times such as `25:10` and belong to the previous day | Calculates with service days, including clock changes |

## Fast start on a small server

The timetable has over 800,000 stop times for three days, too many to import quickly on a
server with 0.1 CPU. GitHub Actions checks for changes every hour and publishes a ready
database, so the server downloads a single 10 MB file. In a local test this cut the CPU time
of a start from 9.3 to 2.2 seconds. If the file is missing or out of date, the app builds the
timetable itself.

## Run it locally

No API keys or accounts are needed.

**Docker**

```bash
docker compose up --build
```

**Python 3.13**

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app
```

**Windows:** double-click `start.bat`.

The map is then available at http://localhost:8000.

## API

| Endpoint | Returns |
|---|---|
| `GET /api/vehicles` | All vehicles with position, line, direction and delay in seconds |
| `GET /api/vehicles/{id}` | One vehicle with its route and next stops |
| `GET /api/health` | Application status |
| `GET /docs` | [Interactive documentation](https://tramcast.onrender.com/docs) |

## Configuration

All settings are optional environment variables.

| Variable | Default | Meaning |
|---|---|---|
| `TRAMCAST_POLL_SECONDS` | `10` | Time between refreshes |
| `TRAMCAST_DATA_DIR` | `data` | Folder for the databases |
| `TRAMCAST_RECORD_HISTORY` | `1`, on Render `0` | Set to `0` to stop saving delays |
| `TRAMCAST_TIMETABLE_URL` | release file in this repository | Ready timetable, empty to always build it locally |
| `TRAMCAST_FEED_URL` | `https://gtfs.ztp.krakow.pl` | Source of the ZTP feeds |

## Tests

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
ruff format --check .
```

Every push runs the tests, checks the code style, builds the Docker image and confirms that the
container responds.

## Tech stack

| Area | Tools |
|---|---|
| Backend | Python, FastAPI, asyncio, httpx |
| Data | GTFS, GTFS-Realtime (Protocol Buffers), SQLite |
| Frontend | JavaScript, MapLibre GL, Canvas |
| Quality | pytest, Ruff, GitHub Actions |
| Deployment | Docker, Render |

## Data and licences

Transport data comes from [ZTP w Krakowie](https://gtfs.ztp.krakow.pl/) under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Delays are calculated by TramCast.
The map uses [OpenFreeMap](https://openfreemap.org/) and © OpenMapTiles, with data from
[OpenStreetMap](https://www.openstreetmap.org/copyright). TramCast is an independent project
and is not affiliated with ZTP or MPK.
