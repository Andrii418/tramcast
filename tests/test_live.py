import asyncio

import pytest

from app import live


class EmptyTimetable:
    def trip(self, trip_id):
        return None


@pytest.fixture
def city(monkeypatch):
    monkeypatch.setattr(live, "RETRY_SECONDS", 0)
    city = live.LiveCity(schedule=EmptyTimetable())
    city.feeds["T"] = {"T:301": "vehicle from the previous poll"}
    return city


def fake_fetch(monkeypatch, failures: int) -> list:
    calls = []

    async def fetch(client, feed):
        calls.append(feed)
        if len(calls) <= failures:
            raise ValueError("half-written file")
        return [], {}

    monkeypatch.setattr(live, "fetch_feed", fetch)
    return calls


def test_half_written_file_is_read_again(city, monkeypatch):
    calls = fake_fetch(monkeypatch, failures=1)
    asyncio.run(city._poll_feed(None, "T"))
    assert len(calls) == 2
    assert "T" in city.updated


def test_broken_feed_keeps_the_last_good_data(city, monkeypatch):
    calls = fake_fetch(monkeypatch, failures=99)
    asyncio.run(city._poll_feed(None, "T"))
    assert len(calls) == live.FETCH_ATTEMPTS
    assert city.feeds["T"] == {"T:301": "vehicle from the previous poll"}
    assert "T" not in city.updated
