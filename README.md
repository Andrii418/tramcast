# TramCast

[![tests](../../actions/workflows/tests.yml/badge.svg)](../../actions/workflows/tests.yml)

Live map of trams and buses in Kraków, Poland, with real delays.

![Live map of Kraków with vehicles coloured by delay](docs/map.png)

**Version 1** is the live map and the delay history. **Version 2** will add a model that
predicts how each delay develops. It needs a few weeks of recorded data first.

## What it does

- Shows every tram and bus that reports its position, 600+ on a weekday morning,
  refreshed every 10 seconds.
- Compares live times with the timetable and colours each vehicle by its delay.
- Shows the route and the next stops of any vehicle you click.
- Saves one row per trip and stop to SQLite, about 100x less than storing raw positions.

![A selected tram with its route and next stops](docs/tram.png)

## Plan for version 2: predicting delays

For trams, the operator's forecast assumes that a delay never changes: a tram that is 138
seconds late is announced 138 seconds late at every remaining stop. In a check on 23
December 2026 this held for all 57 late trams and all 44 late Mobilis buses. MPK buses
already get a varying forecast (115 of 155), so they are a harder test.

The operator's forecast is saved next to every measurement. The model will be compared
with it on days it has not seen, and the result will be published here even if the
improvement is small.

## Problems found in the data

| Problem | What the app does |
|---|---|
| Vehicles parked at the terminus, or heading to the depot, "arrive" for ever, so their delay grows by a second every second (+73 min topped the first ranking) | Ignores delays on the last leg |
| Vehicles waiting to depart are reported as minutes early | Shows them as waiting |
| The operator overwrites files in place, so a download can be empty or cut in half | Retries, then keeps the last good data |
| Trams send no stop numbers, and some trips visit a stop twice | Matches stops in travel order |
| Trips after midnight use times such as `25:10` and belong to the previous day | Uses GTFS service days, including clock changes |

## Run it

Windows: double-click `start.bat`. Any system with Python 3.12+:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app
```

With Docker: `docker compose up --build`. Then open http://localhost:8000. No API
keys needed.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

## How it is built

```
ZTP live files ──► realtime.py ─┐
                                ├─► live.py ──► main.py (API) ──► map in the browser
ZTP timetable ──► schedule.py ──┘      │
                  delays.py (maths) ───┴─► history.py ──► history.db
```

Importing the timetable means reading over 800,000 rows, which is slow on a small server.
GitHub Actions checks every hour whether it has changed and publishes a ready database, so
the app only downloads one file. If that file is missing or out of date, the app imports the
timetable itself. In a local test this cut the CPU time of a start from 9.3 to 2.2 seconds.

Python, FastAPI, SQLite, Protocol Buffers (GTFS-Realtime), MapLibre GL, Canvas, pytest.

Interactive API documentation is at `/docs`.

## Data and licences

Transport data: [ZTP w Krakowie](https://gtfs.ztp.krakow.pl/),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); delays are calculated by this
project. Map: [OpenFreeMap](https://openfreemap.org/), © OpenMapTiles, data from
[OpenStreetMap](https://www.openstreetmap.org/copyright). TramCast is an independent
project and is not affiliated with ZTP or MPK.
