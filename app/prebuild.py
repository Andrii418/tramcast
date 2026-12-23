import gzip
import logging
import os
import shutil
import tempfile
from pathlib import Path

import httpx

from .config import USER_AGENT
from .schedule import Schedule, build, download_ready, remote_version

OUTPUT = Path("timetable.db.gz")

log = logging.getLogger(__name__)


def is_published(client: httpx.Client, version: str, folder: Path) -> bool:
    path = folder / "published.db"
    if not download_ready(client, version, path):
        return False
    published = Schedule(path)
    published.close()
    return published.version == version


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with (
        tempfile.TemporaryDirectory() as folder,
        httpx.Client(timeout=60, headers={"User-Agent": USER_AGENT}) as client,
    ):
        version = remote_version(client)
        scheduled = os.getenv("GITHUB_EVENT_NAME") == "schedule"
        if scheduled and is_published(client, version, Path(folder)):
            log.info("The published timetable is up to date")
            return
        path = Path(folder) / "timetable.db"
        build(client, version, path)
        with path.open("rb") as source, gzip.open(OUTPUT, "wb", compresslevel=6) as target:
            shutil.copyfileobj(source, target)
        log.info("Saved %s, %.1f MB", OUTPUT, OUTPUT.stat().st_size / 2**20)


if __name__ == "__main__":
    main()
