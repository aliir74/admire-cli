#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync ruff check --select ANN001,ANN002,ANN003,ANN201,ANN202,ANN204,ANN205,ANN206 src
uv run --no-sync ty check src
uv run --no-sync pytest --cov=src --cov-branch --cov-report=term-missing --cov-fail-under=100
uv build --wheel --out-dir "$(mktemp -d)"
