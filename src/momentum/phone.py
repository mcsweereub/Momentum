"""`momentum-phone`: serve the phone web app and the few API calls it needs.

The server listens on 127.0.0.1 and is meant to be published to the phone with Tailscale
(`tailscale serve --bg 47650`): private to your own devices, real HTTPS, nothing opened on the
network. `--lan` listens on the home network instead (plain HTTP; for a quick try).

It differs from `momentum-api` (the hub's backend) in three ways: the key is permanent, so the
phone stays signed in; only the routes in ROUTES exist, so a lost phone can't delete habits or
export history; and it also accepts the laptop's Tailscale or LAN name as Host.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from . import settings
from .api.app import create_app
from .hubcontract import LOOPBACK_HOSTS, MIN_TOKEN_LENGTH, SecurityHeaders
from .store import Store

PORT = 47650
AUTOSTART_NAME = "Momentum phone"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# Everything the phone app calls. Anything else under /api is a 404 here.
ROUTES = [
    ("GET", r"/health"),
    ("GET", r"/api/(status|today|progress|review|routines)"),
    ("POST", r"/api/(entries|quick)"),
    ("POST", r"/api/routines/\d+/log"),
    ("DELETE", r"/api/entries/\d+"),
]


# -- the key -----------------------------------------------------------------------------------
def key_file() -> Path:
    return settings.data_dir() / "phone.json"


def load_key(*, new: bool = False) -> str:
    """The phone's key: made once, kept in the data folder."""
    path = key_file()
    if not new:
        try:
            key = json.loads(path.read_text(encoding="utf-8"))["key"]
            if isinstance(key, str) and len(key) >= MIN_TOKEN_LENGTH:
                return key
        except (OSError, ValueError, KeyError, TypeError):
            pass
    key = secrets.token_urlsafe(24)
    path.write_text(json.dumps({"key": key}), encoding="utf-8")
    return key


# -- the server --------------------------------------------------------------------------------
def _host_allowed(host: str, extra: set[str]) -> bool:
    name = host.rsplit(":", 1)[0].lower()
    return name in LOOPBACK_HOSTS or name.endswith(".ts.net") or name in extra


def create_phone_app(store: Store, *, key: str, static_dir: Path, hosts: set[str] | None = None, today=None):
    """`hosts`: names besides loopback and *.ts.net that may be used to reach us (the LAN address)."""
    api = create_app(store, token=key, today=today)
    pages = SecurityHeaders(StaticFiles(directory=static_dir, html=True))
    extra = {h.lower() for h in hosts or ()}

    async def app(scope, receive, send):
        if scope["type"] != "http":  # lifespan (closes the store); websockets are refused inside
            await api(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        if not _host_allowed(headers.get(b"host", b"").decode("latin-1"), extra):
            await _plain(send, 421, b"host not allowed")
            return
        path, method = scope.get("path", ""), scope.get("method", "")
        if path == "/health" or path.startswith("/api/"):
            if not any(method == m and re.fullmatch(rx, path) for m, rx in ROUTES):
                await _plain(send, 404, b"not available from the phone")
                return
            # The host was checked above; the API's own guard (loopback only) then checks the key.
            rest = [(k, v) for k, v in scope["headers"] if k != b"host"]
            await api({**scope, "headers": [*rest, (b"host", b"127.0.0.1")]}, receive, send)
        elif method in ("GET", "HEAD"):
            try:
                await pages(scope, receive, send)
            except Exception as e:  # StaticFiles raises for a missing file when used bare
                if getattr(e, "status_code", None) != 404:
                    raise
                await _plain(send, 404, b"not found")
        else:
            await _plain(send, 405, b"method not allowed")

    return app


async def _plain(send, status: int, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": body})


# -- addresses ---------------------------------------------------------------------------------
def lan_ip() -> str:
    """This computer's address on the home network (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
        except OSError as e:
            raise SystemExit("Not connected to a network, so there is no home-network address.") from e
        return s.getsockname()[0]


def tailscale_url() -> str | None:
    """https://<this-laptop>.<tailnet>.ts.net if Tailscale is installed and signed in."""
    exe = shutil.which("tailscale") or str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe")
    try:
        out = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=5, check=True).stdout
        name = json.loads(out)["Self"]["DNSName"].rstrip(".")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return f"https://{name}" if name.endswith(".ts.net") else None


def show_link(url: str | None, key: str, port: int) -> None:
    if not url:
        print(f"Tailscale isn't set up (or not found). Once it is, run:\n  tailscale serve --bg {port}\n"
              f"then:  uv run momentum-phone link\n\nKey: {key}")
        return
    link = f"{url}/#key={key}"
    print(f"\nOn your phone, open the camera and point it at this code, or type the address.\n\n  Address: {url}\n  Key:     {key}\n")
    import segno

    qr = segno.make(link, error="m")
    try:
        qr.terminal(compact=True)
    except UnicodeEncodeError:
        qr.terminal()
    print("Keep the code and key to yourself: they let a device read and log your habits.")


# -- start with Windows ------------------------------------------------------------------------
def autostart_command(port: int) -> str:
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return f'"{windowless if windowless.is_file() else exe}" -m momentum.phone --port {port}'


def set_autostart(on: bool, port: int = PORT, reg=None) -> None:
    """Add or remove the per-user "run at sign-in" entry. `reg` is winreg (tests pass a fake)."""
    if reg is None:
        if sys.platform != "win32":
            raise SystemExit("Autostart is only supported on Windows.")
        import winreg as reg
    with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as k:
        if on:
            reg.SetValueEx(k, AUTOSTART_NAME, 0, reg.REG_SZ, autostart_command(port))
        else:
            try:
                reg.DeleteValue(k, AUTOSTART_NAME)
            except FileNotFoundError:
                pass


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="momentum-phone", description="Momentum on your phone.")
    ap.add_argument("action", nargs="?", default="run", choices=["run", "link", "new-key", "autostart"],
                    help="run (default): serve the phone app. link: show the address, key and QR code. "
                         "new-key: sign every phone out. autostart: start with Windows (on/off).")
    ap.add_argument("state", nargs="?", choices=["on", "off"], help="for autostart")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--lan", action="store_true", help="listen on the home network over plain HTTP (no Tailscale needed)")
    ap.add_argument("--db", type=Path, help="SQLite file (default: .momentum_data/momentum.sqlite3)")
    args = ap.parse_args(argv)

    if args.action == "autostart":
        if not args.state:
            ap.error("autostart needs on or off")
        if args.lan:
            ap.error("autostart works with Tailscale only, not --lan")
        set_autostart(args.state == "on", args.port)
        print("Momentum will start with Windows (from your next sign-in)." if args.state == "on"
              else "Momentum no longer starts with Windows.")
        return
    if args.state:
        ap.error("on/off only goes with autostart")

    if sys.stdout is None:  # started with pythonw (autostart): no console to write to
        sys.stdout = sys.stderr = open(settings.data_dir() / "phone.log", "w", encoding="utf-8", buffering=1)  # noqa: SIM115

    key = load_key(new=args.action == "new-key")
    ip = lan_ip() if args.lan else None
    url = f"http://{ip}:{args.port}" if ip else tailscale_url()
    if args.action == "new-key":
        print("New key made. Restart momentum-phone if it's running, then connect your phone again.")
    if args.action != "run":
        show_link(url, key, args.port)
        return

    static = settings.default_phone_dir()
    if not (static / "index.html").is_file():
        raise SystemExit("The phone app hasn't been built: run `npm install && npm run build` in ui/.")
    app = create_phone_app(Store(args.db or settings.default_db_path()), key=key, static_dir=static, hosts={ip} if ip else None)
    if ip:
        print("Home-network mode: traffic (including the key) is not encrypted. Use it only on a network you trust.")
    show_link(url, key, args.port)
    print(f"\nServing on {ip or '127.0.0.1'}:{args.port}. Ctrl+C to stop.", flush=True)
    uvicorn.run(app, host=ip or "127.0.0.1", port=args.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
