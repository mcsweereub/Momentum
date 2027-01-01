from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from momentum import phone

from .conftest import TODAY, make

KEY = "phone-key-0123456789abcdef"
AUTH = {"X-Hub-Token": KEY}
HOST = "laptop.tail1234.ts.net"


@pytest.fixture
def static(tmp_path):
    d = tmp_path / "dist-phone"
    d.mkdir()
    (d / "index.html").write_text("<title>phone</title>", encoding="utf-8")
    (d / "sw.js").write_text("// sw", encoding="utf-8")
    return d


@pytest.fixture
def phone_client(store, static):
    app = phone.create_phone_app(store, key=KEY, static_dir=static, hosts={"192.168.1.20"}, today=lambda: TODAY)
    with TestClient(app, base_url=f"https://{HOST}") as c:
        yield c


def test_page_is_open_data_needs_the_key(phone_client):
    r = phone_client.get("/")
    assert r.status_code == 200 and "phone" in r.text and "default-src 'self'" in r.headers["content-security-policy"]
    assert phone_client.get("/sw.js").status_code == 200
    assert phone_client.get("/nothing.js").status_code == 404
    assert phone_client.get("/api/status").status_code == 401
    assert phone_client.get("/api/status", headers={"X-Hub-Token": "wrong-key-0000000000"}).status_code == 401
    assert phone_client.get("/api/status", headers=AUTH).status_code == 200


def test_only_known_hosts(phone_client):
    for host, status in [("192.168.1.20:47650", 200), ("127.0.0.1:47650", 200), (HOST, 200), ("evil.example", 421),
                         ("evil.ts.net.example", 421)]:
        assert phone_client.get("/api/status", headers={**AUTH, "Host": host}).status_code == status, host


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/export.csv"), ("DELETE", "/api/habits/1"), ("POST", "/api/habits"), ("POST", "/api/import"),
    ("POST", "/api/demo"), ("GET", "/api/entries"), ("PATCH", "/api/entries/1"),
])
def test_phone_cannot_manage(phone_client, method, path):
    assert phone_client.request(method, path, headers=AUTH).status_code == 404


def test_resending_logs_once(phone_client, store):
    water = make(store, name="Water", kind="count", unit="glasses", target=8)
    body = {"habit_id": water["id"], "value": 2, "client_id": "a" * 32}
    first = phone_client.post("/api/entries", json=body, headers=AUTH)
    again = phone_client.post("/api/entries", json=body, headers=AUTH)
    assert first.json()["day_value"] == 2 and again.json() == {"duplicate": True}
    quick = {"text": "3 water", "client_id": "b" * 32}
    for _ in range(2):
        assert phone_client.post("/api/quick", json=quick, headers=AUTH).status_code == 200
    assert phone_client.get("/api/today", headers=AUTH).json()["habits"][0]["day_value"] == 5


def test_a_refused_write_can_be_sent_again(phone_client, store):
    water = make(store, name="Water", kind="count", unit="glasses", target=8)
    body = {"habit_id": water["id"], "value": 2, "date": "2026-12-04", "client_id": "c" * 32}
    assert phone_client.post("/api/entries", json=body, headers=AUTH).status_code == 422  # tomorrow
    assert store.one("SELECT COUNT(*) AS n FROM client_ops")["n"] == 0


def test_resending_a_routine_logs_once(phone_client, store):
    from momentum.habits import create_routine

    water = make(store, name="Water", kind="count", unit="glasses", target=8)
    r = create_routine(store, {"name": "Morning", "items": [{"habit_id": water["id"], "value": "1"}]})
    for _ in range(2):
        assert phone_client.post(f"/api/routines/{r['id']}/log", json={"client_id": "d" * 32}, headers=AUTH).status_code == 200
    assert len(store.entries_for(water["id"])) == 1


def test_key_is_kept_until_replaced():
    key = phone.load_key()
    assert len(key) >= 32 and phone.load_key() == key
    assert phone.load_key(new=True) != key
    phone.key_file().write_text("not json", encoding="utf-8")
    assert len(phone.load_key()) >= 32


class FakeRegistry:
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = 1, 2, 3

    def __init__(self):
        self.values = {}

    def OpenKey(self, *_a):
        from contextlib import nullcontext

        return nullcontext(self)

    def SetValueEx(self, _k, name, _r, _t, value):
        self.values[name] = value

    def DeleteValue(self, _k, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


def test_autostart_on_and_off():
    reg = FakeRegistry()
    phone.set_autostart(True, 5000, reg=reg)
    assert reg.values[phone.AUTOSTART_NAME].endswith("-m momentum.phone --port 5000")
    phone.set_autostart(False, reg=reg)
    phone.set_autostart(False, reg=reg)
    assert reg.values == {}


def test_link_without_tailscale(capsys, monkeypatch):
    monkeypatch.setattr(phone, "tailscale_url", lambda: None)
    phone.main(["link"])
    out = capsys.readouterr().out
    assert "tailscale serve --bg 47650" in out and phone.load_key() in out


def test_link_shows_a_code(capsys, monkeypatch):
    monkeypatch.setattr(phone, "tailscale_url", lambda: f"https://{HOST}")
    phone.main(["link"])
    out = capsys.readouterr().out
    assert f"https://{HOST}" in out and len(out.splitlines()) > 20
