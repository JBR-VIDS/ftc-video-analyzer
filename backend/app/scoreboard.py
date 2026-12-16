"""Read the FTC Live score overlay in livestream recordings (YouTube, Twitch, screen recordings).

The official stream shows both alliance scores and the match clock. Reading them every half
second gives the exact moment each alliance's score changes, with no AI training needed.
This only works on livestream footage (phone video has no overlay), and it tells you the
ALLIANCE scored, not which robot. So it creates unconfirmed tags with a note, and a person
confirms the ones that were the robot being analysed.

Needs Tesseract OCR installed (free): https://github.com/UB-Mannheim/tesseract/wiki on Windows,
`brew install tesseract` on Mac, `apt install tesseract-ocr` on Linux.
"""
import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from .db import get_session
from .models import Match, MatchAction

router = APIRouter(prefix="/api")

# Standard FTC Live overlay, measured on a 1320x740 recording; scaled to the actual video size.
REF_W, REF_H = 1320, 740
BOXES = {"red": (465, 660, 555, 725), "clock": (590, 640, 725, 712), "blue": (765, 660, 845, 725)}
MIN_READ_RATE = 0.6
WINDOWS_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def tesseract_path():
    found = shutil.which("tesseract")
    if found:
        return found
    return str(WINDOWS_TESSERACT) if WINDOWS_TESSERACT.exists() else None


def _ocr(exe, img, whitelist):
    import cv2

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "crop.png"
        cv2.imwrite(str(f), img)
        out = subprocess.run([exe, str(f), "-", "--psm", "7", "-c", f"tessedit_char_whitelist={whitelist}"],
                             capture_output=True, text=True, timeout=20)
    return out.stdout.strip()


def _read_box(exe, frame, name, sx, sy) -> str:
    import cv2

    x0, y0, x1, y1 = BOXES[name]
    crop = frame[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx)]
    g = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    if name == "clock":  # dark digits on white
        variants = [cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]]
    else:  # white digits on red/blue -> black on white; two thresholds, first readable wins
        variants = [cv2.threshold(g, 200, 255, cv2.THRESH_BINARY_INV)[1],
                    cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]]
    text = ""
    for b in variants:
        b = cv2.copyMakeBorder(b, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        text = _ocr(exe, b, "0123456789:" if name == "clock" else "0123456789")
        if re.fullmatch(r"\d:\d\d" if name == "clock" else r"\d{1,3}", text):
            break
    return text


def looks_like_livestream(video_path: str, samples: int = 6) -> bool:
    """Cheap check (a few frames) for the standard score overlay, so phone footage isn't OCR'd for minutes."""
    import cv2

    exe = tesseract_path()
    if not exe:
        return False
    cap = cv2.VideoCapture(str(video_path))
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    sx, sy = cap.get(cv2.CAP_PROP_FRAME_WIDTH) / REF_W, cap.get(cv2.CAP_PROP_FRAME_HEIGHT) / REF_H
    good = 0
    for k in range(samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 1) / (samples + 1)))
        ok, frame = cap.read()
        if ok and all(re.fullmatch(r"\d{1,3}", _read_box(exe, frame, side, sx, sy) or "") for side in ("red", "blue")):
            good += 1
    cap.release()
    return good >= samples * 0.6


def read_overlay(video_path: str, samples_per_second: float = 2.0) -> list[dict]:
    """Returns one row per sample: {t, red, blue, clock} as raw OCR text."""
    import cv2

    exe = tesseract_path()
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    sx, sy = cap.get(cv2.CAP_PROP_FRAME_WIDTH) / REF_W, cap.get(cv2.CAP_PROP_FRAME_HEIGHT) / REF_H
    every = max(1, int(round(fps / samples_per_second)))
    rows, i = [], 0
    while cap.grab():
        if i % every == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            row = {"t": round(i / fps, 2)}
            for name in BOXES:
                row[name] = _read_box(exe, frame, name, sx, sy)
            rows.append(row)
        i += 1
    cap.release()
    return rows


def score_changes(rows: list[dict], side: str) -> tuple[list[dict], float]:
    """Score changes for one alliance after smoothing out OCR flicker. Returns (changes, read rate)."""
    raw = [int(r[side]) if re.fullmatch(r"\d{1,3}", r[side] or "") else None for r in rows]
    rate = sum(v is not None for v in raw) / len(raw) if raw else 0.0
    smooth, last = [], None
    for k in range(len(raw)):
        window = [v for v in raw[max(0, k - 2):k + 3] if v is not None]
        v = Counter(window).most_common(1)[0][0] if window else last
        smooth.append(v)
        last = v
    changes, prev = [], None
    for r, v in zip(rows, smooth):
        if v is not None and prev is not None and v != prev:
            clock = r["clock"] if re.fullmatch(r"\d:\d\d", r["clock"] or "") else None
            changes.append({"t": r["t"], "from": prev, "to": v, "delta": v - prev, "clock": clock})
        if v is not None:
            prev = v
    return changes, rate


@router.post("/matches/{match_id}/read-scoreboard")
def read_scoreboard(match_id: int, session: Session = Depends(get_session)):
    match = session.get(Match, match_id)
    if not match:
        raise HTTPException(404, "Match not found")
    if not match.video_path or not Path(match.video_path).exists():
        raise HTTPException(409, "Upload the match video first.")
    if not tesseract_path():
        raise HTTPException(503, "Reading the scoreboard needs Tesseract OCR (free). Windows: install it from "
                                 "github.com/UB-Mannheim/tesseract/wiki, then restart the app.")
    try:
        import cv2  # noqa: F401
    except ImportError as exc:
        raise HTTPException(503, "OpenCV isn't installed: pip install -r backend/requirements.txt") from exc

    rows = read_overlay(match.video_path)
    result = {}
    for side in ("red", "blue"):
        changes, rate = score_changes(rows, side)
        result[side] = {"changes": changes, "read_rate": round(rate, 2)}
    mine = result[match.alliance]
    if mine["read_rate"] < MIN_READ_RATE:
        raise HTTPException(422, f"Couldn't read the {match.alliance} score in this video "
                                 f"(read {mine['read_rate']:.0%} of the time). It only works on recordings of the "
                                 "official livestream with the standard score overlay.")

    # Replace earlier unconfirmed scoreboard tags; keep anything a person confirmed.
    for a in session.exec(select(MatchAction).where(
            MatchAction.match_id == match_id, MatchAction.source == "scoreboard",
            MatchAction.confirmed == False)):  # noqa: E712
        session.delete(a)
    confirmed_times = [a.video_time for a in session.exec(select(MatchAction).where(
        MatchAction.match_id == match_id, MatchAction.source == "scoreboard"))]
    created = 0
    for c in mine["changes"]:
        if c["delta"] <= 0 or any(abs(t - c["t"]) < 0.6 for t in confirmed_times):
            continue  # score corrections/penalty adjustments aren't scoring actions
        note = f"{match.alliance.title()} alliance {c['from']} -> {c['to']} (+{c['delta']})"
        if c["clock"]:
            note += f" at {c['clock']}"
        session.add(MatchAction(match_id=match_id, event_type="score", video_time=c["t"], source="scoreboard",
                                confirmed=False, note=note + ". Was it this robot?"))
        created += 1
    session.commit()
    return {"created": created, "alliance": match.alliance, **result,
            "samples": len(rows), "note": "Alliance-level: confirm only the scores this robot made."}
