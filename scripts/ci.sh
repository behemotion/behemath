#!/usr/bin/env bash
# Every check behemath has, in order. "CI passes" means this script exits 0 (spec 10).
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy
uv run lint-imports
uv run pytest
uv run beheaxi conformance behemath
