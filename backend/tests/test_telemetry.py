import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.storage import connect
from backend.telemetry import SECOND, create_lab, prune, read_secret

URL = "/api/v1/telemetry"
TOKEN = b"x" * 40  # Fixture only
HEADERS = {"Authorization": "Bearer " + TOKEN.decode()}


# Control both clocks to test expiry, replay and rate limits without waiting.
class TelemetryTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "fixture.sqlite3"
        self.now = 1800000000
        self.client = self.lab()

    def lab(self):
        app = create_lab(self.path, "lab-01", TOKEN, lambda: self.now * SECOND, lambda: self.now)
        return self.enterContext(TestClient(app, client=("127.0.0.1", 3210), headers=HEADERS))

    def sample(self, offset=0, **fields):
        stamp = datetime.fromtimestamp(self.now + offset, UTC).isoformat()
        return dict(dict(schema_version=1, sample_id=str(uuid4()), host_id="lab-01",
                         observed_at=stamp, cpu_pct=95, memory_pct=60.5, disk_pct=21), **fields)

    def count(self):
        with connect(self.path) as db:
            return db.execute("SELECT count(*) FROM samples").fetchone()[0]

    def test_synthetic_isolation(self):
        other = self.path.with_name("old.sqlite3")
        with TestClient(create_app(other)) as synthetic:
            self.assertEqual(synthetic.post(URL).status_code, 404)
        with self.assertRaises(RuntimeError), TestClient(create_app(self.path)):
            pass
        with self.assertRaises(RuntimeError), TestClient(create_lab(other, "lab-01", TOKEN)):
            pass
        with self.assertRaises(RuntimeError), TestClient(create_lab(self.path, "lab-02", TOKEN)):
            pass
        with self.assertRaises(RuntimeError):
            create_lab(self.path, "lab-01", b"")

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions")
    def test_private_secret(self):
        key = self.path.with_name("fixture")
        key.write_bytes(TOKEN)
        key.chmod(0o644)
        with self.assertRaises(RuntimeError):
            read_secret(key)
        key.chmod(0o600)
        self.assertEqual(read_secret(key), TOKEN)

    def test_auth_and_redaction(self):
        with self.assertLogs("uvicorn.error", level="INFO") as log:
            for auth in ("", "Bearer wrong"):
                result = self.client.post(URL, headers={"Authorization": auth}, content="malformed")
                self.assertEqual(result.status_code, 401)
            self.assertEqual(self.client.post(URL, json=self.sample(host_id="other")).status_code, 403)
            response = self.client.post(URL, json=self.sample(extra="private-value"))
        for value in ["private-value", TOKEN.decode(), "Bearer wrong"]:
            self.assertNotIn(value, str(log.output) + response.text)
        self.assertEqual(self.count(), 0)

    def test_strict_contract(self):
        for patch in ({"cpu_pct": True}, {"memory_pct": "22"}, {"disk_pct": -1},
                      {"cpu_pct": 101}, {"schema_version": True}, {"unknown": 1},
                      {"sample_id": "1"}, {"observed_at": "2026-01-01T00:00:00"},
                      {"observed_at": "2026-02-31T00:00:00Z"}):
            self.now += 5
            self.assertEqual(self.client.post(URL, json=self.sample(**patch)).status_code, 422)
        for raw in ['{"x":1,"x":2}', json.dumps(self.sample(cpu_pct=float("nan"))), "[]"]:
            self.now += 5
            self.assertEqual(self.client.post(URL, content=raw,
                             headers={"content-type": "application/json"}).status_code, 422)
        self.assertEqual(self.count(), 0)

    def test_body_limits(self):
        self.assertEqual(self.client.post(URL, content=iter([b"x"*2048, b"x"*2049]),
                         headers={"content-type": "application/json"}).status_code, 413)
        self.assertEqual(self.client.post(URL, content="{}").status_code, 415)
        self.assertEqual(self.client.post(URL, json=self.sample(),
                         headers={"content-encoding": "gzip"}).status_code, 415)

    def test_concurrent_delivery_and_restart(self):
        data = self.sample()
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: self.client.post(URL, json=data), range(2)))
        self.assertEqual(sorted(r.status_code for r in replies), [200, 201])
        self.assertEqual(replies[0].json(), replies[1].json())
        self.now += 120
        client = self.lab()
        self.assertEqual(client.post(URL, json=data).json(), replies[0].json())
        self.assertEqual(client.post(URL, json=dict(data, cpu_pct=1)).status_code, 409)
        self.assertEqual(client.post(URL, json=self.sample(-120)).status_code, 409)
        self.assertEqual(self.count(), 1)

    def test_skew_and_burst(self):
        for offset, code in [(-61, 422), (6, 422), (-60, 201), (0, 429)]:
            self.assertEqual(self.client.post(URL, json=self.sample(offset)).status_code, code)
        self.now += 5
        self.assertEqual(self.client.post(URL, json=self.sample(5)).status_code, 201)

    def test_contention(self):
        with connect(self.path, write=True):
            self.assertEqual(self.client.post(URL, json=self.sample()).status_code, 503)
        self.assertEqual(self.count(), 0)

    def test_retention_batches_and_watermark(self):
        data = self.sample()
        self.assertEqual(self.client.post(URL, json=data).status_code, 201)
        with connect(self.path, write=True) as db:
            db.executemany("INSERT INTO samples VALUES ('lab-01',?,?,0,0,0,0)",
                           [(str(i), self.now * SECOND - i) for i in range(1, 1003)])
        self.now += 86400
        prune(self.path, "lab-01", self.now * SECOND)
        self.assertEqual(self.count(), 1)
        self.now += 1
        client = self.lab()
        self.assertEqual(self.count(), 0)
        self.assertEqual(client.post(URL, json=data).status_code, 409)
