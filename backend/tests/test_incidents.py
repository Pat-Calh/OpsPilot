"""Pure rule and transactional incident lifecycle using generated observations."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.incidents import Decision, Reading, RuleState, evaluate
from backend.tests.accounts import sign_in
from backend.main import create_app
from backend.storage import connect, migrate
from backend.telemetry import SECOND, create_lab, prune

TOKEN = b"z" * 32  # Fixture only.
HOST = "lab-01"
ROOT = "http://127.0.0.1:8010"
URL = "/api/v1/telemetry"


# Start here to see how readings change the rule without HTTP or SQLite.
class PureRuleTests(unittest.TestCase):
    def test_spacing_thresholds_and_gap(self):
        state = RuleState()
        previous = None
        for t, cpu in [(0, 90), (5, 95), (10, 91), (15, 89), (25, 95), (35, 99), (81, 99)]:
            result = evaluate(state, Reading(t * SECOND, cpu), previous, active=False, recovered=False)
            self.assertFalse(result.opened)
            state, previous = result.state, t * SECOND
        self.assertEqual(len(state.high), 1)
        result = evaluate(state, Reading(91 * SECOND, 90), previous, active=False, recovered=False)
        result = evaluate(result.state, Reading(101 * SECOND, 90), 91 * SECOND, active=False, recovered=False)
        self.assertEqual([r.observed // SECOND for r in result.opened], [81, 91, 101])
        self.assertEqual(result.state, RuleState())

    def test_recovery_gap_and_threshold(self):
        state = RuleState()
        self.assertEqual(evaluate(state, Reading(45 * SECOND, 79), 0, active=True, recovered=True), Decision(state))
        result = evaluate(state, Reading(46 * SECOND, 79), 0, active=True, recovered=True)
        self.assertEqual(result.revoked, "gap")
        self.assertEqual(len(result.state.low), 1)
        self.assertEqual(evaluate(state, Reading(10 * SECOND, 80), 0,
                                  active=True, recovered=True).revoked, "cpu")


# Add the API and temporary SQLite storage to verify the complete lifecycle.
class IncidentTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "lab.sqlite3"
        self.now = 1800000000
        self.client = self.lab()

    def lab(self, peer="127.0.0.1"):
        app = create_lab(self.path, HOST, TOKEN, lambda: self.now * SECOND, lambda: self.now)
        client = self.enterContext(TestClient(app, client=(peer, 3000), base_url=ROOT))
        if peer == "127.0.0.1":
            sign_in(client, self.path)
        return client

    # Advance the test clock instead of sleeping between measurements.
    def sample(self, cpu, step=15):
        self.now += step
        return {"schema_version": 1, "sample_id": str(uuid4()), "host_id": HOST,
                "observed_at": datetime.fromtimestamp(self.now, UTC).isoformat(),
                "cpu_pct": cpu, "memory_pct": 40, "disk_pct": 10}

    def post(self, data):
        return self.client.post(URL, json=data, headers={"Authorization": "Bearer " + TOKEN.decode()})

    def feed(self, cpu, step=15):
        data = self.sample(cpu, step)
        self.assertEqual(self.post(data).status_code, 201)
        return data

    def snapshot(self):
        result = self.client.get("/api/incidents")
        self.assertEqual(result.status_code, 200)
        return result.json()

    def only_incident(self):
        incidents = self.snapshot()["incidents"]
        self.assertEqual(len(incidents), 1)
        return incidents[0]

    def act(self, action, incident=1):
        return self.client.post(f"/api/incidents/{incident}/transition", json={"action": action})

    def open(self):
        for cpu in (90, 91, 95):
            self.feed(cpu)
        return self.only_incident()

    def test_dashboard_window_and_locality(self):
        url = "/api/dashboard"
        self.assertEqual(self.lab("192.0.2.1").get(url).status_code, 403)
        for header in ("Host", "Origin"):
            self.assertEqual(self.client.get(url, headers={header: "untrusted.invalid"}).status_code, 403)
        empty = self.client.get(url)
        self.assertEqual(empty.headers["cache-control"], "no-store")
        self.assertEqual(empty.json()["samples"], [])
        self.assertEqual(empty.json()["freshness"], "unknown")
        incident = self.open()
        data = self.client.get(url).json()
        self.assertEqual(data["incidents"], [incident])
        self.assertEqual([s["cpu_pct"] for s in data["samples"]], [90, 91, 95])
        self.assertEqual(data["samples"][-1], dict(observed_at=data["last_sample_at"],
                         cpu_pct=95, memory_pct=40, disk_pct=10))
        self.assertNotIn("samples", self.snapshot())
        self.now += 900
        data = self.client.get(url).json()
        self.assertEqual(len(data["samples"]), 1)
        self.assertEqual(data["window_start"], data["last_sample_at"])
        self.now += 1
        data = self.client.get(url).json()
        self.assertEqual(data["samples"], [])
        self.assertEqual(data["freshness"], "stale")
        self.assertEqual(data["incidents"][0]["evidence"], incident["evidence"])

    def test_full_lifecycle_and_duplicate(self):
        self.assertEqual(self.snapshot()["freshness"], "unknown")
        self.assertEqual(self.snapshot()["incidents"], [])
        self.feed(90)
        self.feed(91)
        self.assertEqual(self.snapshot()["incidents"], [])
        last = self.feed(95)
        incident = self.only_incident()
        self.assertEqual(incident["status"], "open")
        self.assertEqual(incident["evidence"]["threshold_pct"], 90)
        self.assertEqual([v["cpu_pct"] for v in incident["evidence"]["readings"]], [90, 91, 95])
        self.assertEqual(self.post(last).status_code, 200)
        self.feed(92)
        self.assertEqual(len(self.snapshot()["audit"]), 1)
        self.assertEqual(self.act("resolve").status_code, 409)
        self.assertEqual(self.act("acknowledge").status_code, 200)
        self.assertEqual(self.act("acknowledge").status_code, 409)
        for cpu in (79, 80, 79, 79):
            self.feed(cpu)
            self.assertFalse(self.only_incident()["can_resolve"])
            self.assertEqual(self.act("resolve").status_code, 409)
        final = self.feed(79)
        self.assertTrue(self.only_incident()["can_resolve"])
        self.assertEqual(self.post(final).status_code, 200)
        self.assertEqual(self.act("resolve").status_code, 200)
        self.assertEqual(self.act("resolve").status_code, 409)
        self.assertEqual(self.only_incident()["status"], "resolved")
        self.assertEqual([a["action"] for a in self.snapshot()["audit"]],
                         ["resolve", "recovered", "acknowledge", "opened"])
        for cpu in (92, 93, 94):
            self.feed(cpu)
        self.assertEqual([i["status"] for i in self.snapshot()["incidents"]], ["open", "resolved"])

    def test_recovery_revocation_staleness_and_restart(self):
        self.open()
        self.act("acknowledge")
        for _ in range(3):
            self.feed(79)
        self.assertTrue(self.only_incident()["can_resolve"])
        self.feed(80)
        self.assertFalse(self.only_incident()["can_resolve"])
        self.assertEqual(self.act("resolve").status_code, 409)
        self.feed(79)
        self.client = self.lab()
        self.feed(79)
        self.assertFalse(self.only_incident()["can_resolve"])
        self.feed(79)
        self.assertTrue(self.only_incident()["can_resolve"])
        self.now += 45
        self.assertEqual(self.snapshot()["freshness"], "fresh")
        self.now += 1
        self.assertEqual(self.snapshot()["freshness"], "stale")
        self.assertFalse(self.only_incident()["recovered"])
        self.assertEqual(self.act("resolve").status_code, 409)
        self.feed(79)
        self.assertEqual(self.snapshot()["audit"][0]["action"], "recovery_revoked")
        self.assertFalse(self.only_incident()["can_resolve"])
        self.feed(79)
        self.feed(79)
        self.assertTrue(self.only_incident()["can_resolve"])
        self.assertEqual(self.act("resolve").status_code, 200)

    def test_high_gap_and_counters_survive_restart(self):
        self.feed(90)
        self.feed(91)
        self.feed(92, step=46)
        self.assertEqual(self.snapshot()["incidents"], [])
        self.feed(93, step=10)
        self.client = self.lab()
        self.feed(94, step=10)
        self.assertEqual([r["cpu_pct"] for r in self.only_incident()["evidence"]["readings"]], [92, 93, 94])

    def test_concurrent_duplicate_at_trigger_and_unique_active_index(self):
        self.feed(90)
        self.feed(91)
        final = self.sample(95)
        with ThreadPoolExecutor(2) as pool:
            statuses = sorted(r.status_code for r in pool.map(self.post, [final, final]))
        self.assertEqual(statuses, [200, 201])
        self.only_incident()
        self.assertEqual(len(self.snapshot()["audit"]), 1)
        with self.assertRaises(sqlite3.IntegrityError), connect(self.path, write=True) as db:
            db.execute("""INSERT INTO incidents(host,rule,status,created,opening)
                VALUES('lab-01','sustained_cpu','open',0,'{}')""")

    def test_audit_failure_rolls_back_every_write(self):
        self.feed(90)
        self.feed(91)
        with connect(self.path, write=True) as db:
            before = tuple(db.execute("SELECT * FROM rule_state").fetchone())
            watermark = db.execute("SELECT observed FROM watermark").fetchone()[0]
            db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN
                SELECT RAISE(ABORT,'fixture audit failure'); END""")
        third = self.sample(95)
        self.assertEqual(self.post(third).status_code, 500)
        with connect(self.path, write=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 0)
            self.assertEqual(tuple(db.execute("SELECT * FROM rule_state").fetchone()), before)
            self.assertEqual(db.execute("SELECT observed FROM watermark").fetchone()[0], watermark)
            db.execute("DROP TRIGGER fail_audit")
        self.assertEqual(self.post(third).status_code, 201)
        self.only_incident()
        with connect(self.path, write=True) as db:
            db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN
                SELECT RAISE(ABORT,'fixture audit failure'); END""")
        self.assertEqual(self.act("acknowledge").status_code, 500)
        self.assertEqual(self.only_incident()["status"], "open")
        self.assertEqual(len(self.snapshot()["audit"]), 1)

    def test_operator_contention_and_concurrent_acknowledgment(self):
        self.open()
        with connect(self.path, write=True):
            self.assertEqual(self.act("acknowledge").status_code, 503)
        self.assertEqual(self.only_incident()["status"], "open")
        with ThreadPoolExecutor(2) as pool:
            results = sorted(r.status_code for r in pool.map(self.act, ["acknowledge", "acknowledge"]))
        self.assertEqual(results, [200, 409])
        self.assertEqual([x["action"] for x in self.snapshot()["audit"]], ["acknowledge", "opened"])

    def test_evidence_survives_pruning(self):
        first = self.open()["evidence"]
        self.now += 86401
        prune(self.path, HOST, self.now * SECOND)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 0)
        self.assertEqual(self.only_incident()["evidence"], first)
        self.assertEqual(self.snapshot()["audit"][0]["details"], first)
        self.assertEqual(self.snapshot()["freshness"], "stale")

    def test_operator_loopback_and_origin(self):
        self.open()
        nonlocal_client = self.lab("192.0.2.1")
        self.assertEqual(nonlocal_client.get("/api/incidents").status_code, 403)
        self.assertEqual(self.client.get("/api/incidents", headers={"Host": "untrusted.invalid"}).status_code, 403)
        self.assertEqual(self.client.post("/api/incidents/1/transition", json={"action": "acknowledge"},
                                          headers={"Origin": "http://untrusted.invalid"}).status_code, 403)
        self.assertEqual(self.act("nope").status_code, 422)
        self.assertEqual(self.act("acknowledge", 99).status_code, 404)
        response = self.act("acknowledge", "invalid-id")
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("invalid-id", response.text)
        self.assertEqual(self.act("acknowledge", 2**63).status_code, 422)
        self.assertEqual(self.only_incident()["status"], "open")

    def test_lab_v1_upgrade_keeps_samples_without_replaying(self):
        another = self.path.with_name("v1.sqlite3")
        with connect(another, write=True) as db:
            db.execute("CREATE TABLE identity(mode TEXT NOT NULL, host TEXT)")
            db.execute("INSERT INTO identity VALUES ('lab','lab-01')")
            db.execute("""CREATE TABLE samples(host TEXT,id TEXT,observed INTEGER,received INTEGER,
                cpu REAL,memory REAL,disk REAL,PRIMARY KEY(host,id))""")
            db.execute("CREATE TABLE watermark(host TEXT PRIMARY KEY,observed INTEGER NOT NULL)")
            ts = self.now * SECOND
            db.execute("INSERT INTO samples VALUES(?,?,?,?,?,?,?)", (HOST, "old", ts, ts, 99, 0, 0))
            db.execute("INSERT INTO watermark VALUES(?,?)", (HOST, ts))
            db.execute("PRAGMA user_version=1")
        with connect(another, write=True) as db:
            migrate(db, "lab", HOST)
        with connect(another, write=True) as db:
            migrate(db, "lab", HOST)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM samples").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM incidents").fetchone()[0], 0)
        with self.assertRaises(RuntimeError), TestClient(create_app(another)):
            pass
