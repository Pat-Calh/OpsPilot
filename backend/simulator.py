"""Synthetic failures only. All chart values come from fixed demo hosts and scenario times."""
from datetime import datetime, timezone, timedelta
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from . import auth
from .storage import connect

SCENARIOS = {
    "cpu": ("CPU overload", "Check worker concurrency and recent workload changes."),
    "memory": ("Memory exhaustion", "Compare memory growth with cache limits and recent releases."),
    "disk": ("Disk pressure", "Inspect log growth and retention settings before removing any files."),
    "outage": ("Service outage", "Check service health, dependencies and the last successful deployment."),
}


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    host: str
    kind: Literal["cpu", "memory", "disk", "outage"]
    duration: Literal[30, 60, 120]


def initialize(db):
    # Keep synthetic details separate from the seeded incident and live lab schema.
    db.execute("""CREATE TABLE IF NOT EXISTS simulations(
        incident_id INTEGER PRIMARY KEY REFERENCES incidents(id), kind TEXT NOT NULL,
        started TEXT NOT NULL, deadline TEXT NOT NULL, recovered TEXT)""")


def audit(db, ident, action, stamp, actor):
    db.execute("INSERT INTO audit(incident_id,action,created_at,actor) VALUES(?,?,?,?)",
               (ident, action, stamp, actor))


def recover(db, ident, stamp, actor):
    changed = db.execute("UPDATE simulations SET recovered=? WHERE incident_id=? AND recovered IS NULL",
                         (stamp, ident)).rowcount
    if not changed:
        raise HTTPException(409, "This simulation is no longer running")
    audit(db, ident, "recovered", stamp, actor)


def expire(db, stamp):
    # Use the stored deadline even after a restart. The caller holds the write lock.
    for row in db.execute("SELECT * FROM simulations WHERE recovered IS NULL AND deadline<=?", (stamp,)):
        recover(db, row["incident_id"], row["deadline"], "Simulator")


def install(app, path, hosts, clock):
    @app.post("/api/simulations", status_code=201)
    def start(request: Request, body: Scenario):
        with connect(path, write=True) as db:
            user = auth.require(db, request, ("admin",))
            if not any(h["name"] == body.host for h in hosts):
                raise HTTPException(422, "Choose a demo host")
            stamp = clock()
            expire(db, stamp)
            if db.execute("SELECT 1 FROM simulations WHERE recovered IS NULL").fetchone():
                raise HTTPException(409, "Recover the running simulation first")
            deadline = (datetime.fromisoformat(stamp) + timedelta(seconds=body.duration)).isoformat()
            ident = db.execute("""INSERT INTO incidents(title,host,severity,status,created_at)
                VALUES(?,?,'high','open',?)""", (SCENARIOS[body.kind][0], body.host, stamp)).lastrowid
            db.execute("INSERT INTO simulations VALUES(?,?,?,?,NULL)", (ident, body.kind, stamp, deadline))
            audit(db, ident, "simulation_started", stamp, user["username"])
            return {"id": ident}

    @app.post("/api/simulations/{ident}/recover")
    def stop(ident: int, request: Request):
        with connect(path, write=True) as db:
            user = auth.require(db, request, ("admin",))
            stamp = clock()
            expire(db, stamp)
            if not 0 < ident < 2**63:
                raise HTTPException(404, "Unknown simulation")
            recover(db, ident, stamp, user["username"])
            return {"id": ident}


def snapshot(db, hosts, stamp):
    # Copy the fixtures so one request can never modify another database's baseline.
    inventory = [dict(h, disk=d) for h, d in zip(hosts, (42, 68, 37, 53), strict=True)]
    incidents = []
    latest = None
    for row in db.execute("""SELECT i.*,s.kind,s.started,s.deadline,s.recovered FROM incidents i
            LEFT JOIN simulations s ON i.id=s.incident_id ORDER BY i.id DESC"""):
        item = dict(row)
        if item["kind"]:
            item["guidance"] = SCENARIOS[item["kind"]][1]
            if latest is None:
                latest = item
        incidents.append(item)
    host = next((h for h in inventory if latest and h["name"] == latest["host"]), inventory[0])
    end = datetime.fromisoformat(stamp)
    start = end - timedelta(minutes=5)
    samples = []
    # Reconstruct the last exercise from its timestamps. Refreshes never create samples in SQLite.
    for index in range(61):
        at = (start + timedelta(seconds=index*5)).isoformat()
        values = {key: host[key] for key in ("cpu", "memory", "disk")}
        if latest and latest["started"] <= at and (not latest["recovered"] or at < latest["recovered"]):
            kind = latest["kind"]
            if kind == "outage":
                values = dict.fromkeys(values)
            else:
                values[kind] = 98
        samples.append(dict(observed_at=at, **{k+"_pct": v for k, v in values.items()}))
    if latest and not latest["recovered"]:
        host.update(status="offline" if latest["kind"] == "outage" else "degraded")
        for key in ("cpu", "memory", "disk"):
            host[key] = samples[-1][key+"_pct"]
    chart = dict(host=host["name"], samples=samples, window_start=start.isoformat(), as_of=stamp,
                 latest=latest)
    return inventory, incidents, chart
