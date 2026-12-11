#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
uv run --extra speech --extra local-images app.py
