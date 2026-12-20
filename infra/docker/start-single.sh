#!/usr/bin/env bash
# Entry point of single.Dockerfile: migrate, start the policy service on loopback, then the API.
# If either process exits, the container exits, so the host restarts it instead of serving half an app.
set -euo pipefail

if [[ "${RUN_MIGRATIONS:-true}" == "true" ]]; then
  # One instance only on the free tier, so migrating at start cannot race another instance.
  alembic -c backend/db/alembic.ini upgrade head
  python -m backend.db.seed --if-empty
fi

uvicorn policy_agent.server:app --host 127.0.0.1 --port "${POLICY_PORT}" --no-proxy-headers &
policy=$!

# The API calls the policy service on its first invoice; wait for its agent card so that call never fails.
for _ in $(seq 1 60); do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${POLICY_PORT}/.well-known/agent-card.json', timeout=2)" 2>/dev/null; then
    break
  fi
  kill -0 "$policy" 2>/dev/null || { echo "policy service exited during startup" >&2; exit 1; }
  sleep 1
done

python -m backend.app &
api=$!

trap 'kill -TERM "$policy" "$api" 2>/dev/null || true' TERM INT
status=0
wait -n "$policy" "$api" || status=$?
kill -TERM "$policy" "$api" 2>/dev/null || true
wait || true
exit "$status"
