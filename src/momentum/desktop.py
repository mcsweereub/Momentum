"""`momentum-gui`: the standalone Windows app. Starts the API, then opens a native window on it
(the hub does the same for every app it hosts)."""

from __future__ import annotations

import argparse
import os
import secrets
import threading
import time

import httpx
import uvicorn

from .hubcontract import preferred_port
from .settings import default_static_dir

GUI_PORT = 47619  # next to TheInformantGUI 47615, Dealer 47616, Finigan 47617 (47618 = Finigan's Monzo login)


def _wait_healthy(base: str, timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError(f"API did not become healthy at {base}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Momentum desktop app")
    ap.add_argument("--dev", metavar="URL", help="load the UI from a dev server (e.g. http://localhost:5173)")
    ap.add_argument("--debug", action="store_true", help="enable the webview dev tools")
    args = ap.parse_args()

    if not args.dev and not (default_static_dir() / "index.html").is_file():
        raise SystemExit("The UI hasn't been built: run `npm install && npm run build` in ui/ "
                         "(or pass --dev http://localhost:5173 with `npm run dev` running).")

    from .api.serve import build

    # A stable port keeps the UI on the same origin between launches (its browser storage survives).
    port = preferred_port(int(os.environ.get("MOMENTUM_GUI_PORT") or GUI_PORT))
    token = secrets.token_urlsafe(24)
    app = build(token=token, origins=[args.dev.rstrip("/")] if args.dev else [])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    _wait_healthy(base)

    import webview

    # The token travels in the fragment: never sent to a server, read once by the UI.
    url = f"{args.dev or base}/#api={base}&token={token}"
    webview.create_window("Momentum", url, width=1300, height=880, min_size=(900, 620))
    webview.start(debug=args.debug)
    server.should_exit = True
    thread.join(timeout=5)
    os._exit(0)


if __name__ == "__main__":
    main()
