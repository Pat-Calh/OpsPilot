# How OpsPilot works

Start with [backend/main.py](../backend/main.py). You can follow the demo from a browser click to a database update without running a collector. [Create your first administrator](ACCESS.md) and sign in before trying the incident actions.

## 1. Follow one click in the demo

1. Find **`app = create_app()`** at the bottom of [main.py](../backend/main.py). This is the object named by `backend.main:app` in the startup command. FastAPI runs `initialize()` before serving requests. The first startup inserts a demo incident. Later startups preserve your progress.
2. Find **`load()`** in [main.tsx](../frontend/src/main.tsx). React asks for `GET /api/dashboard`. In Python, `@app.get` connects a URL to the function below it. Follow `dashboard()` to see which values come from SQLite and which come from the fixed `HOSTS` list.
3. Click **Acknowledge incident** in the demo. [model.ts](../frontend/src/model.ts) suggests the next action. React sends `{"action":"acknowledge"}` to `POST /api/incidents/1/transition`. The Python handler checks that the incident is still open.
4. Follow **`with connect(db, write=True)`** into [storage.py](../backend/storage.py). SQLite reserves the write lock before reading the incident. The status update and audit entry succeed together. If a second tab tries to acknowledge the same incident, it gets HTTP 409 because the status has already changed.
5. Return to **`transition()`** in React. The `finally` block reloads the dashboard even after a conflict. Check the Audit log tab. Resolving the demo incident leaves the simulated database host degraded because its readings are fixed.

### Try a failure without a VM

[Simulator.tsx](../frontend/src/Simulator.tsx) sends the selected host, failure and duration to the synthetic API. In [simulator.py](../backend/simulator.py), follow `start` to see the incident and its audit event saved together. Then follow `snapshot` to see the charts built from a copy of the host inventory. Recovery ends the simulated failure. The incident still needs an operator to confirm resolution.

## 2. Follow one sample in the isolated lab

The demo uses port 8000. The lab uses port 8010 and a separate database. Both serve the same React build. The response's `mode` field tells React which screen to show. Use generated fixtures on a workstation. Reserve the collector for the approved disposable Linux VM.

| Question | Where to look | What happens |
| --- | --- | --- |
| Who sends the measurements? | [client.py](../collector/src/opspilot_collector/client.py) · `tick`, `payload`, `deliver` | One sample carries CPU, memory and disk percentages. A retry reuses its ID and contents. |
| Who checks the request? | [telemetry.py](../backend/telemetry.py) · `ingest`, `Sample` | The API checks the token, data format and enrolled host alias. |
| What prevents double counting? | [telemetry.py](../backend/telemetry.py) · `record` | An identical retry gets its original receipt while the sample is retained. Only new valid samples reach the rule. |
| What opens an incident? | [incidents.py](../backend/incidents.py) · `evaluate`, `apply_rule` | The first function decides what changed. The second saves the decision and evidence in the sample transaction. |
| How do readings become charts? | [telemetry.py](../backend/telemetry.py) · `read_snapshot` → [model.ts](../frontend/src/model.ts) · `series` → [Live.tsx](../frontend/src/Live.tsx) · `Chart` | The API returns 15 minutes of readings. React converts time and percentage into coordinates and breaks the line when reporting stops. |

The collector sends data to the server. The browser asks the server for a snapshot every 15 seconds. These operations are independent. Refreshing the browser cannot generate a measurement or advance the CPU rule.

## 3. Predict what the incident engine will do

Imagine these readings arriving 15 seconds apart. Try predicting each result before looking at the last column.

| Elapsed time | CPU | Result |
| --- | --- | --- |
| 0, 15, 30 seconds | 90%, 91%, 95% | The third high reading opens an incident. The operator can acknowledge it. |
| 45, 60 seconds | 75%, 68% | Two readings qualify toward recovery. |
| 75 seconds | 80% | The count resets. CPU must be strictly below 80%. |
| 90, 105, 120 seconds | 72%, 65%, 44% | Recovery is recorded. An acknowledged incident can now be resolved manually. |
| 166 seconds, no new reading | — | After 46 seconds of silence, the host is stale. If still active, the incident needs fresh recovery evidence before resolution. |

**Freshness** describes the age of the last sample. **Recovery** describes what the CPU rule observed. **Resolution** records an operator decision. **Offline** means the browser could not refresh the snapshot. A server can be reachable while its collector is silent.

### Trace an investigation report

Open [investigate.ts](../frontend/src/investigate.ts) and follow `classify` to the runbook matching the selected incident. The function takes one incident at a time to avoid mixing a historical failure with the latest chart. [IncidentReport.tsx](../frontend/src/IncidentReport.tsx) uses the same sections for the screen and the downloaded text file. [The test cases](../frontend/src/investigate.test.ts) cover the four simulated failures, the database example, unknown cases and stale lab evidence.

## 4. Find a test before changing a rule

- [Synthetic API tests](../backend/tests/test_api.py) cover the demo lifecycle and static assets.
- [Telemetry tests](../backend/tests/test_telemetry.py) cover input validation, duplicate deliveries and retention.
- [Incident tests](../backend/tests/test_incidents.py) start with the rule in isolation, then exercise HTTP and SQLite together.
- [Collector tests](../collector/tests/test_collector.py) control time and delivery. [The lost receipt test](../collector/tests/test_ingestion.py) simulates a successful write followed by a dropped reply.
- [Chart tests](../frontend/src/model.test.ts) distinguish zero, missing values and gaps. [Browser checks](../frontend/check-dashboard.cjs) use [generated snapshots](../backend/tests/dashboard_fixtures.py). See the [run instructions](../README.md#browser-checks).

For a future Go collector, start with the Python `payload()` function and the server's `Sample` model. Keep the same request fields and retry behavior. The Python backend owns incident decisions, so the agent only needs to deliver measurements.
