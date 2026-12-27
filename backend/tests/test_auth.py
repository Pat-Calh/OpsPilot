"""Test permissions through the HTTP boundary, including direct calls without the UI."""
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.auth import bootstrap
from backend.main import create_app
from backend.storage import connect
from backend.telemetry import create_lab
from backend.tests.accounts import PASSWORD, sign_in

ACTION = "/api/incidents/1/transition"
ACK = {"action": "acknowledge"}


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "demo.db"
        self.client = self.enterContext(TestClient(create_app(self.path)))
        self.client.headers["X-OpsPilot"] = "1"

    def login(self, name, password=PASSWORD):
        return self.client.post("/api/login", json={"username": name, "password": password})

    def test_session_lifecycle(self):
        c = self.client
        self.assertTrue(c.get("/api/session").json()["setup"])
        self.assertEqual(c.get("/api/dashboard").status_code, 401)
        self.assertEqual(c.post(ACTION, json=ACK).status_code, 401)
        self.assertEqual(c.post("/api/users", json={}).status_code, 401)
        bootstrap(self.path, "admin", PASSWORD)
        with self.assertRaises(ValueError):
            bootstrap(self.path, "another", PASSWORD)
        self.assertEqual(self.login("admin", "incorrect").status_code, 401)
        result = self.login("admin")
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("samesite=strict", result.headers["set-cookie"].lower())
        cookie = c.cookies["opspilot_synthetic"]
        with connect(self.path) as db:
            self.assertNotIn(PASSWORD.encode(), db.execute("SELECT password FROM users").fetchone()[0])
            self.assertNotEqual(cookie.encode(), db.execute("SELECT digest FROM sessions").fetchone()[0])
        self.assertEqual(c.post("/api/logout").status_code, 200)
        self.assertEqual(c.get("/api/dashboard", headers={"cookie": "opspilot_synthetic="+cookie}).status_code, 401)
        self.login("admin")
        with connect(self.path, write=True) as db:
            db.execute("UPDATE sessions SET expires=0")
        self.assertEqual(c.get("/api/session").status_code, 401)

    def test_role_matrix_and_revocation(self):
        c = self.client
        sign_in(c, self.path)
        account = {"username": "guest", "password": PASSWORD, "role": "viewer"}
        self.assertEqual(c.post("/api/users", json=account).status_code, 201)
        self.assertEqual(c.post("/api/users", json=account).status_code, 409)
        self.assertEqual(c.patch("/api/users/fixture", json={"enabled": False, "role": "viewer"}).status_code, 409)
        admin = c.cookies["opspilot_synthetic"]
        c.cookies.clear()
        self.login("guest")
        self.assertEqual(c.get("/api/dashboard").status_code, 200)
        self.assertEqual(c.post(ACTION, json=ACK).status_code, 403)
        self.assertEqual(c.get("/api/users").status_code, 403)
        self.assertEqual(c.post("/api/users", json=account).status_code, 403)
        headers = {"cookie": "opspilot_synthetic="+admin}
        def change(enabled):
            r = c.patch("/api/users/guest", headers=headers, json={"enabled": enabled, "role": "operator"})
            self.assertEqual(r.status_code, 200)
        change(True)
        self.assertEqual(c.get("/api/dashboard").status_code, 401)
        self.login("guest")
        self.assertEqual(c.post(ACTION, json=ACK).status_code, 200)
        self.assertEqual(c.get("/api/dashboard").json()["audit"], [])
        self.assertEqual(c.get("/api/dashboard", headers=headers).json()["audit"][0]["actor"], "guest")
        change(False)
        self.assertEqual(c.get("/api/dashboard").status_code, 401)
        self.assertEqual(self.login("guest").status_code, 401)

    def test_browser_and_login_guards(self):
        c = self.client
        del c.headers["X-OpsPilot"]
        self.assertEqual(self.login("user").status_code, 403)
        c.headers["X-OpsPilot"] = "1"
        self.assertEqual(c.post("/api/login", headers={"origin":"https://example.org"}, json={}).status_code, 403)
        self.assertNotIn(PASSWORD, c.post("/api/login", json=[PASSWORD]).text)
        for _ in range(10):
            self.assertEqual(self.login("unknown").status_code, 401)
        self.assertEqual(self.login("unknown").status_code, 429)

    def test_collector_token_cannot_read_lab(self):
        path = self.path.with_name("lab.db")
        with TestClient(create_lab(path, "lab-01", b"x"*32), client=("127.0.0.1", 1234),
                        base_url="http://127.0.0.1:8010") as lab:
            lab.headers.update({"Authorization": "Bearer " + "x"*32, "X-OpsPilot": "1"})
            for url in ("/api/incidents", "/api/dashboard", "/api/users"):
                self.assertEqual(lab.get(url).status_code, 401)
            self.assertEqual(lab.post(ACTION, json=ACK).status_code, 401)
            sign_in(lab, path)
            self.assertEqual(lab.get("/api/dashboard").status_code, 200)
            del lab.headers["Authorization"]
            self.assertEqual(lab.post("/api/v1/telemetry", json={}).status_code, 401)
