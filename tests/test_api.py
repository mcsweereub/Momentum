from __future__ import annotations

from fastapi.testclient import TestClient

from momentum.api.app import create_app

from .conftest import AUTH, TODAY, TOKEN


def test_health_open_rest_guarded(client):
    assert client.get("/health").json()["app"] == "momentum"
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"X-Hub-Token": "wrong-token-000000000"}).status_code == 401
    assert client.get(f"/api/status?token={TOKEN}").status_code == 401  # never in a URL
    r = client.get("/api/status", headers={**AUTH, "Host": "evil.example"})
    assert r.status_code == 421
    r = client.get("/api/status", headers=AUTH)
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_token_required(store):
    import pytest

    with pytest.raises(ValueError):
        create_app(store, token="short")


def test_cors_only_for_given_origin(store):
    app = create_app(store, token=TOKEN, origins=["http://127.0.0.1:9000"], today=lambda: TODAY)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        ok = c.options("/api/status", headers={"Origin": "http://127.0.0.1:9000", "Access-Control-Request-Method": "GET"})
        assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:9000"
        bad = c.options("/api/status", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
        assert "access-control-allow-origin" not in bad.headers


def test_habit_crud_and_logging_flow(client):
    r = client.post("/api/habits", json={"name": "Water", "kind": "count", "unit": "glasses", "target": 8}, headers=AUTH)
    assert r.status_code == 200, r.text
    hid = r.json()["habit"]["id"]
    rev = client.get("/api/status", headers=AUTH).json()["revision"]
    r = client.post("/api/entries", json={"habit_id": hid, "value": 3}, headers=AUTH)
    assert r.json()["day_value"] == 3 and r.json()["card"]["progress_words"] == "3 of 8 glasses today"
    assert client.get("/api/status", headers=AUTH).json()["revision"] > rev  # the UI notices changes
    client.post("/api/entries", json={"habit_id": hid, "value": 2, "date": "2026-12-02"}, headers=AUTH)
    assert client.post("/api/entries", json={"habit_id": hid, "value": 2, "date": "2026-12-04"}, headers=AUTH).status_code == 422
    today = client.get("/api/today", headers=AUTH).json()
    assert today["habits"][0]["day_value"] == 3 and today["due"] == 1
    entries = client.get("/api/entries", params={"habit_id": hid}, headers=AUTH).json()
    assert entries["total"] == 2
    eid = entries["entries"][0]["id"]
    assert client.patch(f"/api/entries/{eid}", json={"value": 4}, headers=AUTH).json()["entry"]["value"] == 4
    assert client.delete(f"/api/entries/{eid}", headers=AUTH).json()["ok"]
    r = client.put(f"/api/habits/{hid}", json={"target": 6, "aliases": ["hydration"]}, headers=AUTH)
    assert r.json()["habit"]["target"] == 6 and r.json()["habit"]["aliases"] == ["hydration"]
    stats = client.get(f"/api/habits/{hid}/stats", params={"date_from": "2026-11-27"}, headers=AUTH).json()
    assert len(stats["days"]) == 7 and stats["streak"]["unit"] == "day"
    assert client.get("/api/progress", headers=AUTH).json()["habits"][0]["habit"]["name"] == "Water"
    r = client.put(f"/api/habits/{hid}", json={"archived": True}, headers=AUTH)
    assert client.get("/api/habits", headers=AUTH).json()["habits"] == []
    assert len(client.get("/api/habits?archived=true", headers=AUTH).json()["habits"]) == 1
    assert client.delete(f"/api/habits/{hid}", headers=AUTH).json()["ok"]


def test_validation_errors_are_readable(client):
    r = client.post("/api/habits", json={"name": "Read", "kind": "amount", "unit": "pages"}, headers=AUTH)
    assert r.status_code == 422 and "target" in r.json()["detail"]
    r = client.post("/api/habits", json={"name": "X", "kind": "check", "bogus": 1}, headers=AUTH)
    assert r.status_code == 422  # strict models


def test_demo_load_and_clear(client):
    r = client.post("/api/demo", headers=AUTH)
    assert r.status_code == 200 and r.json()["habits"] == 11 and r.json()["entries"] > 1000
    s = client.get("/api/status", headers=AUTH).json()
    assert s["demo"] is True
    assert client.post("/api/demo", headers=AUTH).status_code == 409
    p = client.get("/api/progress", params={"date_from": "2026-07-07"}, headers=AUTH).json()
    assert p["consistency"]["pct"] is not None and len(p["weeks"]) > 20
    assert client.delete("/api/demo", headers=AUTH).json()["habits_removed"] == 11
    assert client.get("/api/breaks", headers=AUTH).json()["breaks"] == []
    assert client.get("/api/status", headers=AUTH).json()["habits"] == 0
