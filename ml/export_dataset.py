"""Step 1: turn tagged matches into training data.

A match is used only if a person marked it "training ready" (every scoring attempt tagged),
the goal is marked, the video exists, and the match start is set. Untagged moments are treated
as "no score here", so a half-tagged match would teach the model wrong answers.

Usage:
  python ml/export_dataset.py                      # uses the app's data folder (backend/data)
  python ml/export_dataset.py --data-dir "C:/Users/you/AppData/Roaming/FTC Video Analyzer"
Writes ml/datasets/<name>/ : one .npz per match goal + index.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from common import ROOT, SYNTHETIC_COMPETITION, use_data_dir


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", help="the app's data folder (default: backend/data)")
    ap.add_argument("--name", default="scores", help="dataset folder name under ml/datasets/")
    args = ap.parse_args()

    data_dir = use_data_dir(args.data_dir)
    from sqlmodel import Session, select

    from app.db import engine, init_db
    from app.models import Competition, Match, MatchAction, Team
    from app.vision import SAMPLE_FPS, SIZE, Roi, read_roi_frames

    init_db()
    out = ROOT / "ml" / "datasets" / args.name
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.npz"):
        old.unlink()

    index, skipped = [], []
    with Session(engine) as session:
        for m in session.exec(select(Match).order_by(Match.id)):
            label = f"match {m.id} ({m.match_label})"
            if not m.training_ready:
                continue
            if not (m.goal_rois and m.video_path and Path(m.video_path).exists() and m.start_offset is not None):
                skipped.append(f"{label}: needs video, goal box and match start")
                continue
            scores = [a.video_time for a in session.exec(select(MatchAction).where(
                MatchAction.match_id == m.id, MatchAction.event_type == "score",
                MatchAction.confirmed == True))]  # noqa: E712
            comp = session.get(Competition, m.competition_id) if m.competition_id else None
            team = session.get(Team, m.team_id)
            for i, r in enumerate(json.loads(m.goal_rois)):
                t0 = time.time()
                frames, times = read_roi_frames(m.video_path, Roi(**r), SAMPLE_FPS, SIZE)
                name = f"match{m.id}_goal{i}.npz"
                np.savez_compressed(out / name, frames=frames, times=times,
                                    scores=np.asarray(scores, np.float32))
                index.append({"file": name, "match_id": m.id, "goal": i, "team": team.number,
                              "match": m.match_label, "competition": comp.name if comp else None,
                              "scores": len(scores), "seconds": round(float(times[-1]), 1),
                              "synthetic": bool(comp and comp.name == SYNTHETIC_COMPETITION)})
                print(f"  {label} goal {i}: {len(frames)} frames, {len(scores)} scores ({time.time() - t0:.1f}s)")

    meta = {"created": time.strftime("%Y-%m-%d %H:%M"), "data_dir": str(data_dir),
            "sample_fps": SAMPLE_FPS, "size": SIZE, "items": index}
    (out / "index.json").write_text(json.dumps(meta, indent=2))
    for s in skipped:
        print("  skipped", s)
    matches = len({i["match_id"] for i in index})
    total = sum(i["scores"] for i in index)
    print(f"\nExported {matches} matches, {total} tagged scores -> {out}")
    if matches < 20 or total < 300:
        print("Heads up: under ~20 matches / ~300 scores, expect a weak model. Keep tagging.")
    if matches < 4:
        sys.exit("Need at least 4 training-ready matches to train and test fairly.")


if __name__ == "__main__":
    main()
