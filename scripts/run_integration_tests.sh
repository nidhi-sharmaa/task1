#!/usr/bin/env bash
# Run MVP integration tests against a local Docker stack.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "Starting dependencies..."
docker compose up -d postgres redis qdrant minio

echo "Waiting for Postgres..."
until docker compose exec -T postgres pg_isready -U snap >/dev/null 2>&1; do sleep 1; done

export POSTGRES_HOST="${POSTGRES_HOST:-localhost}"
export REDIS_HOST="${REDIS_HOST:-localhost}"
export QDRANT_HOST="${QDRANT_HOST:-localhost}"
export OBJECT_STORAGE_ENDPOINT="${OBJECT_STORAGE_ENDPOINT:-http://localhost:9000}"
export RETRIEVAL_MIN_SCORE="${RETRIEVAL_MIN_SCORE:-0.01}"

python3 -m pytest tests/integration -m integration -v "$@"
