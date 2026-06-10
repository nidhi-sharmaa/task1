"""Unit tests for ingestion state machine transitions."""

from __future__ import annotations

import pytest

from app.models.enums import IngestionState
from app.services.ingestion.state_machine import InvalidStateTransition, validate_transition


def test_valid_forward_transitions():
    validate_transition(IngestionState.QUEUED, IngestionState.STORED_ORIGINAL)
    validate_transition(IngestionState.HASHING, IngestionState.PARSING_MARKITDOWN)
    validate_transition(IngestionState.CHUNKED, IngestionState.EMBEDDING)
    validate_transition(IngestionState.INDEXED, IngestionState.VALIDATION_RUNNING)


def test_invalid_backward_transition():
    with pytest.raises(InvalidStateTransition):
        validate_transition(IngestionState.COMPLETED, IngestionState.PARSING_MARKITDOWN)


def test_none_current_allows_initial():
    validate_transition(None, IngestionState.QUEUED)
