# syntax=docker/dockerfile:1

# Celery worker / beat image. Reuses the same dependency closure as the API
# but ships a worker-oriented entrypoint and no inbound HTTP port.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install ".[workers]"

FROM base AS runtime
RUN useradd --create-home --uid 10001 appuser
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY . .
COPY docker/entrypoints/worker-entrypoint.sh /usr/local/bin/worker-entrypoint.sh
RUN chmod +x /usr/local/bin/worker-entrypoint.sh && chown -R appuser:appuser /srv/app

USER appuser

# Liveness via celery inspect ping against the running worker.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD celery -A app.workers.celery_app.celery inspect ping -d "celery@$HOSTNAME" || exit 1

ENTRYPOINT ["worker-entrypoint.sh"]
CMD ["celery", "-A", "app.workers.celery_app.celery", "worker", "--loglevel=INFO"]
