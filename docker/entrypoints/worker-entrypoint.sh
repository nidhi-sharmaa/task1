#!/usr/bin/env bash
set -euo pipefail

# Entrypoint for Celery worker / beat containers.
# Workers NEVER run migrations — the API image is the single migration owner.
# Workers only wait for their broker (Redis) before starting.

echo "[worker] waiting for redis at ${REDIS_HOST}:${REDIS_PORT} ..."
until python -c "import socket,os; s=socket.socket(); s.settimeout(2); s.connect((os.environ['REDIS_HOST'], int(os.environ['REDIS_PORT']))); s.close()" 2>/dev/null; do
  sleep 1
done

echo "[worker] starting: $*"
exec "$@"
