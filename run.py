"""
Point d'entrée de Drone Mission Planner : serveur FastAPI local (thread) + fenêtre native PyWebView (WebView2).

    python run.py            # application desktop
    python run.py --browser  # mode développement dans le navigateur par défaut
"""
from __future__ import annotations

import argparse
import logging
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from backend.app import create_app
from backend.config import APP_NAME, APP_SLUG, APP_VERSION, HOST

STARTUP_TIMEOUT_S = 10.0
WINDOW_SIZE = (1366, 768)  # taille de restauration ; la fenêtre s'ouvre maximisée
WINDOW_MIN_SIZE = (1024, 640)
WINDOW_BG = "#FAF8F5"  # même blanc cassé que l'interface : pas de flash sombre au démarrage
log = logging.getLogger(APP_NAME)


def ensure_streams() -> None:
    """En .exe fenêtré, stdout/stderr valent None : on les redirige vers un journal."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME
    log_dir.mkdir(parents=True, exist_ok=True)
    stream = open(log_dir / f"{APP_SLUG}.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - vit avec le process
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def start_server(token: str, port: int) -> uvicorn.Server:
    hosts = {f"{HOST}:{port}", f"localhost:{port}"}
    app = create_app(token=token, allowed_hosts=hosts)
    config = uvicorn.Config(app, host=HOST, port=port, log_level="warning", access_log=False, log_config=None)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, name="api-server", daemon=True).start()
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("Le serveur local n'a pas démarré")
        time.sleep(0.05)
    return server


class DesktopApi:
    """Pont JS → Python exposé par PyWebView (dialogue natif d'enregistrement)."""

    def __init__(self) -> None:
        self._window = None  # attribut privé : non exposé au JavaScript

    def bind(self, window) -> None:
        self._window = window

    def save_file(self, filename: str, content: str) -> dict:
        import webview

        safe_name = Path(str(filename)).name or "mission.txt"
        dialog = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        try:
            result = self._window.create_file_dialog(dialog, save_filename=safe_name)
        except Exception as exc:  # noqa: BLE001 - erreur GUI renvoyée proprement au JS
            log.exception("Dialogue d'enregistrement impossible")
            return {"saved": False, "error": str(exc)}
        if not result:
            return {"saved": False}
        target = Path(result if isinstance(result, str) else result[0])
        try:
            target.write_text(str(content), encoding="utf-8")
        except OSError as exc:
            return {"saved": False, "error": f"Écriture impossible : {exc}"}
        return {"saved": True, "path": str(target)}


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} {APP_VERSION}")
    parser.add_argument("--browser", action="store_true", help="ouvrir dans le navigateur (développement)")
    parser.add_argument("--debug", action="store_true", help="outils de développement WebView")
    args = parser.parse_args()
    ensure_streams()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    token = secrets.token_urlsafe(24)
    port = free_port()
    server = start_server(token, port)
    url = f"http://{HOST}:{port}/?token={token}"

    if args.browser:
        webbrowser.open(url)
        log.info("Interface : %s (Ctrl+C pour quitter)", url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    else:
        import webview

        api = DesktopApi()
        window = webview.create_window(
            APP_NAME,
            url,
            js_api=api,
            width=WINDOW_SIZE[0],
            height=WINDOW_SIZE[1],
            min_size=WINDOW_MIN_SIZE,
            maximized=True,  # jamais plus grande que l'écran : le panneau droit reste visible
            background_color=WINDOW_BG,
        )
        api.bind(window)
        webview.start(debug=args.debug)

    server.should_exit = True
    return 0


if __name__ == "__main__":
    sys.exit(main())
