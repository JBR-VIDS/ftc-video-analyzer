"""Desktop app: starts the analysis server and shows the dashboard in a native window.

Run from source:   python desktop/launcher.py
Packaged build:    see desktop/README section in the main README (PyInstaller).
Options:           --no-window   run the server only and open your normal browser instead
                   --port 8765   preferred port (the next free one is used if it's taken)
"""
import argparse
import logging
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "FTC Video Analyzer"
APP_VERSION = "0.2.0"
FROZEN = getattr(sys, "frozen", False)

# A windowed app on Windows has no console, so sys.stdout/stderr are None and anything
# that prints (uvicorn, logging) would crash. Send that output nowhere; app.log keeps the log.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")


def resource_root() -> Path:
    """Where the bundled files live: the PyInstaller bundle, or the repo when run from source."""
    if FROZEN:
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Videos and the database go in the normal per-user app-data folder, not inside the app."""
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    return base / APP_NAME


def configure_paths() -> Path:
    root = resource_root()
    if FROZEN:
        os.environ.setdefault("FTC_SEASONS_DIR", str(root / "seasons"))
        os.environ.setdefault("FTC_DIST_DIR", str(root / "frontend_dist"))
        os.environ.setdefault("FTC_DATA_DIR", str(user_data_dir()))
    else:
        sys.path.insert(0, str(root / "backend"))
        os.environ.setdefault("FTC_DIST_DIR", str(root / "frontend" / "dist"))
        # From source, keep using backend/data so it matches `uvicorn` runs.
    return Path(os.environ.get("FTC_DATA_DIR", root / "backend" / "data"))


def free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port found")


def wait_until_up(url: str, timeout: float = 20) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1) as r:
                if r.status == 200:
                    return True
        except OSError:
            time.sleep(0.2)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--no-window", action="store_true", help="use your web browser instead of an app window")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    data_dir = configure_paths()
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(data_dir / "app.log"), logging.StreamHandler()],
    )
    log = logging.getLogger("launcher")

    if not Path(os.environ["FTC_DIST_DIR"]).exists():
        log.error("Frontend not built. Run `npm run build` in the frontend folder first.")
        sys.exit(1)

    import uvicorn
    from app.main import app  # imported after paths are configured

    port = free_port(args.port)
    # 0.0.0.0 = listen on the local network too, so the phone recorder can upload.
    # The network guard in app/main.py only lets other devices reach the phone routes.
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_config=None, log_level="info")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    url = f"http://127.0.0.1:{port}"
    if not wait_until_up(url):
        log.error("Server did not start. See %s", data_dir / "app.log")
        sys.exit(1)
    log.info("%s %s running at %s (data in %s)", APP_NAME, APP_VERSION, url, data_dir)

    if not args.no_window:
        try:
            import webview

            webview.create_window(f"{APP_NAME} {APP_VERSION}", url, width=1440, height=920, min_size=(1000, 680))
            webview.start()  # blocks until the window is closed
            server.should_exit = True
            thread.join(timeout=5)
            return
        except Exception as exc:  # no GUI toolkit available, etc.
            log.warning("Couldn't open an app window (%s); using your browser instead.", exc)

    webbrowser.open(url)
    print(f"\n{APP_NAME} is running at {url}\nPress Ctrl+C to stop.\n")
    try:
        while thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
