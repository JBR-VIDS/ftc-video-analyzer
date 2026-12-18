"""Replay a recorded match video to a running analyzer as if it were being filmed live.

    python tools/simulate_live.py MATCH_ID path/to/video.mp4 [--server http://127.0.0.1:8000] [--speed 1.0]

Sends one JPEG per second of video, in real time (--speed 4 = four times faster). Prints what the analyzer saw.
This is how the live path is tested without a phone."""
import argparse
import time
import urllib.request

import cv2


def post(url: str, data: bytes = b"") -> bytes:
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "image/jpeg"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("match_id", type=int)
    ap.add_argument("video")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--max-seconds", type=float, default=0)
    a = ap.parse_args()
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    every, i, t0 = int(round(fps)), 0, time.time()
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            t = i / fps
            if a.max_seconds and t > a.max_seconds:
                break
            wait = t0 + t / a.speed - time.time()
            if wait > 0:
                time.sleep(wait)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            out = post(f"{a.server}/api/live/{a.match_id}/frame?t={t:.2f}", buf.tobytes())
            print(f"t={t:5.0f}s  {out.decode()[:160]}", flush=True)
        i += 1
    print(post(f"{a.server}/api/live/{a.match_id}/finish").decode())


if __name__ == "__main__":
    main()
