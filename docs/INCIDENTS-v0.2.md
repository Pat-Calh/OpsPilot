# v0.2 increment 3 — CPU incident engine

The isolated loopback lab evaluates accepted samples in timestamp order.
The pure rule is in `backend/incidents.py`; storage schema and migration
are in `backend/storage.py`. Normal synthetic mode is unchanged.

## Rule and transaction

- Open one high-severity incident after three qualifying CPU observations
  at or above 90%, counted at least 10 seconds apart. An intervening
  reading below 90% resets the high streak, even if too close to count.
- A gap greater than 45 seconds resets both streaks. A 45-second gap is
  within the freshness boundary. An active incident is not auto-resolved.
- After opening, three qualifying readings strictly below 80% mark recovery.
  A reading at or above 80%, or a gap greater than 45 seconds, revokes recovery;
  a gap's first low sample can begin a new streak. Each newly attained recovery
  or revocation records one event, not one event per additional reading.
- Acknowledge manually; resolve manually only when acknowledged, recovered,
  and fresh. Freshness is recomputed on reads and resolution attempts.
  A stale host cannot resolve until new, continuous recovery is established.
- Each new accepted sample, rule state, incident update, audit event and
  timestamp watermark commits under the same BEGIN IMMEDIATE transaction.
  Duplicate receipts are returned before evaluating the rule. The database
  also enforces one active incident per host/rule through a partial unique index.
  An audit write failure rolls everything back, including the sample.
- Opening and recovery evidence is copied into the incident and the audit log.
  The 24-hour sample-prune task does not remove evidence or incident history.

## Lab API (local only)

`GET http://127.0.0.1:8010/api/incidents` returns the enrolled opaque alias,
last sample time, freshness (unknown/fresh/stale), incident list and latest
30 audit events. Each incident includes its opening evidence (threshold,
comparison, observed timestamps and CPU percentages), recovery evidence,
CPU-specific checklist and whether resolution is currently allowed.

`POST http://127.0.0.1:8010/api/incidents/{id}/transition` accepts
`{"action":"acknowledge"}` or `{"action":"resolve"}` with application/json.
Invalid transitions return 409, missing incident 404 and database contention
503. The API rejects non-loopback peers, alternate Host headers and foreign
browser origins. [Sign in](ACCESS.md) as an operator or admin and include
`X-OpsPilot: 1` for writes. Only admins receive audit events. The collector
token is exclusively for ingestion. Only use in the isolated VM.
Audit rows are durable, not tamper-proof.

The lab database advances to schema version 2 transactionally, retains existing
version 1 samples and watermark, but initializes rule streaks empty. It does
not retrospectively open incidents from telemetry accepted before the upgrade.
Synthetic databases remain at schema version 1 and cannot be opened as lab
databases, or vice versa. The former lab build refuses the newer schema.
Rollback by discarding the disposable lab database, not downgrading it.

## Verification

Run the existing Python suites with generated fixtures, not actual workstation
readings. Cases cover threshold and cadence boundaries, reboot/restart
persistence, concurrent duplicate receipts, uniqueness, recovery revocation,
stale resolution guards, retention, migration, operator locality, contention
and injected audit-write failures. The existing collector integration test
continues to verify lost receipts are replay-safe. See the [dashboard checks](../README.md#browser-checks) for fixture-based browser coverage. The isolated VM exercise remains a separate follow-up.
