"""Exercise Go encoding and Python ingestion without a socket or a real sampler."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.tests.accounts import sign_in
from backend.telemetry import SECOND, create_lab


class GoContract(unittest.TestCase):
    @unittest.skipUnless(shutil.which("go"), "Go toolchain required")
    def test_generated_sample_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "generated.json"
            subprocess.run(
                ["go", "test", "-count=1", "-run", "^TestContract$", "."],
                cwd=Path(__file__).resolve().parents[2] / "agent-go",
                env={**os.environ, "OPSPILOT_TEST_OUTPUT": str(output)},
                check=True,
            )
            # Use the fixed observation time in TestContract, irrespective of today's date.
            token = "x" * 32
            app = create_lab(Path(tmp) / "fixture.sqlite3", "lab-01", token.encode(),
                             lambda: 1800000000 * SECOND)
            with TestClient(app, client=("127.0.0.1", 3000),
                            base_url="http://127.0.0.1:8010") as client:
                for expected in (201, 200):
                    response = client.post("/api/v1/telemetry", content=output.read_bytes(),
                                           headers={"Content-Type": "application/json",
                                                    "Authorization": "Bearer " + token})
                    self.assertEqual(response.status_code, expected)
                sign_in(client, Path(tmp) / "fixture.sqlite3")
                samples = client.get("/api/dashboard").json()["samples"]
                self.assertEqual(len(samples), 1)
                self.assertEqual([samples[0][key] for key in ("cpu_pct", "memory_pct", "disk_pct")],
                                 [95, 60, 75])
