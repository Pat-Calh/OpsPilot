"""Use an injected timeline to test recovery without sleeping or sampling a host."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.storage import connect
from backend.tests.accounts import sign_in


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "demo.db"
        self.time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.enterContext(patch("backend.main.now", side_effect=lambda: self.time.isoformat()))
        self.client = self.enterContext(TestClient(create_app(self.path)))
        sign_in(self.client, self.path)
        self.body = dict(host="api-gateway-01", kind="cpu", duration=30)

    def dashboard(self):
        return self.client.get("/api/dashboard").json()

    def start(self):
        return self.client.post("/api/simulations", json=self.body)

    def test_scenarios_permissions_and_manual_recovery(self):
        baseline = self.dashboard()["hosts"]
        for field, value in (("duration", 0), ("host", "unknown"), ("kind", "invalid")):
            response = self.client.post("/api/simulations", json={**self.body, field: value})
            self.assertEqual(response.status_code, 422)
        for kind in ("cpu", "memory", "disk", "outage"):
            self.body["kind"] = kind
            ident = self.start().json()["id"]
            self.assertEqual(self.start().status_code, 409)
            self.time += timedelta(seconds=10)
            data = self.dashboard()
            host = data["hosts"][0]
            last = data["chart"]["samples"][-1]
            if kind == "outage":
                self.assertEqual(host["status"], "offline")
                self.assertIsNone(last["cpu_pct"])
            else:
                self.assertEqual(host[kind], 98)
                self.assertEqual(last[kind+"_pct"], 98)
            url = f"/api/simulations/{ident}/recover"
            self.assertEqual(self.client.post(url).status_code, 200)
            self.assertEqual(self.client.post(url).status_code, 409)
            self.assertEqual(self.dashboard()["hosts"], baseline)
        self.assertEqual(self.dashboard()["audit"][0]["actor"], "fixture")
        for role in ("viewer", "operator"):
            with connect(self.path, write=True) as db:
                db.execute("UPDATE users SET role=?", (role,))
            self.assertEqual(self.start().status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
            self.assertEqual(self.dashboard()["audit"], [])

    def test_deadline_restart_and_resolution(self):
        ident = self.start().json()["id"]
        url = f"/api/incidents/{ident}/transition"
        self.assertEqual(self.client.post(url, json={"action":"acknowledge"}).status_code, 200)
        self.assertEqual(self.client.post(url, json={"action":"resolve"}).status_code, 409)
        self.time += timedelta(seconds=30)
        self.client = self.enterContext(TestClient(create_app(self.path)))
        sign_in(self.client, self.path)
        self.assertEqual(self.dashboard()["chart"]["latest"]["recovered"], self.time.isoformat())
        self.assertEqual(self.client.post(url, json={"action":"resolve"}).status_code, 200)
        self.assertEqual([a["actor"] for a in self.dashboard()["audit"]],
                         ["fixture", "Simulator", "fixture", "fixture"])
