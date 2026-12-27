# Python dependencies and clean installs

Run commands from the repository root with Python 3.12. Use a new virtual
environment to check a clean install. An existing environment can hide a
missing dependency because pip leaves unrelated packages installed.

## What belongs where

| Purpose | Edit these inputs | Generated lock |
| --- | --- | --- |
| API and Docker | `backend/requirements.in` | `backend/requirements.txt` |
| API test client | `backend/requirements-test.in` | `backend/requirements-test.txt` |
| Python collector and build tools | `collector/pyproject.toml`, `collector/requirements-build.in` | `collector/requirements.txt` |

FastAPI is a direct dependency. It brings in Starlette, a transitive
dependency. The lock records both versions and acceptable file hashes.
The generator resolves the API first, then constrains later sets to the
same versions of shared packages so they can coexist during testing.

FastAPI exposes Starlette's TestClient. With the versions locked here,
the client prefers `httpx2` and warns when it falls back to `httpx`.
The collector imports `httpx` directly for delivery. Both clients belong
in the combined test environment. Neither belongs in the dashboard image.

## Development and tests

Windows PowerShell, using a fresh example environment under the ignored
`.venv` directory (use a new name for each clean check)

```powershell
py -3.12 -m venv .venv/clean
.\.venv\clean\Scripts\Activate.ps1
```

Linux

```sh
python3.12 -m venv .venv/clean
. .venv/clean/bin/activate
```

Then on either platform

```sh
python scripts/install_test_env.py
python -W error -m unittest backend.tests.test_dependencies
python -m unittest discover -s backend/tests -v
python -m unittest discover -s collector/tests -v
```

The dependency tests check direct pins and exercise the synthetic health
endpoint against temporary SQLite storage. Treating warnings as errors
makes a return of the deprecated test client visible immediately.

## Collector only

In a separate, activated Python 3.12 environment, install from the repo root.
These commands build the package locally without starting collection.

```sh
python -m pip install --require-hashes --only-binary=:all: -r collector/requirements.txt
python -m pip install --no-index --no-deps --no-build-isolation ./collector
python -m pip check
```

The first command verifies downloaded wheels. The second uses the locked
setuptools already installed and builds the local Git source without fetching
another build environment or dependency set. Git review covers that source.
`pip check` checks declared dependency compatibility. It cannot verify behavior.

## Reviewing a dependency update

1. Edit the direct input in the table. For a transitive update, use a
   temporary constraint in the relevant input during regeneration, then
   remove it and regenerate again to verify the selected version still fits.
2. With `uv` on PATH (generated here with 0.13.15), run
   `python scripts/lock_python.py`. Existing compatible pins are normally
   retained. Review all three lock diffs for unexpected changes.
3. Repeat the clean tests above. If a hash fails, check the package version,
   source and wheel before accepting new hashes. If pip cannot find a wheel,
   check Python version and platform support.
4. Commit the inputs and generated files together. For Dependabot, check
   which environment actually imports the package. PR #24 targets the old
   backend httpx pin. Review the collector update in #23 independently and
   regenerate its lock if accepted.

## CI and Docker

The Linux `backend` job runs both suites. The `windows-install` job checks
a fresh install and the dependency tests. The `container` job builds the
runtime image, checks imports and starts the synthetic server for a smoke test.
To reproduce the build and package check on a Docker host, run

```sh
docker build --no-cache -t opspilot:check .
docker run --rm opspilot:check python -m pip check
```

Keep the Python 3.12 base image until a separate upgrade passes the full
matrix. The container check failed on the proposed 3.15 image in PR #20.
The check summary alone does not identify the cause.
