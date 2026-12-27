"""Exercise real login on disposable fixture databases only."""
from backend.auth import bootstrap
from backend.storage import connect

PASSWORD = "fixture only password"


def sign_in(client, path):
    with connect(path) as db:
        empty = not db.execute("SELECT 1 FROM users").fetchone()
    if empty:
        bootstrap(path, "fixture", PASSWORD)
    client.headers["X-OpsPilot"] = "1"
    result = client.post("/api/login", json={"username": "fixture", "password": PASSWORD})
    assert result.status_code == 200, result.status_code
