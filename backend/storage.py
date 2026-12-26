"""Transaction boundaries shared by the synthetic app and isolated lab."""
import sqlite3
from contextlib import contextmanager


@contextmanager
def connect(path, *, write=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=0.5)
    # Rows support both names like row["status"] and positional access.
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        # Commit on success or roll back on error. The outer finally closes the connection.
        with db:
            if write:
                # Reserve the write lock before reading any state the caller will update.
                db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def migrate(db, mode, host=None):
    """Called under BEGIN IMMEDIATE. Only empty files can become lab stores."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # Version zero also covers old demo databases created before we tracked versions.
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
            # Remember the newest accepted time even after cleanup deletes the samples.
            db.execute("CREATE TABLE watermark (host TEXT PRIMARY KEY, observed INTEGER NOT NULL)")
        db.execute("PRAGMA user_version=1")
        version = 1
    elif version not in (1, 2) or "identity" not in tables:
        raise RuntimeError("Unsupported database version")
    # Prevent mixing synthetic and lab data or reusing another enrolled host’s file.
    rows = db.execute("SELECT mode, host FROM identity").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (mode, host):
        raise RuntimeError("Database mode or enrollment mismatch")


    if mode == "synthetic":
        if version != 1:
            raise RuntimeError("Unsupported synthetic database version")
        return
    if mode != "lab":
        raise RuntimeError("Unsupported database mode")
    if version == 1:
        # Previous v0.2 samples remain available, but do not replay history
        # into incidents. Rule evaluation begins at the next accepted sample.
        db.execute("""CREATE TABLE rule_state (
            host TEXT PRIMARY KEY, high TEXT NOT NULL, low TEXT NOT NULL)""")
        db.execute("""CREATE TABLE incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT, host TEXT NOT NULL, rule TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('open','acknowledged','resolved')),
            created INTEGER NOT NULL, opening TEXT NOT NULL,
            recovered_at INTEGER, recovery TEXT, resolved_at INTEGER)""")
        # A resolved incident stays in history without blocking a new alert for this rule.
        db.execute("""CREATE UNIQUE INDEX one_active_incident ON incidents(host,rule)
            WHERE status != 'resolved'""")
        db.execute("""CREATE TABLE audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id INTEGER NOT NULL REFERENCES incidents(id),
            action TEXT NOT NULL, created INTEGER NOT NULL, details TEXT NOT NULL)""")
        db.execute("PRAGMA user_version=2")
