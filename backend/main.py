"""OpsPilot's synthetic lab API. No external infrastructure is accessed."""
import mimetypes
import os
from pathlib import Path
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from . import auth, simulator
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from .storage import connect, migrate

DEFAULT_DB = Path(__file__).parent / "data" / "opspilot.sqlite3"
# These readings and the runbook are fixed examples. Resolving an incident
# changes its SQLite record, so the simulated host can still look degraded.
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

# Build an app for a specific database. Tests pass a temporary path here.
def create_app(db_path=None):
    db = Path(db_path or os.getenv("OPSPILOT_DB", str(DEFAULT_DB)))

    # Check the database mode before creating the demo tables.
    def initialize():
        with connect(db, write=True) as c:
            migrate(c, "synthetic")
            c.execute("CREATE TABLE IF NOT EXISTS incidents (id INTEGER PRIMARY KEY, title TEXT, host TEXT, severity TEXT, status TEXT, created_at TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id INTEGER, action TEXT, created_at TEXT)")
            auth.initialize(c)
            simulator.initialize(c)
            # The fixed ID keeps a restart from reopening an incident you already resolved.
            c.execute("INSERT OR IGNORE INTO incidents VALUES (1, ?, ?, ?, ?, ?)", ("Database connection pressure", "db-server-01", "high", "open", now()))

    @asynccontextmanager
    # FastAPI runs the code before yield at startup, then serves requests while paused here.
    async def lifespan(app):
        initialize()
        yield

    app = FastAPI(title="OpsPilot Lab API", version="0.1.0", lifespan=lifespan)

    auth.install(app, db, "synthetic")
    simulator.install(app, db, HOSTS, now)

    # This checks that the API is running. Host health appears separately on the dashboard.
    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "synthetic"}

    # React gets host data, incident history and guidance in one response.
    @app.get("/api/dashboard")
    def dashboard(request: Request):
        with connect(db, write=True) as c:
            user = auth.require(c, request)
            stamp = now()
            simulator.expire(c, stamp)
            hosts, incidents, chart = simulator.snapshot(c, HOSTS, stamp)
            audit = [dict(row) for row in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 30")] if user["role"] == "admin" else []
        return {"mode": "synthetic", "hosts": hosts, "chart": chart, "incidents": incidents, "audit": audit, "runbook": RUNBOOK}

    # FastAPI uses this model to reject unknown actions before calling transition().
    class Transition(BaseModel):
        action: Literal["acknowledge", "resolve"]

    @app.post("/api/incidents/{incident_id}/transition")
    def transition(incident_id: int, body: Transition, request: Request):
        with connect(db, write=True) as c:
            user = auth.require(c, request, ("operator", "admin"))
            stamp = now()
            simulator.expire(c, stamp)
            if body.action == "resolve" and c.execute(
                    "SELECT 1 FROM simulations WHERE incident_id=? AND recovered IS NULL",
                    (incident_id,)).fetchone():
                raise HTTPException(409, "Wait for recovery before resolving")
            # Read inside the write transaction so two clicks cannot both advance the same state.
            row = c.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Incident not found")
            # Only open → acknowledged → resolved is valid. A stale browser gets HTTP 409.
            expected, target = ("open", "acknowledged") if body.action == "acknowledge" else ("acknowledged", "resolved")
            if row["status"] != expected:
                raise HTTPException(409, f"Action requires {expected} status")
            # The status change and audit entry commit together or both roll back.
            c.execute("UPDATE incidents SET status=? WHERE id=?", (target, incident_id))
            c.execute("INSERT INTO audit (incident_id, action, created_at, actor) VALUES (?, ?, ?, ?)", (incident_id, body.action, now(), user["username"]))
            return {"id": incident_id, "status": target}

    # Only the separate lab server accepts measurements.
    @app.post("/api/v1/telemetry", include_in_schema=False)
    def disabled():
        raise HTTPException(404)

    # Register the UI last so /api requests reach the routes above first.
    static_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if static_dir.exists():
        # Windows registry entries can map .js to text/plain, blocking ES modules.
        mimetypes.add_type("text/javascript", ".js")
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
    return app

# Uvicorn finds this object when you run backend.main:app.
app = create_app()
