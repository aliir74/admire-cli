#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync ruff check --select ANN001,ANN002,ANN003,ANN201,ANN202,ANN204,ANN205,ANN206,ANN401 .
uv run --no-sync ty check --error-on-warning .
uv run --no-sync pytest --cov=src --cov-branch --cov-report=term-missing --cov-fail-under=100
uv run --no-sync python - <<'PYTHON'
from subprocess import run
from tempfile import TemporaryDirectory

with TemporaryDirectory() as out:
    run(["uv", "build", "--wheel", "--out-dir", out], check=True)
PYTHON
