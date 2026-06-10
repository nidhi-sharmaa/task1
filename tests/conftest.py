"""Shared pytest configuration for all tests."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("POSTGRES_DB", os.environ.get("TEST_POSTGRES_DB", "snap"))
os.environ.setdefault("REDIS_DB", os.environ.get("TEST_REDIS_DB", "15"))
os.environ.setdefault("RETRIEVAL_MIN_SCORE", "0.01")
os.environ.setdefault("CELERY_TASK_ALWAYS_EAGER", "true")
os.environ.setdefault("CELERY_TASK_EAGER_PROPAGATES", "true")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: end-to-end stack tests")
