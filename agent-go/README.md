# OpsPilot Go agent

This standalone Linux program sends three percentages to the existing Python API. The Python collector is still available. Choose one collector per enrolled alias so two processes do not advance the same incident rule.

## Reading the code

1. [main_linux.go](main_linux.go) checks lab enrollment and opens the private token file. Its Linux filename suffix keeps the real sampler out of Windows builds.
2. [metrics.go](metrics.go) converts counters to percentages. For example, if the CPU accumulates 100 ticks in a second and spends 40 idle and 10 waiting for I/O, 50 ticks were busy. The reported CPU usage is 50%. Memory uses MemAvailable. Root disk usage excludes reserved space from the capacity available to ordinary users.
3. [agent.go](agent.go) schedules a reading every 15 seconds. The Go context carries a deadline so a slow HTTP request cannot consume the next interval. A sample gets one UUID and at most three delivery attempts. HTTP 201 and 200 both end delivery successfully. See [delivery semantics](../collector/README.md#delivery-semantics).
4. [The Python compatibility test](../backend/tests/test_go_contract.py) posts the same Go-generated sample twice and verifies a single chart point. Python and SQLite still own every incident decision.

## Safe local checks

Use Go 1.23 or newer. Run these commands from the repository root with the Python backend environment active and Go on PATH.

```sh
go -C agent-go test -v ./...
python -m unittest backend.tests.test_go_contract -v
```

The tests substitute generated counters, fake HTTP responses and a temporary SQLite database. The Python test skips if Go is unavailable. Linux CI also tests credential file permissions and builds the executable. No third-party Go packages are required.

## Isolated Linux VM only

Do not start the agent on a developer workstation. Live verification remains pending approval of the disposable VM exercise. The opt-in flag cannot detect a VM.

Inside that approved environment, build with `go -C agent-go build -o opspilot-agent .`. Run as a non-root user with the [same enrollment settings](../collector/README.md#planned-disposable-linux-vm-exercise-approval-pending) as the Python collector. Keep the token outside the repository. The only destination is `http://127.0.0.1:8010/api/v1/telemetry`. Proxy inheritance and redirects are disabled.

To switch back, stop the Go process before starting the Python collector. The backend and database need no migration.
