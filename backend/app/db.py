import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

# Everything the app stores lives here: the SQLite database and uploaded videos.
DATA_DIR = Path(os.environ.get("FTC_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
VIDEO_DIR = DATA_DIR / "videos"
DATA_DIR.mkdir(parents=True, exist_ok=True)
VIDEO_DIR.mkdir(parents=True, exist_ok=True)

# To move to PostgreSQL later, set DATABASE_URL (e.g. postgresql+psycopg://user:pw@host/db).
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{DATA_DIR / 'app.db'}")
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)


def init_db() -> None:
    from . import models  # noqa: F401  (registers tables)

    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
