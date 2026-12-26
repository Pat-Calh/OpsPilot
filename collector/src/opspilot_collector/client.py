"""Bounded scheduling and HTTP delivery; no host inventory or remediation."""
import asyncio
import json
import logging
import math
import os
import random
import re
import stat
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from uuid import uuid4

import httpx
import psutil

URL = "http://127.0.0.1:8010/api/v1/telemetry"
INTERVAL = 15.0
REQUEST_TIMEOUT = 3.0
LOG = logging.getLogger(__name__)


class ConfigurationError(Exception):
    """Stop rather than retry a misconfigured or unauthorized collector."""


# Require explicit opt-in before sampling. Use the alias in place of the machine name.
def load_enrollment(env):
    if env.get("OPSPILOT_COLLECTOR_LAB") != "1" or sys.platform != "linux" or os.getuid() == 0:
        raise ConfigurationError("Explicit unprivileged Linux VM enrollment required")
    host = env["OPSPILOT_HOST"]
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", host):
        raise ConfigurationError("Invalid host alias")
    fd = os.open(env["OPSPILOT_SECRET_FILE"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > 129):
            raise ConfigurationError("Expected a private owner-only lab credential file")
        token = stream.read(130).removesuffix(b"\n")
    if not re.fullmatch(rb"[A-Za-z0-9_-]{32,128}", token):
        raise ConfigurationError("Invalid enrollment token")
    return host, token.decode("ascii")


def make_client():
    # A literal loopback URL, no redirects and no environment-controlled proxies.
    return httpx.AsyncClient(trust_env=False, follow_redirects=False,
                             timeout=REQUEST_TIMEOUT, limits=httpx.Limits(
                                 max_connections=1, max_keepalive_connections=1))


def sample_metrics():
    """Only aggregate percentages. Linux root volume path never leaves the process."""
    return (psutil.cpu_percent(interval=1.0), psutil.virtual_memory().percent,
            psutil.disk_usage("/").percent)


# Match the Sample model in backend/telemetry.py. Generate one ID per reading
# and reuse the entire message for retries.
def payload(host, metrics, utc_now):
    if len(metrics) != 3 or any(isinstance(x, bool) or not isinstance(x, (int, float))
                               or not math.isfinite(x) or not 0 <= x <= 100 for x in metrics):
        raise ValueError("Invalid aggregate measurement")
    observed = utc_now().astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    return json.dumps(dict(schema_version=1, sample_id=str(uuid4()), host_id=host,
                           observed_at=observed, cpu_pct=metrics[0], memory_pct=metrics[1],
                           disk_pct=metrics[2]), allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


# A server can specify a delay in seconds or give an HTTP date.
def retry_after(value, utc_now):
    if not value:
        return 0.0
    if re.fullmatch(r"[0-9]{1,10}", value.strip()):
        return float(value.strip())
    # A very large valid delay must not be mistaken for an absent header.
    if re.fullmatch(r"[0-9]+", value.strip()):
        return math.inf
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return 0.0
        return max(0.0, (date - utc_now()).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0.0


# Tests can supply a fake sampler, clock and HTTP client instead of reading the host.
class Collector:
    def __init__(self, host, token, client, *, sampler=sample_metrics,
                 timer=time.monotonic, sleep=asyncio.sleep,
                 utc_now=lambda: datetime.now(UTC), jitter=lambda: random.uniform(0, 0.25)):
        self.host, self.token, self.client = host, token, client
        self.sampler, self.timer, self.sleep = sampler, timer, sleep
        self.utc_now, self.jitter = utc_now, jitter
        self.counts = Counter()

    # Record outcome counts only. Headers and measurements stay out of logs.
    def report(self, outcome):
        self.counts[outcome] += 1
        LOG.info(json.dumps({"event": "collector_tick", "outcome": outcome,
                             "count": self.counts[outcome]}))
        return outcome

    async def deliver(self, data, deadline):
        """Retry identical bytes at most twice, within the tick's absolute deadline."""
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        for attempt in range(3):
            budget = min(REQUEST_TIMEOUT, deadline - self.timer())
            if budget <= 0:
                break
            wait_hint = 0.0
            try:
                # Wall-clock request limit includes opening and closing the response.
                # Response bodies are not required for delivery and are never read/logged.
                async with asyncio.timeout(budget):
                    async with self.client.stream("POST", URL, content=data, headers=headers,
                                                  follow_redirects=False) as response:
                        status = response.status_code
                        # 201 means newly stored. 200 confirms a previously stored sample.
                        if status in (200, 201):
                            return self.report("duplicate" if status == 200 else "accepted")
                        if status in (401, 403, 404) or 300 <= status < 400:
                            raise ConfigurationError("Unexpected endpoint or credentials")
                        if status in (409, 413, 415, 422):
                            return self.report("rejected")
                        if status != 429 and not 500 <= status < 600:
                            raise ConfigurationError("Unexpected response status")
                        wait_hint = retry_after(response.headers.get("Retry-After"), self.utc_now)
            except (httpx.TransportError, TimeoutError):
                pass  # bounded retry; never emit exception text
            if attempt == 2:
                break
            # Increase the delay between retries and respect the server’s minimum wait.
            delay = max(2.0 ** attempt + max(0.0, self.jitter()), wait_hint)
            if self.timer() + delay >= deadline:
                break
            self.report("retry")
            await self.sleep(delay)
        return self.report("dropped")

    # Each tick covers measurement and delivery before the next scheduled reading.
    async def tick(self, deadline):
        try:
            # A psutil CPU measurement blocks for one second; keep the event loop responsive.
            metrics = await asyncio.to_thread(self.sampler)
            data = payload(self.host, metrics, self.utc_now)
        except (OSError, ValueError, psutil.Error):
            return self.report("measurement_failed")
        return await self.deliver(data, deadline)

    async def run(self, *, max_ticks=None):
        """Monotonic cadence, no overlap or catch-up bursts, no unbounded queue."""
        next_tick = self.timer()
        completed = 0
        while max_ticks is None or completed < max_ticks:
            await self.sleep(max(0.0, next_tick - self.timer()))
            now = self.timer()
            # A late wake-up can execute the most recent scheduled tick only.
            if now >= next_tick + INTERVAL:
                skipped = int((now - next_tick) // INTERVAL)
                self.counts["missed"] += skipped
                next_tick += skipped * INTERVAL
            deadline = next_tick + INTERVAL
            await self.tick(deadline)
            completed += 1
            next_tick = deadline
            now = self.timer()
            if now > next_tick:
                skipped = math.ceil((now - next_tick) / INTERVAL)
                self.counts["missed"] += skipped
                next_tick += skipped * INTERVAL
