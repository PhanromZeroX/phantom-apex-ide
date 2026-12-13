#!/usr/bin/env bash
# Start Apex daemon in background (Codespaces / Linux / Render shell)
cd "$(dirname "$0")/../.." || exit 1
nohup python3 level6/city/apex_daemon.py > /tmp/apex-daemon.log 2>&1 &
echo "apex daemon starting pid $! — curl localhost:${PORT:-8765}/health"
