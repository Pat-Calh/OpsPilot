# Engineering notes for v0.1

## ADR 001 — Keep the incident lifecycle in one SQLite transaction

Accepted for the local lab. The demo needs to survive a restart and explain every change without operating a separate database service.

1. React fetches `GET /api/dashboard`. The model computes counts and suggests the next action. A disabled button prevents accidental double clicks in one window.
2. FastAPI validates the action and starts `BEGIN IMMEDIATE` before reading the incident. If two clients acknowledge together, the second writer waits. Once the first commits, the second sees the new state and gets HTTP 409. A lock timeout can still fail a request.
3. The server enforces open → acknowledged → resolved. Missing incidents return 404 and unsupported actions return 422. The connection context commits the status update and audit insert together or rolls both back on error.
4. React reloads the dashboard. Resolving the record reduces the active count while the simulated database host stays degraded. The runbook is fixed guidance. No model or remediation runs.

SQLite serializes writes. [Local accounts](ACCESS.md) now identify incident actors, but the audit table remains mutable. Keep the service on loopback.

## ADR 002 — Separate browser accounts from collector enrollment

Store accounts and sessions in the database for each mode. A disabled account or a changed role invalidates its sessions in the same transaction. Incident writes check the current role under the existing write lock, then save the actor with the status change. Older audit rows remain anonymous.

The initial administrator requires local terminal access. This avoids giving the first browser to reach the app control of the database. Keep the collector token limited to ingestion. A collector restart does not sign operators out, and a browser session cannot submit telemetry.

## Review and verification

FastAPI mounts the Vite build after the API routes. During development Vite proxies API requests. Both modes use relative URLs. Build before starting FastAPI so it finds the static directory.

On this Windows machine a successful HTML response hid a blank screen. Python reported JavaScript as plain text. The app registers the module MIME type in its process, leaving Windows settings alone. The regression test simulates the bad mapping with a temporary bundle. The grid also needs a zero minimum width on main so wide tables scroll inside their panels.

To repeat the browser check, use a fresh PowerShell window after building. Run from the repository root with a disposable database.

```powershell
$env:OPSPILOT_DB = Join-Path $env:TEMP ("opspilot-" + [guid]::NewGuid() + ".sqlite3")
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

Open http://127.0.0.1:8001. Use a new database for each run. Check widths 320, 390, 721, 768 and 1440 in Edge. Confirm four hosts, three healthy and one active incident. Open Incidents, acknowledge, resolve and reload. Expect zero active incidents and two audit rows, newest first. Refresh and check for page overflow. Stop with Ctrl+C and close the test shell.

## Change workflow

Branch from main, keep commits focused and run the README tests and build. Review the diff for data exposure, failure cases and documentation changes. In the pull request include test evidence, limitations and a rollback plan. Record significant tradeoffs in a new ADR. Review CI before merging.

The hosted jobs test Python and TypeScript independently before a non-root container smoke test. The HTTP probes check reachability only. Keep browser verification separate. Follow up on the Starlette TestClient warning about httpx and consider locking transitive Python dependencies. Add contention and forced audit-write failure tests before relying on concurrent writers.
