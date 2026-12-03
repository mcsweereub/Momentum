from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from momentum.api.app import create_app
from momentum.store import Store

TOKEN = "test-token-0123456789"  # the hub contract requires at least 16 characters
AUTH = {"X-Hub-Token": TOKEN}
TODAY = date(2026, 12, 3)  # a Thursday


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MOMENTUM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "t.sqlite3")
    yield s
    s.close()


@pytest.fixture
def client(store):
    app = create_app(store, token=TOKEN, today=lambda: TODAY)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def make(store, **values):
    from momentum.habits import create_habit

    values.setdefault("name", "Habit")
    return create_habit(store, values, today=values.pop("start", TODAY))
