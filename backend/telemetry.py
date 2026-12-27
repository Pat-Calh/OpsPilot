"""Single-host ingestion for the disposable loopback lab."""
import asyncio
import hmac
import json
import logging
import mimetypes
import os
import re
import sqlite3
import stat
import time
from collections import Counter
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth as accounts
from .storage import connect, migrate
from .incidents import (Reading, apply_rule, iso, snapshot, transition,
                        IncidentConflict, IncidentMissing)

# Store UTC timestamps as integer microseconds. Convert to ISO strings for browsers.
SECOND = 1_000_000
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
ALIAS = r"^[a-z][a-z0-9-]{0,31}$"
LOG = logging.getLogger("uvicorn.error")


def utc_us():
    return time.time_ns() // 1000


# This JSON contract applies to every collector implementation.
class Sample(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    schema_version: int = Field(ge=1, le=1)
    sample_id: str
    host_id: str = Field(pattern=ALIAS)
    observed_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$")
    cpu_pct: float = Field(ge=0, le=100)
    memory_pct: float = Field(ge=0, le=100)
    disk_pct: float = Field(ge=0, le=100)

    @field_validator("sample_id")
    @classmethod
    def canonical_id(cls, value):
        normalized = str(UUID(value))
        if value.lower() != normalized:
            raise ValueError("Invalid UUID")
        return normalized

    @property
    def observed(self):
        return (datetime.fromisoformat(self.observed_at) - EPOCH) // timedelta(microseconds=1)


# Reject duplicate keys because normal JSON decoding silently keeps the last value.
def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


async def read_json(request):
    if (request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
            or "content-encoding" in request.headers):
        raise HTTPException(415)
    data = bytearray()
    # Count bytes as they arrive. A request may omit Content-Length.
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4096:
            raise HTTPException(413)
        data.extend(chunk)
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, OverflowError, RecursionError):
        raise HTTPException(422, "Invalid JSON") from None


async def read_sample(request):
    try:
        sample = Sample.model_validate(await read_json(request))
        return sample, sample.observed
    except (ValueError, OverflowError, RecursionError):
        raise HTTPException(422, "Invalid sample") from None


# One transaction covers the sample, rule decision, audit events and latest timestamp.
def record(path, sample, observed, clock):
    key = (sample.host_id, sample.sample_id)
    values = (observed, sample.cpu_pct, sample.memory_pct, sample.disk_pct)
    with connect(path, write=True) as db:
        # Check IDs first. A retry after a lost response can arrive after newer samples.
        previous = db.execute(
            "SELECT observed,cpu,memory,disk,received FROM samples WHERE host=? AND id=?", key
        ).fetchone()
        if previous:
            if tuple(previous)[:4] != values:
                raise HTTPException(409)
            return 200, previous["received"]
        # For new IDs, advance in observation order. The watermark survives cleanup.
        last = db.execute("SELECT observed FROM watermark WHERE host=?", key[:1]).fetchone()
        if last and observed <= last[0]:
            raise HTTPException(409)
        now = clock()
        # Allow a minute of delivery delay and five seconds of clock skew. Freshness has its own limit.
        if not now - 60 * SECOND <= observed <= now + 5 * SECOND:
            raise HTTPException(422, "Invalid observation time")
        db.execute("INSERT INTO samples(host,id,observed,cpu,memory,disk,received) VALUES(?,?,?,?,?,?,?)",
                   key + values + (now,))
        apply_rule(db, sample.host_id, Reading(observed, sample.cpu_pct), last[0] if last else None, now)
        db.execute("INSERT OR REPLACE INTO watermark VALUES(?,?)", (sample.host_id, observed))
        return 201, now


# Delete day-old samples in small transactions so other writers can take turns.
def prune(path, host, now):
    cutoff = now - 86400 * SECOND
    while True:
        with connect(path, write=True) as db:
            count = db.execute("""DELETE FROM samples WHERE rowid IN
                (SELECT rowid FROM samples WHERE host=? AND observed < ? LIMIT 500)""",
                               (host, cutoff)).rowcount
        if count < 500:
            return


class Bucket:
    """One enrolled host, one event loop, no await inside admission."""
    def __init__(self, timer):
        self.timer = timer
        self.last = timer()
        self.tokens = 3.0

    def take(self):
        now = self.timer()
        # Allow a burst of three requests. One slot returns every five seconds.
        self.tokens = min(3, self.tokens + (now - self.last) / 5)
        self.last = now
        if self.tokens < 1:
            raise HTTPException(429, headers={"Retry-After": "5"})
        self.tokens -= 1


# clock gives UTC microseconds for events. timer measures elapsed seconds for rate limits.
def create_lab(path, host, token, clock=utc_us, timer=time.monotonic):
    if not re.fullmatch(ALIAS, host) or not re.fullmatch(rb"[A-Za-z0-9_-]{32,128}", token):
        raise RuntimeError("Invalid lab enrollment")
    path = Path(path)
    bucket = Bucket(timer)
    counters = Counter()

    async def cleanup():
        while True:
            await asyncio.sleep(3600)
            try:
                await asyncio.to_thread(prune, path, host, clock())
            except sqlite3.Error:
                counters["prune_failed"] += 1
                LOG.error('{"event":"prune_failed"}')

    @asynccontextmanager
    # Verify enrollment and prune old samples before scheduling hourly cleanup.
    async def lifespan(app):
        with connect(path, write=True) as db:
            migrate(db, "lab", host)
            accounts.initialize(db)
        prune(path, host, clock())
        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.state.counters = counters

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "mode": "lab"}

    def local_operator(request):
        # Keep the lab local even for a signed-in administrator.
        if not request.client or request.client.host != "127.0.0.1":
            raise HTTPException(403)
        if request.headers.get("host") != "127.0.0.1:8010":
            raise HTTPException(403)
        if request.headers.get("origin") not in (None, "http://127.0.0.1:8010"):
            raise HTTPException(403)

    accounts.install(app, path, "lab", local_operator)

    def storage_error(exc):
        if (getattr(exc, "sqlite_errorcode", 0) & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return HTTPException(503, "Storage busy")
        LOG.error('{"event":"storage_failed"}')
        return HTTPException(500, "Storage operation failed")

    # Both read endpoints use the same operator checks. Only the dashboard needs charts.
    def read_snapshot(request, *, history=False):
        local_operator(request)
        try:
            with connect(path) as db:
                # Keep all reads on one snapshot even if another sample arrives mid-request.
                db.execute("BEGIN")
                now = clock()
                user = accounts.require(db, request)
                data = snapshot(db, host, now)
                if user["role"] != "admin":
                    data["audit"] = []
                if history:
                    # Return 15 minutes in chronological order so charts read from left to right.
                    start = now - 900 * SECOND
                    rows = db.execute("""SELECT observed, cpu, memory, disk FROM samples
                        WHERE host=? AND observed>=? ORDER BY observed""", (host, start))
                    data.update(as_of=iso(now), window_start=iso(start), samples=[
                        dict(observed_at=iso(t), cpu_pct=c, memory_pct=m, disk_pct=d)
                        for t, c, m, d in rows
                    ])
                return data
        except sqlite3.Error as exc:
            raise storage_error(exc) from None

    @app.get("/api/incidents")
    def incidents(request: Request):
        return read_snapshot(request)

    @app.get("/api/dashboard")
    def dashboard(request: Request):
        return JSONResponse(read_snapshot(request, history=True), headers={"Cache-Control": "no-store"})

    @app.post("/api/incidents/{incident_id}/transition")
    async def change_incident(incident_id: str, request: Request):
        local_operator(request)
        if not re.fullmatch(r"[1-9][0-9]{0,18}", incident_id) or int(incident_id) > 2**63 - 1:
            raise HTTPException(422, "Invalid incident ID")
        incident_id = int(incident_id)
        body = await read_json(request)
        if (not isinstance(body, dict) or set(body) != {"action"}
                or body["action"] not in ("acknowledge", "resolve")):
            raise HTTPException(422, "Invalid action")

        def commit_transition():
            with connect(path, write=True) as db:
                user = accounts.require(db, request, ("operator", "admin"))
                return transition(db, host, incident_id, body["action"], clock(), user["username"])

        try:
            return await asyncio.to_thread(commit_transition)
        except IncidentMissing:
            raise HTTPException(404, "Incident not found") from None
        except IncidentConflict:
            raise HTTPException(409, "Action requires valid incident state and fresh recovery") from None
        except sqlite3.Error as exc:
            raise storage_error(exc) from None

    @app.post("/api/v1/telemetry")
    async def ingest(request: Request):
        start = timer()
        status = 500
        try:
            if not request.client or request.client.host != "127.0.0.1":
                raise HTTPException(403)
            # The bearer token belongs to the collector. The browser never needs it.
            auth = request.headers.getlist("authorization")
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), b"Bearer " + token):
                raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
            bucket.take()
            sample, observed = await read_sample(request)
            if sample.host_id != host:
                raise HTTPException(403)
            # Move blocking SQLite work off the event loop so it can serve other requests.
            status, received = await asyncio.to_thread(record, path, sample, observed, clock)
            receipt = (EPOCH + timedelta(microseconds=received)).isoformat()
            return JSONResponse({"sample_id": sample.sample_id, "received_at": receipt}, status)
        except HTTPException as exc:
            status = exc.status_code
            raise
        except sqlite3.Error as exc:
            error = storage_error(exc)
            status = error.status_code
            raise error from None
        finally:
            outcome = {201: "accepted", 200: "duplicate"}.get(status, "rejected")
            elapsed = round((timer() - start) * 1000, 3)
            counters[outcome] += 1
            counters["latency_ms_total"] += elapsed
            LOG.info(json.dumps(dict(request_id=uuid4().hex, outcome=outcome,
                                     status=status, elapsed_ms=elapsed)))
    static_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if static_dir.is_dir():
        mimetypes.add_type("text/javascript", ".js")
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
    return app


# Check the opened file itself before reading it. Only its owner should have access.
def read_secret(path):
    if os.name != "posix":
        raise RuntimeError("Lab credential files currently require a Linux VM")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > 129):
            raise RuntimeError("Expected a private owner-only lab credential file")
        return stream.read(130).removesuffix(b"\n")


if __name__ == "__main__":
    import uvicorn

    lab = create_lab(os.environ["OPSPILOT_LAB_DB"], os.environ["OPSPILOT_HOST"],
                     read_secret(os.environ["OPSPILOT_SECRET_FILE"]))
    uvicorn.run(lab, host="127.0.0.1", port=8010, proxy_headers=False, access_log=False)

