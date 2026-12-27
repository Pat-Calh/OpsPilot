"""Run the browser against a temporary loopback server, never the operator's database."""
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

from backend.main import create_app
from backend.tests.accounts import PASSWORD
from backend.auth import bootstrap


def run_flow(profile):
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        path = Path(folder) / "test.sqlite3"
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(path), log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("Fixture server failed to start")
            bootstrap(path, "fixture", PASSWORD)
            subprocess.run(["node", "frontend/check-access.cjs", str(listener.getsockname()[1]), profile],
                           check=True, timeout=90)
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    # Each run creates the same fixture users and needs a fresh database.
    for profile in ("desktop", "touch"):
        run_flow(profile)
