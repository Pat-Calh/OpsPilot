# OpsPilot v0.2 implementation specification

**Approved design.** Validate the lab defaults with disposable fixtures before using real readings.

## Objective and boundaries

Demonstrate a complete path from one disposable Windows or Linux VM to a persistent, explainable high-CPU incident. Run the collector and API inside the same VM. Use separate unprivileged processes so a collector restart does not interrupt the dashboard. The collector pushes samples to loopback, avoiding inbound management access to a host.

Keep synthetic mode as the default. Require explicit lab mode, a separate empty database on first use and an enrolled lab host. Persist the mode in database metadata and refuse mismatches. Treat existing v0.1 databases as synthetic. Never seed demo incidents or show the database runbook in lab mode. No remote hosts, production data, cloud services, model calls, shell commands, process inventory or remediation. Do not run the collector against the developer workstation.

## Implementation slices

1. **Storage and API** — Extract database connection and transaction helpers from backend/main.py. Add versioned, transactional migrations, a strict ingestion model and an injectable clock. Exercise the contract with generated fixtures.
2. **Collector** — Add a separately packaged Python 3.12 collector with pinned psutil and HTTP client dependencies. Read aggregate CPU utilization over a one-second interval, virtual memory percent and system disk usage percent every 15 seconds using a monotonic scheduler. Skip missed ticks. Never send raw paths, usernames, hostnames, IP addresses, environment variables or process names.
3. **Incident engine** — Implement the state transitions below as a pure function. Persist the sample, rule state, incident and audit event in one short SQLite write transaction.
4. **Dashboard** — Extend the TypeScript model with a mode discriminator and nullable metrics. Show source, last sample time and freshness. Replace hardcoded demo banners, allow an empty inventory, and render missing data as unavailable. Keep synthetic fixtures and tests.
5. **Verification** — Test each slice in a separate PR. Run a disposable VM exercise only after review of isolation, authentication and cleanup. Retain sanitized evidence.

## Ingestion contract

POST /api/v1/telemetry accepts one JSON object up to 4 KiB. Enforce the limit while reading, including requests without Content-Length. Reject compressed bodies, unknown fields, booleans as numbers, non-finite values and percentages outside 0–100.

```json
{
  "schema_version": 1,
  "sample_id": "c7443454-5c93-4c65-89ed-e22a5ae8fb43",
  "host_id": "lab-01",
  "observed_at": "2026-12-22T19:00:00Z",
  "cpu_pct": 95.4,
  "memory_pct": 63.2,
  "disk_pct": 45.0
}
```

Use an enrolled opaque host alias and a UUID per measurement. Require UTC timestamps and add server received_at. In synthetic mode return 404. In lab mode require a per-host bearer credential supplied at runtime through a restricted local secret file. This design introduces no credential now. Fail closed on missing configuration, compare with a standard constant-time function, disable redirects and proxy inheritance, and accept only the configured loopback destination. Remote transport and user authentication require separate designs. Do not put collector credentials in React, Git, URLs or logs.

| Response | Meaning and client behavior |
| --- | --- |
| 201 | Committed. Return sample_id and received_at. |
| 200 | Same host, ID and normalized fields already committed. Return original receipt without repeating side effects. |
| 401 / 403 | Missing or invalid credential / wrong host. Stop and report configuration error. |
| 409 | ID reused with changed fields or timestamp no newer than the last accepted sample. Drop and count. |
| 413 / 415 / 422 | Oversize, wrong media type or invalid fields including timestamps over 60 seconds old or over 5 seconds ahead. Drop and count. |
| 429 / 5xx / network error | Retry the identical sample at most twice with 1 and 2 second backoff plus jitter. Respect Retry-After within the tick budget. |

Authenticate before duplicate lookup. Check duplicates before freshness inside the transaction. Bound each request to three seconds and abandon retries at the next tick. Never queue unbounded history. Limit authenticated ingestion to 12 requests per minute per host with a burst of three, counting retries.

## Persistence, freshness and incidents

- Store samples keyed by (host_id, sample_id) and index (host_id, observed_at). Use UTC integer microseconds internally. Keep last accepted timestamp and rule counters per host across restarts. Serialize validation against current state using BEGIN IMMEDIATE. Map database contention after a bounded wait to 503. Roll back on any audit failure.
- Retain raw samples for 24 hours, about 5,760 per continuously reporting host. Delete expired rows in batches of 500 at startup and hourly, releasing the lock between batches. Keep incident summaries and audit history independent of raw sample deletion. Use a disposable lab database and destroy it at teardown.
- No sample means unknown. More than 45 seconds since the last observation means stale. Recompute freshness on read, exclude stale hosts from healthy counts and reset consecutive counters after gaps over 45 seconds. Show a stale indicator without resolving an incident. Poll every 15 seconds in lab mode and cancel overlapping requests.
- Three consecutive observations at or above 90% CPU open one high-severity incident per host and rule. Count observations at least 10 seconds apart. Reset the high counter below 90%. Enforce uniqueness with a partial unique index on active incidents. Record the threshold, three values and timestamps with an automatic opening audit event.
- Acknowledgment remains manual. Three consecutive qualifying observations below 80% mark recovery and record it once. Reset the recovery counter at or above 80%. Require fresh, recovered and acknowledged state to resolve manually, otherwise return 409. Revoke recovery if CPU returns to 80% or higher or a gap breaks continuity. The 80–90% band limits repeated alerts around the trigger point.
- Return evidence and a CPU-specific investigation checklist per incident. Refreshing, replaying a sample or restarting must never duplicate an incident or action.

## Operational evidence and release gates

Emit structured events with request ID, outcome, elapsed time and a bounded reason code. Exclude headers, payloads and validation input from responses and logs. Track accepted, rejected, duplicate and dropped counts, ingest latency, stale host count and prune failures. Keep metric labels bounded. Separate process health from collector freshness.

| Test | Required evidence |
| --- | --- |
| Contract and isolation | Synthetic route disabled, cross-mode startup refused, malformed inputs and wrong-host submissions leave the database unchanged. Inspect logs for redaction. |
| Ordering and durability | Concurrent identical posts produce one row. Simulate lost responses, clock skew, restart, database contention and audit failure. Verify rollback and replay behavior. |
| Rule boundaries | At 15-second intervals feed 90, 91, 95, 92. Expect one incident. Acknowledge, then feed 79, 80, 79, 79, 79. Only the last reading permits resolution. Repeat with a 46-second gap and a duplicate. |
| Retention | Advance a fake clock past 24 hours. Verify batch limits and surviving incident evidence. |
| Interface | Test empty, fresh, stale, recovered and offline states at 320, 390, 721, 768 and 1440 px. Confirm synthetic behavior still passes. |
| Integration | CI uses generated fixtures, fake authentication and temporary SQLite only. Check the container serves health, dashboard and JS. On the approved isolated VM record sample timestamps, stop the collector, verify stale state, restart and confirm recovery. |

Rollback by stopping both processes, preserving only sanitized test results, switching back to synthetic mode with the original database and restarting the previous build. Confirm the synthetic health payload and existing audit history. Never open a telemetry database with v0.1.
