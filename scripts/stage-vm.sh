#!/usr/bin/env bash
# Prepare a fresh guest checkout while downloads are available. No enrollment here.
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  --plan) ;;
  --stage)
    # This guard catches accidental runs. It cannot establish VM isolation.
    [[ $(uname -s) == Linux && $EUID != 0 && ! -e .venv && ! -L .venv ]] ||
      { echo "Use a fresh checkout as a non-root Linux guest user." >&2; exit 1; }
    ;;
  *) echo 'Usage: bash scripts/stage-vm.sh --plan | --stage' >&2; exit 2 ;;
esac

mode=$1
run() {
  printf '%q ' "$@"
  printf '\n'
  if [[ $mode == --stage ]]; then "$@"; fi
}

run python3.12 -m venv .venv
run .venv/bin/python scripts/install_test_env.py
run npm --prefix frontend ci
run npm --prefix frontend test
run npm --prefix frontend run build
run go -C agent-go vet ./...
run go -C agent-go test -count=1 ./...
run .venv/bin/python -m unittest discover -s backend/tests
run .venv/bin/python -m unittest discover -s collector/tests
# Go resolves relative output paths inside agent-go after -C.
run go -C agent-go build -o ../.venv/bin/opspilot-agent .
