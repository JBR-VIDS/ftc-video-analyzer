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
    _add_missing_columns()


def _add_missing_columns() -> None:
    """Tiny migration step: when a new version adds a column, add it to an existing database
    instead of crashing, so updating the app never means losing data.
    (Columns are only ever added, never changed. For bigger changes, switch to Alembic.)"""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                coltype = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    value = col.default.arg
                    default = f" DEFAULT {int(value) if isinstance(value, bool) else repr(value)}"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {coltype}{default}'))


def get_session():
    with Session(engine) as session:
        yield session
