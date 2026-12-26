"""Generated metrics and in-memory HTTP; never read the workstation."""
import asyncio
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from opspilot_collector.client import (Collector, ConfigurationError, URL, load_enrollment,
                                       make_client, payload, retry_after)


# Simulate time passing so retry and scheduling tests can check precise deadlines.
class Clock:
    now = 0.0

    def timer(self):
        return self.now

    async def sleep(self, delay):
        self.now += delay

    def utc(self):
        return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=self.now)


class CollectorTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, responses, *, deadline=15, metrics=(90, 20, 30)):
        clock = Clock()
        seen = []

        def handler(request):
            seen.append((clock.now, request))
            value = responses.pop(0)
            if isinstance(value, Exception):
                raise value
            status, headers = value
            return httpx.Response(status, headers=headers)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            collector = Collector("lab-01", "x" * 32, client, sampler=lambda: metrics,
                                  timer=clock.timer, sleep=clock.sleep, utc_now=clock.utc,
                                  jitter=lambda: 0)
            outcome = await collector.tick(deadline)
        return outcome, seen, collector.counts

    async def test_replay_payload_identical_after_network_error_and_429(self):
        outcome, seen, counts = await self.exercise([
            httpx.ReadTimeout("generated error"),
            (429, {"Retry-After": "3"}),
            (200, {}),
        ])
        self.assertEqual(outcome, "duplicate")
        self.assertEqual([t for t, _ in seen], [0, 1, 4])
        self.assertEqual(counts["retry"], 2)
        requests = [r for _, r in seen]
        self.assertEqual(len({r.content for r in requests}), 1)
        self.assertEqual({str(r.url) for r in requests}, {URL})
        self.assertEqual(requests[0].headers["Authorization"], "Bearer " + "x" * 32)
        body = json.loads(requests[0].content)
        self.assertEqual(set(body), {"schema_version", "sample_id", "host_id", "observed_at",
                                     "cpu_pct", "memory_pct", "disk_pct"})
        self.assertEqual(body["cpu_pct"], 90)
        self.assertTrue(body["observed_at"].endswith("Z"))

    async def test_retry_budget_and_max_attempts(self):
        result, seen, _ = await self.exercise([(503, {})] * 3)
        self.assertEqual(result, "dropped")
        self.assertEqual([t for t, _ in seen], [0, 1, 3])
        result, seen, _ = await self.exercise([(429, {"Retry-After": "15"})])
        self.assertEqual((result, len(seen)), ("dropped", 1))
        result, seen, _ = await self.exercise([(503, {})], deadline=0.5)
        self.assertEqual((result, len(seen)), ("dropped", 1))

    async def test_permanent_errors_not_retried(self):
        for code in (409, 413, 415, 422):
            with self.subTest(code=code):
                outcome, seen, _ = await self.exercise([(code, {})])
                self.assertEqual((outcome, len(seen)), ("rejected", 1))
        for code in (401, 403, 404, 307):
            with self.subTest(code=code), self.assertRaises(ConfigurationError):
                await self.exercise([(code, {"Location": "http://example.invalid/"})])

    async def test_bad_measurement_never_sent(self):
        result, seen, _ = await self.exercise([], metrics=(float("nan"), 0, 1))
        self.assertEqual((result, seen), ("measurement_failed", []))
        result, seen, _ = await self.exercise([], metrics=(True, 0, 1))
        self.assertEqual((result, seen), ("measurement_failed", []))

    async def test_request_deadline_enforced(self):
        async def handler(request):
            await asyncio.sleep(1)
            return httpx.Response(201)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            collector = Collector("lab-01", "x" * 32, client)
            with patch("opspilot_collector.client.REQUEST_TIMEOUT", 0.01):
                outcome = await collector.deliver(b"{}", collector.timer() + 0.1)
            self.assertEqual(outcome, "dropped")

    async def test_scheduler_skips_overrun_without_burst(self):
        clock = Clock()
        starts = []
        collector = Collector("lab-01", "x" * 32, None, timer=clock.timer,
                              sleep=clock.sleep, utc_now=clock.utc)

        async def tick(deadline):
            starts.append((clock.now, deadline))
            if len(starts) == 1:
                clock.now += 34

        collector.tick = tick
        await collector.run(max_ticks=3)
        self.assertEqual(starts, [(0, 15), (45, 60), (60, 75)])
        self.assertEqual(collector.counts["missed"], 2)

    async def test_client_disables_proxy_inheritance_and_redirects(self):
        async with make_client() as client:
            self.assertFalse(client.trust_env)
            self.assertFalse(client.follow_redirects)
            self.assertEqual(client.timeout.read, 3.0)

    def test_retry_after_http_date(self):
        clock = Clock()
        self.assertEqual(retry_after("Thu, 01 Jan 2026 00:00:04 GMT", clock.utc), 4)
        self.assertEqual(retry_after("invalid", clock.utc), 0)
        self.assertEqual(retry_after("9" * 20, clock.utc), float("inf"))

    def test_unique_sample_ids(self):
        clock = Clock()
        a = payload("lab-01", (0, 0, 0), clock.utc)
        b = payload("lab-01", (0, 0, 0), clock.utc)
        self.assertNotEqual(json.loads(a)["sample_id"], json.loads(b)["sample_id"])

    def test_enrollment_requires_explicit_opt_in(self):
        with self.assertRaises(ConfigurationError):
            load_enrollment({})

    @unittest.skipUnless(os.name == "posix", "POSIX credential permissions")
    def test_rejects_insecure_file_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            secret = Path(directory) / "token"
            secret.write_text("x" * 32 + "\n")
            env = {"OPSPILOT_COLLECTOR_LAB": "1", "OPSPILOT_HOST": "lab-01",
                   "OPSPILOT_SECRET_FILE": str(secret)}
            with patch("opspilot_collector.client.sys.platform", "linux"), patch(
                    "opspilot_collector.client.os.getuid", return_value=1000):
                secret.chmod(0o600)
                self.assertEqual(load_enrollment(env), ("lab-01", "x" * 32))
                secret.chmod(0o644)
                with self.assertRaises(ConfigurationError):
                    load_enrollment(env)
                secret.chmod(0o600)
                link = secret.with_name("link")
                link.symlink_to(secret)
                with self.assertRaises(OSError):
                    load_enrollment({**env, "OPSPILOT_SECRET_FILE": str(link)})
