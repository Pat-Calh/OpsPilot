# OpsPilot disposable Linux VM review

This is a plan for [issue #9](https://github.com/Pat-Calh/OpsPilot/issues/9). No live exercise has been performed. Record the tested commit and the review decision before starting the collector.

## Before the exercise

- [ ] Use a new disposable Linux guest in VMware Workstation. Keep the Windows host, WSL and any existing personal VMs out of the experiment.
- [ ] Stage the reviewed source and dependencies before enrollment. Build the UI, install the Python backend dependencies and build the Go agent inside the guest. Run the fixture suites first.
- [ ] Disconnect the guest network adapter. Disable shared folders, clipboard sharing, drag and drop, USB passthrough and port forwarding. Work from the guest console. Confirm only loopback is needed.
- [ ] Take a clean snapshot before creating any token or database. Keep production credentials and GitHub credentials out of the guest.
- [ ] Use an unprivileged guest account and a new private directory outside the checkout. Generate a fresh random token inside the guest. Use a regular file with mode 0600 owned by the process user. Never display the token or pass it as a command argument.
- [ ] Confirm the alias is disposable, the lab database path is new, and the synthetic database is separate. Review teardown below before opting in.

## Stage the guest while online

Use a fresh checkout in a subdirectory such as `~/OpsPilot`. Use a guest with
a local browser and two terminal windows. A minimal Ubuntu Server installation
needs a graphical environment and browser for the dashboard exercise. Prepare
Python 3.12 with venv, Node 22 with npm, Go 1.23 or newer, Git and curl.
In Bash at the repository root, check the commit against the reviewed revision.

```bash
git status --short
git rev-parse HEAD
bash scripts/stage-vm.sh --plan
```

Expect a clean tree. The plan prints commands without executing them.
In the disposable guest only, run `bash scripts/stage-vm.sh --stage`.
This installs dependencies, builds React, tests generated inputs and
builds the Linux binary in `.venv/bin`. If a step fails, stop and inspect
the first error. Retry from a fresh checkout. The script never starts
the agent. Finish the isolation checklist and take the clean snapshot now.

## Exercise after approval

**Terminal A** — From the guest checkout, create a new private directory.
If it already exists, stop and check the snapshot. The command chain stops
on error. The token goes directly into a new file and stays out of shell history.

```bash
source scripts/vm-env.sh &&
mkdir -m 700 "$HOME/.opspilot-lab" &&
.venv/bin/python - <<'PY'
import os
import secrets
from pathlib import Path

with Path(os.environ["OPSPILOT_SECRET_FILE"]).open("x") as token:
    token.write(secrets.token_urlsafe(32))
PY
```

Check the token mode is 600 and the owner is your guest user. Then start
FastAPI in the foreground. It initializes the separate lab database.

```bash
stat -c '%a %U' "$OPSPILOT_SECRET_FILE"
.venv/bin/python -m backend.telemetry
```

**Terminal B** — From the same checkout, load the same paths and check
that health returns `"status":"ok"` and `"mode":"lab"` before continuing.

```bash
source scripts/vm-env.sh
curl --noproxy '*' -fsS http://127.0.0.1:8010/api/health
```

Run `.venv/bin/python -m backend.auth --lab` once and choose a disposable
login. Sign in inside the guest and record the empty dashboard first.
Only after approval, start the Go agent in terminal B with the following
one-command opt-in. The settings file alone never opts in.

```bash
OPSPILOT_COLLECTOR_LAB=1 .venv/bin/opspilot-agent
```

Use Ctrl+C in B to simulate an agent outage. Leave A running. Repeat the
agent command in B for the restart check. Record results below.

Run the API and one collector as separate processes inside the guest. Follow the [lab setup](../README.md#live-telemetry-dashboard) and [Go enrollment instructions](../agent-go/README.md#isolated-linux-vm-only). Keep the browser in the guest on http://127.0.0.1:8010/. The Windows preview on port 8001 cannot validate this exercise.

| Action | Expected result | Observed result |
| --- | --- | --- |
| Start the API alone | Health reports lab mode. Freshness is unknown and the charts are empty. | Pending |
| Start the enrolled Go agent | At least two distinct UTC observations arrive about 15 seconds apart. All three percentages are in range. | Pending |
| Stop only the agent | API remains healthy. More than 45 seconds after the last sample, the next dashboard poll shows stale. | Pending |
| Restart only the agent | The timestamp advances and freshness returns. A fresh sample alone does not prove CPU recovery. | Pending |
| Check the generated incident fixtures | Three qualifying highs open one incident. Three qualifying lows establish recovery. Acknowledgment and fresh recovery are required to resolve. | Pending |
| Inspect logs locally | Outcome labels stay bounded. No tokens, headers, sample bodies or identifying host details appear. | Pending |

Record only the commit, elapsed times, sanitized UTC timestamps, outcome counts and pass/fail notes. Keep fixture evidence separate from live observations. The API counters are process-local. Do not infer counts from health or claim production monitoring coverage.

## Teardown and rollback

Stop the collector first and confirm the API remains reachable. Stop the API. Retain only sanitized results. Discard the guest and any snapshots containing secrets or lab data, or revert to the clean pre-enrollment snapshot and confirm the runtime files are gone. Confirm the original synthetic server reports synthetic mode and retains its prior audit history. Never point the demo at the lab database.
