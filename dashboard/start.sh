#!/bin/bash
# Public foreground launcher for the migrated dashboard.
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

if [ ! -f "$DIR/config.json" ]; then
  cp "$DIR/config.example.json" "$DIR/config.json"
fi

export ENV_DASHBOARD_HOST="${ENV_DASHBOARD_HOST:-127.0.0.1}"
exec "${PYTHON:-python3}" "$DIR/server.py"
