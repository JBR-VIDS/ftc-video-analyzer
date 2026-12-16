"""Video plumbing: find ffmpeg, read basic facts about a video, pull out the audio.

ffmpeg comes from the `imageio-ffmpeg` package (a pip-installed binary, so the Windows app
needs nothing extra from the user). If that's missing, a system ffmpeg is used.
"""
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

AUDIO_RATE = 16000


@lru_cache
def ffmpeg_path() -> Optional[str]:
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:  # package missing, or its binary wasn't bundled
        pass
    return shutil.which("ffmpeg")


def probe(video_path: str) -> dict:
    """Frame size, fps and duration, as OpenCV sees them. Raises ValueError if it can't decode."""
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    try:
        if not cap.isOpened():
            raise ValueError("The video can't be opened.")
        fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
        ok, frame = cap.read()
        if not ok:
            raise ValueError("The video has no readable frames.")
        h, w = frame.shape[:2]
    finally:
        cap.release()
    if fps <= 0 or fps > 240:
        fps = 30.0
    return {"width": w, "height": h, "fps": round(fps, 3), "duration": round(frames / fps, 2)}


def extract_audio(video_path: str) -> Optional["numpy.ndarray"]:  # noqa: F821
    """Mono 16 kHz audio as float32 in -1..1, or None if the video has no audio / no ffmpeg."""
    import numpy as np

    exe = ffmpeg_path()
    if not exe:
        return None
    cmd = [exe, "-v", "error", "-i", str(video_path), "-vn", "-ac", "1", "-ar", str(AUDIO_RATE),
           "-f", "s16le", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0 or len(out.stdout) < AUDIO_RATE * 2:
        return None
    return np.frombuffer(out.stdout, dtype="<i2").astype("float32") / 32768.0


def transcode_to_h264(src: str, dst: str) -> bool:
    """Re-encode to plain H.264 MP4 (for phone formats OpenCV and browsers can't decode)."""
    exe = ffmpeg_path()
    if not exe:
        return False
    cmd = [exe, "-v", "error", "-y", "-i", str(src), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(dst)]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=3600)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and Path(dst).exists() and Path(dst).stat().st_size > 0
