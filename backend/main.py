"""OpsPilot's synthetic lab API. No external infrastructure is accessed."""
import mimetypes
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from contextlib import asynccontextmanager, contextmanager
from typing import Literal
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

DEFAULT_DB = Path(__file__).parent / "data" / "opspilot.sqlite3"
HOSTS = [
    {"name": "api-gateway-01", "role": "API gateway", "cpu": 32, "memory": 46, "status": "healthy", "uptime": "14d 6h"},
    {"name": "db-server-01", "role": "Database", "cpu": 87, "memory": 92, "status": "degraded", "uptime": "14d 6h"},
    {"name": "worker-01", "role": "Background worker", "cpu": 24, "memory": 38, "status": "healthy", "uptime": "8d 2h"},
    {"name": "web-frontend-01", "role": "Web frontend", "cpu": 18, "memory": 31, "status": "healthy", "uptime": "6d 11h"},
]
RUNBOOK = {
    "title": "Investigate database connection pressure",
    "hypothesis": "Connection pool saturation is plausible given the synthetic high-memory and timeout signals. Confirm before remediation.",
    "steps": ["Inspect connection counts and configured pool limits.", "Review long-running transactions and application timeout logs.", "Escalate to the database owner before changing settings."],
    "mode": "rule-based demo; no AI provider connected",
}

def now():
    return datetime.now(timezone.utc).isoformat()

def create_app(db_path=None):
    db = Path(db_path or os.getenv("OPSPILOT_DB", str(DEFAULT_DB)))

    @contextmanager
    def connect():
        db.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize():
        with connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY, title TEXT, host TEXT, severity TEXT, status TEXT, created_at TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id INTEGER, action TEXT, created_at TEXT)")
            c.execute("INSERT OR IGNORE INTO incidents VALUES (1, ?, ?, ?, ?, ?)", ("Database connection pressure", "db-server-01", "high", "open", now()))

    @asynccontextmanager
    async def lifespan(app):
        initialize()
        yield

    app = FastAPI(title="OpsPilot Lab API", version="0.1.0", lifespan=lifespan)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "synthetic"}

    @app.get("/api/dashboard")
    def dashboard():
        with connect() as c:
            incidents = [dict(row) for row in c.execute("SELECT * FROM incidents ORDER BY id")]
            audit = [dict(row) for row in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 30")]
        return {"mode": "synthetic", "hosts": HOSTS, "incidents": incidents, "audit": audit, "runbook": RUNBOOK}

    class Transition(BaseModel):
        action: Literal["acknowledge", "resolve"]

    @app.post("/api/incidents/{incident_id}/transition")
    def transition(incident_id: int, body: Transition):
        with connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Incident not found")
            expected, target = ("open", "acknowledged") if body.action == "acknowledge" else ("acknowledged", "resolved")
            if row["status"] != expected:
                raise HTTPException(409, f"Action requires {expected} status")
            c.execute("UPDATE incidents SET status=? WHERE id=?", (target, incident_id))
            c.execute("INSERT INTO audit (incident_id, action, created_at) VALUES (?, ?, ?)", (incident_id, body.action, now()))
            return {"id": incident_id, "status": target}

    static_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if static_dir.exists():
        # Windows registry entries can map .js to text/plain, blocking ES modules.
        mimetypes.add_type("text/javascript", ".js")
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
    return app

app = create_app()
