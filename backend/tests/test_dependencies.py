"""Catch dependency drift and a return to the deprecated TestClient transport."""
import tempfile
import unittest
from importlib.metadata import version
from pathlib import Path

import httpx2
from fastapi.testclient import TestClient

from backend.main import create_app


class DependencyTests(unittest.TestCase):
    def test_transport(self):
        # The collector still installs httpx. Verify Starlette picked httpx2.
        self.assertTrue(issubclass(TestClient, httpx2.Client))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        with TestClient(create_app(Path(folder) / "demo.sqlite3")) as client:
            self.assertEqual(client.get("/api/health").json()["mode"], "synthetic")

    def test_direct_pins_match_install(self):
        root = Path(__file__).resolve().parents[2]
        for filename in ("backend/requirements.in", "backend/requirements-test.in",
                         "collector/requirements-build.in"):
            for line in (root / filename).read_text().splitlines():
                if line and not line.startswith("#"):
                    package, expected = line.split("==")
                    self.assertEqual(version(package), expected, package)
