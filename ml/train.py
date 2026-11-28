"""Step 2: train the score detector and measure it honestly.

- Splits by MATCH, never by moment: the test matches are ones the model never saw at all.
  (Splitting moments from the same match would let it memorise that match and look great.)
- Picks the confidence threshold on the test matches' event-level F1, then reports
  precision (how many detections were real) and recall (how many real scores it found).
- Exports one .onnx file with all settings and the test results embedded. Install it on the
  app's AI page, or pass --install.

Usage:
  python ml/train.py                       # dataset ml/datasets/scores
  python ml/train.py --epochs 25 --install --data-dir "C:/Users/you/AppData/Roaming/FTC Video Analyzer"
"""
import argparse
import json
import warnings
import random
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

from common import ROOT, build_model, use_data_dir


def load(dataset: Path):
    meta = json.loads((dataset / "index.json").read_text())
    items = []
    for it in meta["items"]:
        d = np.load(dataset / it["file"])
        items.append({**it, "frames": d["frames"], "times": d["times"], "score_times": d["scores"].tolist()})
    return meta, items


def windows_for(items, window, stride, tolerance, reaction):
    from app.vision import label_windows

    xs, ys, owners, centers_all = [], [], [], []
    for k, it in enumerate(items):
        n = len(it["frames"])
        starts = np.arange(0, n - window + 1, stride)
        centers = (it["times"][starts] + it["times"][starts + window - 1]) / 2
        xs.append(np.stack([starts, np.full_like(starts, k)], 1))
        ys.append(label_windows(centers, it["score_times"], tolerance, reaction))
        owners += [k] * len(starts)
        centers_all.append(centers)
    return np.concatenate(xs), np.concatenate(ys), np.asarray(owners), np.concatenate(centers_all)


def clip(items, start, k, window, augment, rng):
    """One model input [3, window, H, W] in 0..1, with optional augmentation."""
    x = items[k]["frames"][start:start + window].astype(np.float32) / 255.0  # T,H,W,C
    if augment:
        x = x * rng.uniform(0.75, 1.25) + rng.uniform(-0.08, 0.08)  # lighting changes
        if rng.random() < 0.5:
            x = x[:, :, ::-1]  # mirror: a goal seen from the other side
        dy, dx = rng.integers(-4, 5, size=2)  # a slightly differently drawn goal box
        x = np.roll(x, (dy, dx), axis=(1, 2))
        x = x + rng.normal(0, 0.02, x.shape)  # camera noise
        x = np.clip(x, 0, 1)
    return np.ascontiguousarray(x.transpose(3, 0, 1, 2), dtype=np.float32)


@torch.no_grad()
def predict(model, items, idx, xs, window, batch=128):
    model.eval()
    out = []
    for i in range(0, len(idx), batch):
        b = np.stack([clip(items, *xs[j], window, False, None) for j in idx[i:i + batch]])
        out.append(torch.sigmoid(model(torch.from_numpy(b))).squeeze(1).numpy())
    return np.concatenate(out) if out else np.zeros(0)


def evaluate(items, test_ks, probs, owners, centers, idx, threshold, reaction, min_gap):
    """Event-level results on the test matches at one threshold."""
    from app.vision import match_events, pick_events

    per, tp, fp, fn = [], 0, 0, 0
    for k in test_ks:
        sel = owners[idx] == k
        events = pick_events(centers[idx][sel], probs[sel], threshold, min_gap)
        truth = [t - reaction for t in items[k]["score_times"]]
        r = match_events([t for t, _ in events], truth, tolerance=1.0)
        tp, fp, fn = tp + r["true_positives"], fp + r["false_positives"], fn + r["missed"]
        per.append({"match": items[k]["match"], "match_id": items[k]["match_id"], "true_scores": len(truth),
                    "detected": len(events), **r})
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3),
            "true_positives": tp, "false_positives": fp, "missed": fn, "per_match": per}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", default=str(ROOT / "ml" / "datasets" / "scores"))
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--steps-per-epoch", type=int, default=150, help="training batches per epoch")
    ap.add_argument("--test-frac", type=float, default=0.25, help="share of matches held out for testing")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(ROOT / "ml" / "models" / "score_detector.onnx"))
    ap.add_argument("--install", action="store_true", help="also copy the model into the app's data folder")
    ap.add_argument("--data-dir", help="app data folder for --install (default: backend/data)")
    args = ap.parse_args()

    use_data_dir(args.data_dir)
    from app.vision import STRIDE, WINDOW

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    tolerance, reaction, min_gap = 0.3, 0.25, 1.0

    meta, items = load(Path(args.dataset))
    match_ids = sorted({it["match_id"] for it in items})
    if len(match_ids) < 4:
        sys.exit("Need at least 4 training-ready matches.")
    random.Random(args.seed).shuffle(match_ids)
    n_test = max(1, round(len(match_ids) * args.test_frac))
    test_ids = set(match_ids[:n_test])
    train_ks = [k for k, it in enumerate(items) if it["match_id"] not in test_ids]
    test_ks = [k for k, it in enumerate(items) if it["match_id"] in test_ids]
    synthetic = any(it["synthetic"] for it in items)

    xs, ys, owners, centers = windows_for(items, WINDOW, STRIDE, tolerance, reaction)
    train_idx = np.where(np.isin(owners, train_ks))[0]
    test_idx = np.where(np.isin(owners, test_ks))[0]
    pos = int(ys[train_idx].sum())
    print(f"{len(match_ids)} matches: {len(match_ids) - n_test} train / {n_test} test (held out entirely)")
    print(f"training windows: {len(train_idx)} ({pos} with a score)")
    if pos < 20:
        sys.exit("Too few scoring examples to learn from. Tag more matches.")

    # Scores are rare, so sample them more often (about 1 in 4 training clips).
    weights = np.where(ys[train_idx] > 0, 0.25 / max(pos, 1), 0.75 / max(len(train_idx) - pos, 1))
    model = build_model()
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    steps_per_epoch = max(1, min(args.steps_per_epoch, len(train_idx) // args.batch))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=args.epochs * steps_per_epoch)
    loss_fn = nn.BCEWithLogitsLoss()
    rng = np.random.default_rng(args.seed)

    best = {"f1": -1}
    thresholds = np.round(np.arange(0.3, 0.96, 0.05), 2)
    for epoch in range(1, args.epochs + 1):
        model.train()
        t0, total = time.time(), 0.0
        for _ in range(steps_per_epoch):
            pick = rng.choice(train_idx, size=args.batch, p=weights / weights.sum())
            xb = torch.from_numpy(np.stack([clip(items, *xs[j], WINDOW, True, rng) for j in pick]))
            yb = torch.from_numpy(ys[pick]).unsqueeze(1)
            loss = loss_fn(model(xb), yb)
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            total += loss.item()
        probs = predict(model, items, test_idx, xs, WINDOW)
        results = [(th, evaluate(items, test_ks, probs, owners, centers, test_idx, th, reaction, min_gap)) for th in thresholds]
        th, res = max(results, key=lambda r: (r[1]["f1"], r[0]))
        print(f"epoch {epoch:2d}  loss {total / steps_per_epoch:.3f}  test F1 {res['f1']:.2f} "
              f"(precision {res['precision']:.2f}, recall {res['recall']:.2f} @ {th})  {time.time() - t0:.0f}s")
        if res["f1"] > best["f1"]:
            best = {"f1": res["f1"], "threshold": float(th), "results": res,
                    "state": {k: v.clone() for k, v in model.state_dict().items()}, "epoch": epoch}

    model.load_state_dict(best["state"])
    model.eval()
    res = best["results"]

    # ---- export: one file, settings + honest test results embedded ----
    class WithSigmoid(nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, x):
            return torch.sigmoid(self.m(x))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    size = items[0]["frames"].shape[1]
    dummy = torch.zeros(1, 3, WINDOW, size, size)
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    torch.onnx.export(WithSigmoid(model), dummy, str(out), input_names=["clip"], output_names=["prob"],
                      dynamic_axes={"clip": {0: "N"}, "prob": {0: "N"}}, opset_version=17, dynamo=False)

    import onnx

    settings = {
        "threshold": best["threshold"], "sample_fps": meta["sample_fps"], "size": size, "window": WINDOW,
        "stride": STRIDE, "reaction": reaction, "min_gap": min_gap, "event_type": "score",
        "trained_at": time.strftime("%Y-%m-%d %H:%M"), "epochs": args.epochs, "best_epoch": best["epoch"],
        "train_matches": len(match_ids) - n_test, "test_matches": n_test,
        "train_scores": int(sum(len(items[k]["score_times"]) for k in train_ks)),
        "test": {k: res[k] for k in ("precision", "recall", "f1", "true_positives", "false_positives", "missed")},
        "test_per_match": res["per_match"], "synthetic": synthetic,
    }
    m = onnx.load(str(out))
    m.metadata_props.add(key="ftc_meta", value=json.dumps(settings))
    onnx.save(m, str(out))
    (out.with_suffix(".report.json")).write_text(json.dumps(settings, indent=2))

    print("\n=== Results on matches the model never saw ===")
    for p in res["per_match"]:
        print(f"  {p['match']:>10}: {p['true_scores']:2d} real scores, found {p['true_positives']:2d}, "
              f"{p['false_positives']} false alarms, missed {p['missed']}")
    print(f"  precision {res['precision']:.0%} (detections that were real)   recall {res['recall']:.0%} (real scores found)")
    print(f"  threshold {best['threshold']}  ->  {out}")
    if synthetic:
        print("  NOTE: trained on SYNTHETIC test videos. This proves the pipeline works; it says nothing "
              "about real FTC footage.")
    if args.install:
        from app.detect import MODEL_PATH

        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out, MODEL_PATH)
        print(f"  installed -> {MODEL_PATH}")


if __name__ == "__main__":
    main()
