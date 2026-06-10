#!/usr/bin/env bash
set -euo pipefail

# Entrypoint for the API container.
#   1. Wait for Postgres to accept connections.
#   2. Apply Alembic migrations (only the API image owns schema migration).
#   3. Hand off to the CMD (uvicorn).

echo "[api] waiting for postgres at ${POSTGRES_HOST}:${POSTGRES_PORT} ..."
until curl -fsS "http://${POSTGRES_HOST}:${POSTGRES_PORT}" >/dev/null 2>&1 || \
      python -c "import socket,os,sys; s=socket.socket(); s.settimeout(2); s.connect((os.environ['POSTGRES_HOST'], int(os.environ['POSTGRES_PORT']))); s.close()" 2>/dev/null; do
  sleep 1
done

if [ "${RUN_MIGRATIONS_ON_START:-true}" = "true" ]; then
  echo "[api] applying database migrations ..."
  alembic upgrade head
fi

echo "[api] starting: $*"
exec "$@"
