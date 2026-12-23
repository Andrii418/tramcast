import pytest

from app.history import History, Passage


def passage(**changes) -> Passage:
    values = {
        "service_date": "2026-12-23", "trip_id": "T:1", "sequence": 5, "line": "50",
        "vehicle_id": "T:301", "stop_id": "T:a", "scheduled": 1000, "delay": 60, "seen": 1050,
        "operator_forecast": "[60, 60]",
    }  # fmt: skip
    return Passage(**values | changes)


@pytest.fixture
def history(tmp_path):
    history = History(tmp_path / "history.db")
    yield history
    history.close()


def rows(history):
    query = "SELECT sequence, delay, first_seen, last_seen FROM passages ORDER BY sequence"
    return history._db.execute(query).fetchall()


def test_one_row_per_stop_keeps_the_latest_delay(history):
    history.record([passage()])
    history.record([passage(delay=90, seen=1060)])
    assert rows(history) == [(5, 90, 1050, 1060)]


def test_forecast_comes_from_the_same_moment_as_the_delay(history):
    history.record([passage()])
    history.record([passage(delay=90, seen=1060, operator_forecast="[90, 80]")])
    query = "SELECT delay, operator_forecast FROM passages"
    assert history._db.execute(query).fetchall() == [(90, "[90, 80]")]


def test_next_stop_adds_a_row(history):
    history.record([passage()])
    history.record([passage(sequence=6, delay=75, seen=1100)])
    assert [r[:2] for r in rows(history)] == [(5, 60), (6, 75)]
    assert history.rows == 2


def test_unchanged_vehicle_is_not_written_again(history):
    assert history.record([passage()]) == 1
    assert history.record([passage(seen=1070)]) == 0


def test_history_survives_a_restart(tmp_path):
    first = History(tmp_path / "h.db")
    first.record([passage()])
    first.close()
    second = History(tmp_path / "h.db")
    assert (second.rows, second.since) == (1, 1050)
    second.close()
