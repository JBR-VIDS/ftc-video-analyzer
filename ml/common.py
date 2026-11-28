"""Shared bits for the ml/ scripts: finding the app's data, and the model itself."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
SYNTHETIC_COMPETITION = "SYNTHETIC TEST DATA"  # matches made by make_synthetic.py


def use_data_dir(data_dir: str | None) -> Path:
    """Point the backend code at a data folder (must run before importing app.*)."""
    if data_dir:
        os.environ["FTC_DATA_DIR"] = str(Path(data_dir).resolve())
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from app.db import DATA_DIR  # noqa: E402

    return DATA_DIR


def build_model():
    """Small 3D CNN: looks at 8 frames of the goal crop and outputs P(score in the middle).

    Deliberately tiny (~170k weights): it has to learn from a few hundred examples and run
    on a laptop CPU in seconds per match.
    """
    import torch.nn as nn

    def block(cin, cout, pool):
        return nn.Sequential(nn.Conv3d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm3d(cout),
                             nn.ReLU(inplace=True), nn.MaxPool3d(pool))

    return nn.Sequential(
        block(3, 16, (1, 2, 2)),   # 8x64x64 -> 8x32x32
        block(16, 32, (2, 2, 2)),  # -> 4x16x16
        block(32, 64, (2, 2, 2)),  # -> 2x8x8
        block(64, 96, (1, 2, 2)),  # -> 2x4x4
        nn.AdaptiveAvgPool3d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(96, 1),
    )
