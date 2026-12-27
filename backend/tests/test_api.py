from backend.tests.accounts import sign_in
import mimetypes
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import create_app

# Use a temporary database so tests leave the developer’s demo history intact.
class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.sqlite3"
        self.client = TestClient(create_app(self.path))
        self.client.__enter__()
        sign_in(self.client, self.path)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def test_health(self):
        self.assertEqual(self.client.get("/api/health").json()["mode"], "synthetic")

    def test_js_module_with_windows_plain_text_mapping(self):
        root = self.path.parent
        dist = root / "frontend" / "dist"
        dist.mkdir(parents=True)
        (dist / "app.js").write_text("export default 1", encoding="utf-8")
        with patch("backend.main.__file__", str(root / "backend" / "main.py")), \
             patch.dict(mimetypes.types_map, {".js": "text/plain"}), \
             TestClient(create_app(self.path)) as client:
            response = client.get("/app.js")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"].split(";")[0], "text/javascript")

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
            sign_in(restarted, self.path)
            self.assertEqual(restarted.get("/api/dashboard").json()["incidents"][0]["status"], "resolved")

    def test_invalid_transitions(self):
        endpoint = "/api/incidents/1/transition"
        self.assertEqual(self.client.post(endpoint, json={"action":"resolve"}).status_code, 409)
        self.assertEqual(self.client.post(endpoint, json={"action":"reboot"}).status_code, 422)
        self.assertEqual(self.client.post("/api/incidents/999/transition", json={"action":"acknowledge"}).status_code, 404)
        self.assertEqual(self.client.get("/api/dashboard").json()["audit"], [])

if __name__ == "__main__":
    unittest.main()
