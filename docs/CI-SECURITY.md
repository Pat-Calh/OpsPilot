# How to read OpsPilot's security checks

Imagine a pull request that updates FastAPI in [backend/requirements.in](../backend/requirements.in) and regenerates the [Python locks](PYTHON-DEPENDENCIES.md). The backend tests tell you whether signing in and resolving an incident still work. Trivy checks the packages actually installed in the image. CodeQL examines how the application uses data. Gitleaks checks whether someone committed a credential during the change.

## Follow a pull request

Open the pull request's **Checks** tab. Select a job and expand the first failing step. You can also open [Actions](https://github.com/Pat-Calh/OpsPilot/actions) and choose the run matching your commit.

| Check | What runs | What to look for |
| --- | --- | --- |
| [CI → backend](../.github/workflows/ci.yml) | Go vet, tests and build, Python compilation, backend and collector tests | The first failing test and expected versus actual result. The Go binary is compiled without starting a collector. |
| CI → windows-install | Install the locked wheels and build the local collector in a fresh Python 3.12 environment | Look for missing Windows wheels, hash failures or a TestClient transport mismatch. This new job is separate from the existing required checks. |
| CI → frontend | Install from the lockfile, run unit tests, build React and run [Chromium checks](../README.md#browser-checks) | Check the failing step and viewport. Failure screenshots expire after seven days. |
| CI → container | After both jobs pass, build `opspilot:ci`, smoke-test HTTP and scan the same image with Trivy | Check which step failed. A failed build or smoke test means the scanner did not run. |
| [Security → Gitleaks](../.github/workflows/security.yml) | Fetch full history and scan Git changes with matching values redacted | The rule, file and commit. Removing a line in a later commit leaves earlier history intact. |
| Security → CodeQL | Separate jobs analyze Python, JavaScript/TypeScript, Go and Actions workflows | Review the [code scanning alerts](https://github.com/Pat-Calh/OpsPilot/security/code-scanning) even when analysis succeeds. |
| [Dependabot](../.github/dependabot.yml) | Weekly version checks for Actions, Docker, npm, both Python manifests and Go modules | Review release notes, changed manifests, lockfiles and test results on each proposed update. |

Both workflows also run on pushes to `main`, on manual dispatch and on Mondays. Scheduled scans can catch a newly disclosed vulnerability even when nobody has edited the repository. The schedules use UTC. Dependency updates run separately from the two workflows.

## Read the YAML

- **`on`** selects events. A normal pull request runs with the permissions GitHub grants that event. The workflows do not use `pull_request_target` to execute contributor code.
- **`permissions`** gives the token read access to repository contents. Only CodeQL requests permission to publish security events. Checkout disables persisted credentials so later Git commands do not inherit the checkout token.
- **`needs`** orders jobs. Backend and frontend run independently. The container job waits for both. Security analysis runs independently so you can still get feedback if a test fails.
- **`matrix`** repeats the CodeQL job for each language. The Go job compiles the agent after initialization. Other jobs use source analysis without a build. With `fail-fast: false`, one failed language does not cancel the rest.
- **`concurrency`** cancels a superseded run for the same Git ref. **`timeout-minutes`** caps each job's runtime.
- **`set -euo pipefail`** makes Bash stop on command failures, unset variables and failed pipeline stages. A bad archive checksum stops the job before extraction.

## Decide what a failure means

**Trivy** scans the final Linux image using the runner's local Docker engine. The final stage contains Python and built UI assets. The Node build environment and separate Go and Python collectors are outside this image. A scan cannot establish that every project dependency is safe.

The policy uses `--severity HIGH,CRITICAL --ignore-unfixed --exit-code 1`. A matching finding with a published fix fails the job. Lower severities and issues without fixes are outside this gate. A clean result applies only to this filter.

For example, if a row lists a Python library, compare its installed and fixed versions. Check whether it comes from a direct requirement or a transitive dependency. For an OS package, inspect the runtime base image in the [Dockerfile](../Dockerfile). Update the relevant dependency, rebuild and rerun tests. A scanner database download error means the scan is incomplete. Investigate the download before changing any dependency.

**Gitleaks** fails on detected secrets. Keep the value out of PRs, screenshots and tickets. For a genuine credential, revoke or rotate it first. Identify affected commits and coordinate cleanup with the repository owner. Full-history scans may flag the original commit again. For a confirmed false positive, document the evidence and use the narrowest reviewed exception. Never commit a real token to test this workflow.

**CodeQL** can finish successfully and report a vulnerability. Open the alert and follow the path from input to the affected operation. Confirm the context, fix the underlying problem and add a regression test. Re-run analysis. If an upload conflicts with GitHub's default setup, review the existing settings before switching to the advanced workflow. Keep a single active CodeQL configuration.

**Dependabot** proposes version updates after the configuration reaches the default branch. The limit of three open version PRs applies to each configured entry. This YAML does not enable repository-level Dependabot alerts, automatic security updates or auto-merge. Check those settings separately. A Go module with no third-party dependencies may produce no routine library updates.

## Practice locally

From the repository root with actionlint and Gitleaks on PATH, run these read-only checks. The first validates workflow syntax. The second checks committed history, and the third covers pending changes to the workflow directory.

```powershell
actionlint .github/workflows/ci.yml .github/workflows/security.yml
gitleaks git --redact=100 --log-opts="--all" .
gitleaks dir --redact=100 .github
```

With Docker and Trivy available, reproduce the image policy without launching the container.

```powershell
docker build -t opspilot:ci .
trivy image --image-src docker --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 opspilot:ci
```

## Maintain the pins

1. A full commit ID after `uses:` selects the exact Action code. The trailing version comment is a human-readable label. Confirm both against the publisher's release before accepting an update. Keep CodeQL initialization and analysis on the same commit.
2. Gitleaks and Trivy are downloaded directly. Dependabot does not maintain the shell URLs or checksums. Check the [Gitleaks releases](https://github.com/gitleaks/gitleaks/releases) and [Trivy releases](https://github.com/aquasecurity/trivy/releases). Select the Linux x64 archive used by the Ubuntu runner.
3. Verify the archive against the publisher's release digest. Update the URL and SHA-256 together. A Windows ZIP has a different digest. A mismatch is a reason to stop and inspect the source.
4. Open a PR, run the checks and compare findings before merging. Revert an incompatible pin through a reviewed change. Never bypass the checksum to get a green run.

## Branch protection rollout

Workflow files provide checks. The repository's rules decide whether those checks block a merge. This change does not modify GitHub settings.

1. Run a PR and verify the actual job names. Resolve any initial scan failures first.
2. In repository **Settings → Rules → Rulesets**, review existing rules for `main`. Target the default branch with a pull-request requirement and required status checks. Choose the observed backend, frontend, container, Gitleaks and CodeQL job names from GitHub Actions. Trivy is a step of the container job.
3. For a solo portfolio, requiring a second person's approval can prevent your own PRs from merging. Choose a review count that matches your collaborators. Check whether a separate code-scanning rule is needed to block new alerts by severity.
4. Verify with a small documentation PR. Confirm pending checks block a merge and successful checks clear the requirement. If a renamed job remains pending, compare the configured name with the actual run.

## References

- [GitHub CodeQL advanced setup](https://docs.github.com/en/code-security/code-scanning/creating-an-advanced-setup-for-code-scanning/configuring-advanced-setup-for-code-scanning)
- [Dependabot configuration options](https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference)
- [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
- [Gitleaks CLI](https://github.com/gitleaks/gitleaks) and [Trivy container image scanning](https://trivy.dev/latest/docs/target/container_image/)
