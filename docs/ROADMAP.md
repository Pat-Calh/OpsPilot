# Engineering roadmap

## 0.1 — Local foundation
- Synthetic host inventory, incident lifecycle and persistent audit events.
- React/TypeScript dashboard, FastAPI service, SQLite.
- Repeatable tests, npm lockfile, container recipe and CI workflow.
- Acceptance: locally build and test, then verify the CI workflow in a private GitHub repository.

## 0.2 — Telemetry
- Create a read-only Python collector in a disposable environment.
- Authenticate and validate telemetry, add timestamps and retention.
- Add structured logging, metrics and a testable incident threshold.

## 0.3 — AI investigation
- Retrieve runbooks, generate structured hypotheses with evidence references.
- Build a synthetic incident evaluation set and quantify accuracy and cost.
- No agent writes to hosts; model output is untrusted.

## 0.4 — Security and remediation
- Authenticate users; authorize incident operations. Add tamper-resistant audit evidence.
- Allowlisted simulated remediation with explicit approvals, dry-run, timeout and rollback.
- Add secret, code, dependency, IaC and image scans with reviewable policies.

## 0.5 — Delivery
- Azure staging infrastructure through Terraform; remote state and least privilege.
- OIDC federation rather than long-lived cloud credentials.
- Publish versioned images, deploy staging, smoke test; production requires separate approval.
- Confirm budget, identity, permissions and public exposure before creating resources.

## 0.6 — Reliability
- Instrument service behavior; define SLI/SLO and validate alerts under simulated faults.
- Establish incident runbooks, rollback procedures and restore tests.
- Record measurements with reproducible methodology, not invented claims.
