# OpsPilot collector — v0.2 increment 2

A separately installed Python 3.12 process that measures only aggregate CPU, memory
and Linux root-volume disk utilization. It sends one UUID-tagged JSON sample to
the fixed local API endpoint every 15 seconds. CPU is averaged over one second.

**Do not run the entry point on a developer workstation, a production host, or
before the isolated VM verification gate (issue #9).** The loopback lab API
evaluates CPU incidents and serves the dashboard. Use one collector per alias.
The explicit opt-in flag is a guard, not VM detection or a security boundary.

## Generated-fixture verification (safe on a development machine)

From the repository root, in a Python 3.12 virtual environment:

```sh
python scripts/install_test_env.py
python -m unittest discover -s collector/tests -v
```

Tests substitute the sampler and HTTP transport. The integration test uses
an in-memory ASGI transport and a temporary SQLite database; it simulates a
lost receipt after the first commit and verifies one stored row after a retry.
No real host measurement or socket connection is made.

## Planned disposable Linux VM exercise (approval pending)

After the review gate, follow the [locked collector install](../docs/PYTHON-DEPENDENCIES.md#collector-only) in its own virtual environment
inside the VM. Run the lab API and collector as separate unprivileged processes
with the same enrolled opaque alias. They may use separate OS users, each
with its own owner-only copy of the runtime token outside the repository.
The collector reads these environment variables:

| Variable | Purpose |
| --- | --- |
| OPSPILOT_COLLECTOR_LAB | Must be exactly 1; confirms explicit lab-only operation. |
| OPSPILOT_HOST | Enrolled opaque alias, e.g. lab-01. |
| OPSPILOT_SECRET_FILE | Path to an owner-only regular credential file, no symlinks, containing a 32–128 character base64url token (optional final newline). |

The installed entry point is `opspilot-collector` (or `python -m opspilot_collector`).
The package rejects root and non-Linux execution. Use no real hostnames or
production credentials. Do not provide credentials as CLI arguments.
The destination is fixed to `http://127.0.0.1:8010/api/v1/telemetry`; no remote URLs,
proxy inheritance or redirects are supported.

## Delivery semantics

- One sample per monotonic 15-second tick, never queue or overlap samples.
- Up to three attempts per sample, byte-identical across retries; each request
  has an absolute timeout of at most three seconds and cannot extend past
  the next tick. Apply 1 and 2 second backoff with jitter and honor Retry-After
  if it fits within the budget.
- 201 is accepted; 200 is a duplicate receipt. 409, 413, 415 and 422 drop the
  sample. Network errors, 429 and 5xx retry within the budget. 401, 403, 404,
  redirects and unexpected status codes stop the collector.
- Logs contain only bounded outcome codes and process-local counts, not
  measurements, credentials, URLs, paths, or exception messages.
- Missed ticks and exhausted retry budgets lose measurements intentionally.
  The collector does not persist a queue or guarantee exactly-once transport;
  duplicate-safe ingestion is the API's responsibility.
- A stalled or stopped collector does not stop the separate API process.
  Graceful stop uses Ctrl-C or process termination. At teardown, remove both
  runtime secret copies and the disposable lab database after preserving
  only sanitized evidence.

The implementation is Linux-only to match the ingestion runtime's current
credential-file policy. Windows remains supported for the synthetic demo; a
Windows collector requires an explicit ACL design and additional tests.
