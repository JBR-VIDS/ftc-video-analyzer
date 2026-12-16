"""Desktop app: starts the analysis server and shows the dashboard in a native window.

Run from source:   python desktop/launcher.py
Packaged build:    see desktop/README section in the main README (PyInstaller).
Options:           --no-window   run the server only and open your normal browser instead
                   --port 8765   preferred port (the next free one is used if it's taken)
                   --selftest    check that everything the app needs works inside this build, then exit
                                 (used by the build pipeline, and handy if something seems broken)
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
APP_VERSION = "0.4.0"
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


def selftest(out_path: str) -> int:
    """Exercise what the packaged app depends on: server, ffmpeg, the clock reader (OCR), OpenCV video I/O,
    the analysis code. Writes {check: "ok" | error} as JSON. Returns the exit code (0 = all fine)."""
    import json
    import tempfile

    os.environ["FTC_DATA_DIR"] = tempfile.mkdtemp(prefix="ftc-selftest-")  # never touch the real data
    os.environ["FTC_NO_WORKER"] = "1"
    results: dict = {"version": APP_VERSION, "frozen": FROZEN}

    def check(name, fn):
        try:
            fn()
            results[name] = "ok"
        except Exception as exc:  # report, keep going
            results[name] = f"FAILED: {type(exc).__name__}: {exc}"

    configure_paths()
    work = Path(tempfile.mkdtemp(prefix="ftc-selftest-files-"))

    def server():
        import uvicorn
        from app.main import app

        port = free_port(8765)
        srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, log_level="warning"))
        threading.Thread(target=srv.run, daemon=True).start()
        url = f"http://127.0.0.1:{port}"
        assert wait_until_up(url), "server did not start"
        for path in ("/", "/api/settings", "/api/season/overview"):
            with urllib.request.urlopen(url + path, timeout=10) as r:
                assert r.status == 200, f"{path} -> {r.status}"
        srv.should_exit = True

    def ffmpeg():
        import subprocess

        from app import media

        exe = media.ffmpeg_path()
        assert exe, "no ffmpeg found"
        out = subprocess.run([exe, "-version"], capture_output=True, timeout=30)
        assert out.returncode == 0, "ffmpeg won't run"

    def video_and_analysis():
        import cv2
        import numpy as np

        from app import media, motion

        path = str(work / "t.mp4")
        wr = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 15, (320, 180))
        assert wr.isOpened(), "OpenCV can't write video"
        for i in range(90):
            f = np.full((180, 320, 3), 90, np.uint8)
            cv2.rectangle(f, (10 + i * 2, 60), (50 + i * 2, 100), (30, 30, 230), -1)
            wr.write(f)
        wr.release()
        assert media.probe(path)["fps"] > 0
        assert motion.analyze_motion(path, 0.0, 6.0)["samples"] > 5

    def ocr():
        import cv2
        import numpy as np

        from app import clock

        img = np.full((140, 320, 3), 255, np.uint8)
        cv2.putText(img, "2:30", (20, 105), cv2.FONT_HERSHEY_SIMPLEX, 3.2, (20, 20, 20), 8)
        found, _ = clock._engine()(cv2.copyMakeBorder(img, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
        texts = [t for _, t, _ in (found or [])]
        assert any(clock.parse_clock(t) == 150 for t in texts), f"OCR read {texts}, expected 2:30"

    def onnx():
        import onnxruntime

        assert "CPUExecutionProvider" in onnxruntime.get_available_providers()

    def season():
        from app.seasons import load_seasons

        assert load_seasons()

    for name, fn in [("seasons", season), ("onnxruntime", onnx), ("ffmpeg", ffmpeg), ("video+analysis", video_and_analysis),
                     ("clock OCR", ocr), ("server+web UI", server)]:
        check(name, fn)
    Path(out_path).write_text(json.dumps(results, indent=2))
    return 0 if all(v == "ok" for k, v in results.items() if k not in ("version", "frozen")) else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--no-window", action="store_true", help="use your web browser instead of an app window")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--selftest", action="store_true", help="check this build works, write the result, and exit")
    parser.add_argument("--selftest-out", default="selftest.json")
    args = parser.parse_args()
    if args.selftest:
        sys.exit(selftest(args.selftest_out))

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
