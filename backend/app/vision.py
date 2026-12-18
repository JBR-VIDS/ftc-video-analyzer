"""Optional cross-check with Claude's vision API.

The scoreboard is read by OCR on this machine (free, instant, deterministic). If the user has saved an Anthropic API
key, a few small crops of the scoreboard (never the whole frame: no people, just the screen) are also sent to Claude
and the two readings are compared. Claude fills in when OCR read nothing, and disagreements become warnings.
Uses plain HTTPS so the packaged app doesn't need an SDK."""
import base64
import json
import re
import urllib.error
import urllib.request
from typing import Callable, Optional

from . import settings

MODEL = "claude-haiku-5-5"
URL = "https://api.anthropic.com/v1/messages"
PROMPT = ("This is a cropped photo of an FTC robotics field scoreboard screen. Read it. Reply with ONLY a JSON object: "
          '{"clock": "M:SS or null", "red": integer or null, "blue": integer or null}. '
          "red is the score on the orange/red box, blue is the score on the cyan/blue box. Use null if unreadable. Never guess.")


def available() -> bool:
    return bool(settings.load().get("anthropic_key"))


def _post(body: dict, key: str) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def parse_reply(text: str) -> Optional[dict]:
    m = re.search(r"\{.*?\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    out = {}
    for k in ("red", "blue"):
        v = d.get(k)
        out[k] = int(v) if isinstance(v, (int, float)) and 0 <= v <= 400 else None
    c = d.get("clock")
    mm = re.fullmatch(r"(\d):([0-5]\d)", c.strip()) if isinstance(c, str) else None
    out["clock"] = int(mm.group(1)) * 60 + int(mm.group(2)) if mm else None
    return out


def read_scoreboard(jpeg: bytes, post: Optional[Callable] = None) -> Optional[dict]:
    """One cropped scoreboard image -> {clock, red, blue} (None fields if unreadable). None if no key or the call failed."""
    key = settings.load().get("anthropic_key")
    if not key:
        return None
    body = {"model": MODEL, "max_tokens": 80, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}},
        {"type": "text", "text": PROMPT}]}]}
    try:
        reply = (post or _post)(body, key)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    text = "".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")
    return parse_reply(text)


def crop_scoreboard(frame, clock_box) -> bytes:
    """JPEG of just the scoreboard: the clock and the bar under it."""
    import cv2

    h, w = frame.shape[:2]
    x0, y0, x1, y1 = clock_box
    cw = x1 - x0
    box = (max(0, int(x0 - 0.7 * cw)), max(0, int(y0 - 0.4 * cw)), min(w, int(x1 + 0.7 * cw)), min(h, int(y1 + 0.75 * cw)))
    crop = frame[box[1]:box[3], box[0]:box[2]]
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return buf.tobytes() if ok else b""


def verify(video_path: str, clock_box, times: list[float], ocr: dict, read=read_scoreboard) -> list[dict]:
    """Ask Claude about the scoreboard at the given video times. ocr = {t: (red, blue)} readings to compare with."""
    import cv2

    out = []
    cap = cv2.VideoCapture(str(video_path))
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        got = read(crop_scoreboard(frame, clock_box))
        if got is None:
            return out  # no key / network down: stop quietly
        mine = ocr.get(t) or (None, None)
        out.append({"t": round(t, 1), "claude": got, "ocr": {"red": mine[0], "blue": mine[1]},
                    "agree": mine == (got["red"], got["blue"])})
    cap.release()
    return out
