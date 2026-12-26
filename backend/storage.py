"""Transaction boundaries shared by the synthetic app and isolated lab."""
import sqlite3
from contextlib import contextmanager


@contextmanager
def connect(path, *, write=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=0.5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def migrate(db, mode, host=None):
    """Called under BEGIN IMMEDIATE. Only empty files can become lab stores."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 0 and "identity" not in tables:
        if tables and (mode != "synthetic" or tables != {"incidents", "audit", "sqlite_sequence"}):
            raise RuntimeError("Unrecognized or incompatible database")
        db.execute("CREATE TABLE identity (mode TEXT NOT NULL, host TEXT)")
        db.execute("INSERT INTO identity VALUES (?, ?)", (mode, host))
        if mode == "lab":
            db.execute("""CREATE TABLE samples (
                host TEXT NOT NULL, id TEXT NOT NULL, observed INTEGER NOT NULL,
                received INTEGER NOT NULL, cpu REAL, memory REAL, disk REAL,
                PRIMARY KEY(host, id))""")
            db.execute("CREATE INDEX samples_time ON samples(host, observed)")
            db.execute("CREATE TABLE watermark (host TEXT PRIMARY KEY, observed INTEGER NOT NULL)")
        db.execute("PRAGMA user_version=1")
    elif version != 1 or "identity" not in tables:
        raise RuntimeError("Unsupported database version")
    rows = db.execute("SELECT mode, host FROM identity").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (mode, host):
        raise RuntimeError("Database mode or enrollment mismatch")
