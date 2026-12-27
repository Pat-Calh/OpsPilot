"""Generate browser snapshots on stdout using only disposable TestClient databases."""
import json
import math
import re

from fastapi.testclient import TestClient

from backend.tests.accounts import sign_in
from backend.main import create_app
from backend.tests.test_incidents import IncidentTests


def smoke(client, mode):
    assert client.get("/api/health").json() == {"status": "ok", "mode": mode}
    html = client.get("/").text
    assert 'id="root"' in html
    asset = client.get(re.search(r'/assets/[^"]+\.js', html)[0])
    assert asset.status_code == 200 and "javascript" in asset.headers["content-type"]


def snapshots():
    fixture = IncidentTests()
    try:
        fixture.setUp()
        with TestClient(create_app(fixture.path.with_name("demo.sqlite3"))) as demo:
            sign_in(demo, fixture.path.with_name("demo.sqlite3"))
            smoke(demo, "synthetic")
            states = {"synthetic": demo.get("/api/dashboard").json()}
        smoke(fixture.client, "lab")

        def save(name):
            states[name] = fixture.client.get("/api/dashboard").json()

        save("empty")
        # Fill the chart with generated activity below the trigger, then open a test incident.
        for j in range(51):
            sample = fixture.sample(round(44 + 16 * math.sin(j / 2) + 9 * math.cos(j * 2), 1))
            sample.update(memory_pct=50 + round(10 * math.cos(j / 5)), disk_pct=28 + j // 10)
            assert fixture.post(sample).status_code == 201
        fixture.open()
        save("fresh")
        assert fixture.act("acknowledge").status_code == 200
        save("ack")
        for value in [75, 68, 44]:
            fixture.feed(value)
        save("recovered")
        # Move just beyond the freshness boundary without adding a new sample.
        fixture.now += 46
        save("stale")
        return states
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    print(json.dumps(snapshots()))
