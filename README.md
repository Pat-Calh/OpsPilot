# OpsPilot

New to the codebase? [Follow a dashboard request and a CPU incident through the code](docs/CODE-WALKTHROUGH.md).

The [Go agent](agent-go/README.md) is an alternative to the Python collector for the isolated Linux lab. Both use the same FastAPI ingestion endpoint. The default demo requires neither agent.

A local-first infrastructure operations lab built with React, TypeScript, FastAPI and SQLite. The first milestone demonstrates an incident workflow, durable audit events, and deterministic runbook guidance using synthetic telemetry.

**Development status** — local lab. Synthetic mode remains the default. Both dashboards require an operator account. Collector authentication is separate. Keep both servers on loopback.

## Quickstart (Windows PowerShell)
Requires Python 3.12 and Node.js 22 or newer.
From the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

If the Python launcher lacks 3.12 and uv is installed, replace the first command with `uv venv --python 3.12 --seed .venv`. Use `npm.cmd` if PowerShell blocks npm.ps1.

Leave the server running. On first use, open a second terminal in the repository root and run

```powershell
.\.venv\Scripts\python.exe -m backend.auth
```

Choose a lowercase username and a unique 15–128 character password. The prompt hides your typing. Sign in at http://127.0.0.1:8000. Open **Users** to create viewer and operator accounts. See [accounts and permissions](docs/ACCESS.md) for lab and Docker setup. API documentation is at http://127.0.0.1:8000/docs.
Operators and admins can acknowledge and resolve a seeded incident. Host health remains synthetic and independent of incident status. Accounts, sessions and audit records persist in SQLite. Removing the database also removes all accounts and history.

For hot reload, run the backend with --reload and in a second terminal run npm run dev from frontend (Vite proxies API calls to port 8000).

## Run a synthetic incident

1. Sign in as an admin and open **Overview → Incident simulator**. Choose a host, failure and duration. Try CPU overload for 30 seconds on `api-gateway-01`.
2. Click **Start simulation**. The demo creates an incident immediately. CPU, memory and disk pressure set the selected metric to 98%. A service outage marks the host offline and leaves gaps in all three charts.
3. Acknowledge the incident as an operator or admin. Wait for automatic recovery or click **Recover now** as an admin. Recovery restores the original baseline, which can itself be degraded.
4. Click **Mark incident resolved**. Admins can inspect the start, recovery and manual actions in **Audit log**. Automatic recovery is attributed to Simulator.

Only one failure runs at a time. The five-minute charts reconstruct the latest exercise from stored timestamps at five-second intervals. Starting another exercise replaces the plotted scenario and preserves incident history. The server checks recovery deadlines on dashboard reads and actions, including after a restart. The dashboard refreshes every five seconds.

The simulator runs entirely in the synthetic app. It never starts a collector, loads the physical CPU, fills a disk or stops a real service. The separate Linux lab still uses its own sample-driven CPU rule.

## Investigate an incident

Open **Incidents → Investigate incident** on any card, including resolved incidents. All signed-in roles can review the same evidence they already have access to. **Download report** saves a plain-text snapshot with the incident ID, host alias, status, evidence, hypothesis, diagnostic suggestions and response guidance. Review these details before sharing a file.

The browser selects a local runbook using the recorded scenario or CPU rule. The seeded database example has no historical measurements. Simulations show configured timing. Lab incidents cite saved CPU observations even after chart data expires. A stale or offline snapshot cannot verify current recovery.

This first investigation release uses deterministic rules. It makes no model calls, runs no commands and never modifies the incident. The suggested Linux commands are references for an approved lab. Confidence describes limits of the evidence, without assigning a numeric probability.

## Tests
Use the [locked test environment](docs/PYTHON-DEPENDENCIES.md) for the API tests, collector tests and browser fixtures. The runtime quickstart installs only the web server and its dependencies.

```powershell
.\.venv\Scripts\python.exe scripts/install_test_env.py
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
.\.venv\Scripts\python.exe -m unittest discover -s collector/tests -v
cd frontend
npm test
npm run build
```

## Container
```sh
docker build -t opspilot:local .
docker run --rm -p 127.0.0.1:8000:8000 -v opspilot-data:/app/data opspilot:local
```
Docker is optional for this milestone. The workflow includes a container build and HTTP smoke test.

## CI
[OpsPilot CI](.github/workflows/ci.yml) tests Python, Go and TypeScript, builds the container, checks its HTTP endpoints and scans the image with Trivy. [OpsPilot Security](.github/workflows/security.yml) runs Gitleaks and CodeQL. Both workflows run on pull requests, pushes to main, manual dispatch and a weekly schedule. Neither deploys the app.

Start with the [CI security field guide](docs/CI-SECURITY.md) to trace a pull request, interpret failures, maintain scanner versions and review branch protection. [Dependabot](.github/dependabot.yml) checks for dependency updates weekly.

## Roadmap
The [v0.2 telemetry design](docs/TELEMETRY-v0.2.md) is in development. The normal server still returns 404 for telemetry. Its database now records the synthetic mode during startup. The isolated Linux lab entry point, `python -m backend.telemetry`, binds only to 127.0.0.1 on port 8010 and disables proxy headers. It requires OPSPILOT_LAB_DB pointing to a separate disposable database, OPSPILOT_HOST for one opaque alias, and OPSPILOT_SECRET_FILE pointing outside the checkout to an owner-only regular file with a 32–128 character base64url token without padding. Never use the workstation or production secrets. Build the frontend before starting the lab in a disposable Linux VM.

Run the standard tests with generated fixtures. The POSIX permission test runs in Linux CI. A single writer checks replays before freshness, then advances a persistent timestamp in the same transaction as the insert. A lost response can be retried safely during the retention window. Older replays conflict after pruning. Rate limits and operational counters are per process, so run one worker per lab.

The second v0.2 increment adds the separately packaged [read-only collector](collector/README.md). Its generated-fixture tests cover cadence, retry deadlines, credential handling and a lost receipt after SQLite commits. No VM exercise, real telemetry or deployment has been performed. The collector is not part of the default Docker image or synthetic server.

The third v0.2 increment adds the deterministic [CPU incident engine](docs/INCIDENTS-v0.2.md). Its lab-only incident API exposes threshold evidence and manual acknowledgment/resolution. The dashboard uses these same incident rules. Generated tests demonstrate threshold boundaries, persisted state, concurrency, recovery, retention and atomic rollback.

## Live telemetry dashboard

For the disposable Linux guest, follow the [VM staging and verification guide](docs/VM-VERIFICATION.md). It covers offline isolation, enrollment, the first lab administrator and rollback.

Open http://127.0.0.1:8010/ inside the configured lab VM. Use the built UI on the same origin as the API. The Vite proxy targets synthetic mode. The browser never needs the collector token.

The lab polls `GET /api/dashboard` every 15 seconds. One SQLite read transaction returns the incident snapshot plus `as_of`, `window_start` and the last 15 minutes of ordered CPU, memory and disk percentages. This keeps chart data consistent with the incident decision and avoids streaming infrastructure for a single host. The wire format for collectors is unchanged.

The host starts unknown and becomes stale after 45 seconds without a sample. Gaps break chart lines. Missing values display as N/A. An offline API leaves the previous snapshot visible and disables actions until a successful refresh. Acknowledgment and resolution remain manual. The server checks freshness and recovery again on resolution.

### Browser checks

From the repository root after installing the test dependencies and building the frontend, run these PowerShell commands. Playwright comes from the frontend lockfile. The first command downloads its matching headless Chromium shell. To use installed Edge instead, replace that command with `$env:BROWSER_CHANNEL='msedge'`.

```powershell
.\frontend\node_modules\.bin\playwright.cmd install chromium --only-shell
node frontend/check-dashboard.cjs .venv/Scripts/python.exe
.\.venv\Scripts\python.exe -m backend.tests.check_access
```

The dashboard script intercepts requests using generated snapshots and local build assets. It checks six states at 320, 390, 721, 768 and 1440 px, polling, offline recovery and incident controls. Set `REVIEW_DIR` to save desktop and mobile recovery screenshots.

The access script starts a loopback server with a fresh temporary SQLite database for each profile. Desktop clicks (1440 px) and emulated touch taps (390 px) exercise sign-in, simulation, investigation, report download, acknowledgement, recovery, resolution, permissions and audit history. A disabled resolve button before recovery is expected. Each run discards its database. Neither script needs an existing server or workstation readings.

On failure, read the first assertion in the terminal or the GitHub Actions `frontend` job. When a page is available, look in `browser-failures/` locally or download the run's `browser-failures` artifact within seven days. The filename identifies the profile and viewport.

To roll back, stop the lab, restore the prior application revision and rebuild the frontend. No database migration is required. Keep the lab database separate from the synthetic one.

Read the [architecture decision and review notes](docs/ENGINEERING.md) for the incident transaction, Windows checks and contribution workflow.

See docs/ROADMAP.md. Local accounts are for the loopback lab. Production deployment still requires transport security, deployment review and user approval for cloud resources and cost.

## Development disclosure
Initial implementation was AI-assisted; review the code, run the tests and understand changes before presenting them as personal engineering experience.


