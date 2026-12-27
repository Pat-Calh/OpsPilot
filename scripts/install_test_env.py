"""Install the three locked dependency sets in a Python 3.12 virtual environment."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pip(*args):
    subprocess.run([sys.executable, "-m", "pip", *args], check=True, cwd=ROOT)


if __name__ == "__main__":
    if sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 12):
        raise SystemExit("Run this script with your Python 3.12 virtual environment.")
    # Resolve the locks together so conflicting shared dependencies stop the install.
    pip("install", "--require-hashes", "--only-binary=:all:",
        "-r", "backend/requirements.txt", "-r", "backend/requirements-test.txt",
        "-r", "collector/requirements.txt")
    # The local source is tracked by Git. Build with the locked setuptools above.
    pip("install", "--no-index", "--no-deps", "--no-build-isolation", "./collector")
    pip("check")
