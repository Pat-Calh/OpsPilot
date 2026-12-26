"""End-to-end contract with generated metrics and a disposable SQLite database."""
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from backend.storage import connect
from backend.telemetry import SECOND, create_lab
from opspilot_collector.client import Collector


# Let the server commit, then simulate a missing reply. A retry should leave one stored sample.
class LostReceiptTransport(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 3210))
        self.bodies = []

    async def handle_async_request(self, request):
        self.bodies.append(await request.aread())
        response = await self.transport.handle_async_request(request)
        if len(self.bodies) == 1:
            await response.aclose()
            raise httpx.ReadTimeout("simulated lost receipt", request=request)
        return response

    async def aclose(self):
        await self.transport.aclose()


class IngestionTests(unittest.IsolatedAsyncioTestCase):
    async def test_lost_receipt_replays_one_committed_sample(self):
        current = 0.0
        start = 1800000000

        def timer():
            return current

        def utc_now():
            return datetime.fromtimestamp(start, UTC) + timedelta(seconds=current)

        async def sleep(delay):
            nonlocal current
            current += delay

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.sqlite3"
            app = create_lab(path, "lab-01", b"x" * 32,
                             clock=lambda: int((start + current) * SECOND), timer=timer)
            async with app.router.lifespan_context(app):
                transport = LostReceiptTransport(app)
                async with httpx.AsyncClient(transport=transport) as client:
                    collector = Collector("lab-01", "x" * 32, client, sampler=lambda: (95, 42, 21),
                                          timer=timer, sleep=sleep, utc_now=utc_now, jitter=lambda: 0)
                    self.assertEqual(await collector.tick(15), "duplicate")
                self.assertEqual(len(transport.bodies), 2)
                self.assertEqual(transport.bodies[0], transport.bodies[1])
                self.assertEqual(app.state.counters["accepted"], 1)
                self.assertEqual(app.state.counters["duplicate"], 1)
                with connect(path) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 1)
                    self.assertEqual(tuple(db.execute("SELECT cpu, memory, disk FROM samples").fetchone()),
                                     (95, 42, 21))
