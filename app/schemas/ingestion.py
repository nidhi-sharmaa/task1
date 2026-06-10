"""Pydantic schemas for the ingestion API."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import VersionStatus


class UploadResponse(BaseModel):
    document_id: uuid.UUID
    version_id: uuid.UUID
    content_hash: str
    status: VersionStatus
    is_new_version: bool
    is_duplicate: bool
    queued: bool


class VersionStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    contract_id: uuid.UUID
    version_no: int | None
    content_hash: str
    status: VersionStatus
    markdown_storage_key: str | None
    normalized_storage_key: str | None
    superseded_by_id: uuid.UUID | None
    superseded_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class DeleteDocumentResponse(BaseModel):
    document_id: uuid.UUID
    deleted: bool
    vectors_purged: int
