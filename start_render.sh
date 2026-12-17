#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

# Render forwards public HTTPS traffic to the Flet port.
export PORT="${PORT:-10000}"
export FLET_SERVER_IP=0.0.0.0
export FLET_SERVER_PORT="$PORT"

python -m uvicorn backend.backend:app \
  --host 127.0.0.1 --port 8000 --workers 1 &
api_pid=$!
web_pid=""

cleanup() {
  if [[ -n "$web_pid" ]]; then
    kill "$web_pid" 2>/dev/null || true
  fi
  kill "$api_pid" 2>/dev/null || true
  wait 2>/dev/null || true
}

trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

ready=false
for ((attempt = 0; attempt < 60; attempt++)); do
  if ! kill -0 "$api_pid" 2>/dev/null; then
    echo "FastAPI exited during startup. Check the logs above." >&2
    exit 1
  fi
  if curl -fsS --max-time 1 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done

if [[ "$ready" != true ]]; then
  echo "FastAPI did not pass its local health check." >&2
  exit 1
fi

echo "FastAPI is ready. Starting Flet."
python -m "${FLET_ENTRY_MODULE:-main}" &
web_pid=$!
wait -n "$api_pid" "$web_pid"