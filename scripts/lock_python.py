"""Regenerate the Python 3.12 wheel locks from the repository root with uv."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_lock(output, *sources):
    # Universal resolution keeps Windows-only requirements behind markers.
    subprocess.run([
        "uv", "pip", "compile", "--python-version", "3.12", "--universal",
        "--generate-hashes", "--no-build", "--no-annotate", "--no-header",
        "--no-progress", "--quiet", "--output-file", output, *sources,
    ], cwd=ROOT, check=True)


if __name__ == "__main__":
    compile_lock("backend/requirements.txt", "backend/requirements.in")
    # Shared transitive packages must agree across all three environments.
    compile_lock("backend/requirements-test.txt", "backend/requirements-test.in",
                 "-c", "backend/requirements.txt")
    compile_lock("collector/requirements.txt", "collector/pyproject.toml",
                 "collector/requirements-build.in", "-c", "backend/requirements.txt",
                 "-c", "backend/requirements-test.txt")
