import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import create_app

class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.client = TestClient(create_app(self.path))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def test_health(self):
        self.assertEqual(self.client.get("/api/health").json()["mode"], "synthetic")

    def test_dashboard(self):
        data = self.client.get("/api/dashboard").json()
        self.assertEqual(len(data["hosts"]), 4)
        self.assertEqual(data["incidents"][0]["status"], "open")

    def test_transition_and_audit(self):
        endpoint = "/api/incidents/1/transition"
        self.assertEqual(self.client.post(endpoint, json={"action":"acknowledge"}).status_code, 200)
        self.assertEqual(self.client.post(endpoint, json={"action":"resolve"}).status_code, 200)
        data = self.client.get("/api/dashboard").json()
        self.assertEqual(data["incidents"][0]["status"], "resolved")
        self.assertEqual([e["action"] for e in data["audit"]], ["resolve", "acknowledge"])
        with TestClient(create_app(self.path)) as restarted:
            self.assertEqual(restarted.get("/api/dashboard").json()["incidents"][0]["status"], "resolved")

    def test_invalid_transitions(self):
        endpoint = "/api/incidents/1/transition"
        self.assertEqual(self.client.post(endpoint, json={"action":"resolve"}).status_code, 409)
        self.assertEqual(self.client.post(endpoint, json={"action":"reboot"}).status_code, 422)
        self.assertEqual(self.client.post("/api/incidents/999/transition", json={"action":"acknowledge"}).status_code, 404)
        self.assertEqual(self.client.get("/api/dashboard").json()["audit"], [])

if __name__ == "__main__":
    unittest.main()
