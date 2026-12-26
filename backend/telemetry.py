"""Single-host ingestion for the disposable loopback lab."""
import asyncio
import hmac
import json
import logging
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
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .storage import connect, migrate

SECOND = 1_000_000
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
ALIAS = r"^[a-z][a-z0-9-]{0,31}$"
LOG = logging.getLogger("uvicorn.error")


def utc_us():
    return time.time_ns() // 1000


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


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


async def read_sample(request):
    if (request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
            or "content-encoding" in request.headers):
        raise HTTPException(415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4096:
            raise HTTPException(413)
        data.extend(chunk)
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
        sample = Sample.model_validate(obj)
        return sample, sample.observed
    except (ValueError, OverflowError, RecursionError):
        raise HTTPException(422, "Invalid sample") from None


def record(path, sample, observed, clock):
    key = (sample.host_id, sample.sample_id)
    values = (observed, sample.cpu_pct, sample.memory_pct, sample.disk_pct)
    with connect(path, write=True) as db:
        previous = db.execute(
            "SELECT observed,cpu,memory,disk,received FROM samples WHERE host=? AND id=?", key
        ).fetchone()
        if previous:
            if tuple(previous)[:4] != values:
                raise HTTPException(409)
            return 200, previous["received"]
        last = db.execute("SELECT observed FROM watermark WHERE host=?", key[:1]).fetchone()
        if last and observed <= last[0]:
            raise HTTPException(409)
        now = clock()
        if not now - 60 * SECOND <= observed <= now + 5 * SECOND:
            raise HTTPException(422, "Invalid observation time")
        db.execute("INSERT INTO samples(host,id,observed,cpu,memory,disk,received) VALUES(?,?,?,?,?,?,?)",
                   key + values + (now,))
        db.execute("INSERT OR REPLACE INTO watermark VALUES(?,?)", (sample.host_id, observed))
        return 201, now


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
        self.tokens = min(3, self.tokens + (now - self.last) / 5)
        self.last = now
        if self.tokens < 1:
            raise HTTPException(429, headers={"Retry-After": "5"})
        self.tokens -= 1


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
    async def lifespan(app):
        with connect(path, write=True) as db:
            migrate(db, "lab", host)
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

    @app.post("/api/v1/telemetry")
    async def ingest(request: Request):
        start = timer()
        status = 500
        try:
            if not request.client or request.client.host != "127.0.0.1":
                raise HTTPException(403)
            auth = request.headers.getlist("authorization")
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), b"Bearer " + token):
                raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
            bucket.take()
            sample, observed = await read_sample(request)
            if sample.host_id != host:
                raise HTTPException(403)
            status, received = await asyncio.to_thread(record, path, sample, observed, clock)
            receipt = (EPOCH + timedelta(microseconds=received)).isoformat()
            return JSONResponse({"sample_id": sample.sample_id, "received_at": receipt}, status)
        except HTTPException as exc:
            status = exc.status_code
            raise
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            status = 503
            raise HTTPException(503, "Storage busy") from None
        finally:
            outcome = {201: "accepted", 200: "duplicate"}.get(status, "rejected")
            elapsed = round((timer() - start) * 1000, 3)
            counters[outcome] += 1
            counters["latency_ms_total"] += elapsed
            LOG.info(json.dumps(dict(request_id=uuid4().hex, outcome=outcome,
                                     status=status, elapsed_ms=elapsed)))
    return app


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
