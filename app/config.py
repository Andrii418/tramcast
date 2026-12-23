import os
from pathlib import Path
from zoneinfo import ZoneInfo

FEED_URL = os.getenv("TRAMCAST_FEED_URL", "https://gtfs.ztp.krakow.pl")
DATA_DIR = Path(os.getenv("TRAMCAST_DATA_DIR", "data"))
POLL_SECONDS = float(os.getenv("TRAMCAST_POLL_SECONDS", "10"))
ON_RENDER = os.getenv("RENDER") == "true"
RECORD_HISTORY = os.getenv("TRAMCAST_RECORD_HISTORY", "0" if ON_RENDER else "1") != "0"
TIMETABLE_URL = os.getenv(
    "TRAMCAST_TIMETABLE_URL",
    "https://github.com/Andrii418/tramcast/releases/download/timetable/timetable.db.gz",
)

TIMEZONE = ZoneInfo("Europe/Warsaw")
USER_AGENT = "TramCast/0.1"

FEEDS = {"T": "tram", "A": "bus", "M": "bus"}

STALE_VEHICLE_SECONDS = 300
