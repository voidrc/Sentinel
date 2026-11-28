#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

cd "$ROOT"
.venv/bin/python -m sentinel.cli.main bootstrap-admin "$@"
