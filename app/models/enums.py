"""Enumerated values shared across models.

Stored as CHECK-constrained VARCHAR (see ``pg_enum``); member *values* are the
strings persisted in the database.
"""

from __future__ import annotations

import enum


class ContractStatus(str, enum.Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class MembershipRole(str, enum.Enum):
    OWNER = "owner"
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class MembershipStatus(str, enum.Enum):
    INVITED = "invited"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class SourceType(str, enum.Enum):
    UPLOAD = "upload"
    WEB = "web"
    S3 = "s3"
    CONNECTOR = "connector"


class SyncStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class SyncTrigger(str, enum.Enum):
    SCHEDULED = "scheduled"
    MANUAL = "manual"


class ElementType(str, enum.Enum):
    TITLE = "title"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST = "list"
    LIST_ITEM = "list_item"
    TABLE = "table"
    IMAGE = "image"
    FIGURE = "figure"
    CAPTION = "caption"
    CODE = "code"
    EMAIL_HEADER = "email_header"
    EMAIL_BODY = "email_body"
    EMAIL_ATTACHMENT = "email_attachment"
    SLIDE_TEXT = "slide_text"
    FOOTNOTE = "footnote"
    METADATA = "metadata"
    SUMMARY = "summary"
    OTHER = "other"


class EvidenceReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class IngestionState(str, enum.Enum):
    """Fine-grained ingestion pipeline states (logged in ingestion_run_events)."""

    QUEUED = "queued"
    FETCHING = "fetching"
    STORED_ORIGINAL = "stored_original"
    HASHING = "hashing"
    EXISTING_VERSION_DETECTED = "existing_version_detected"
    PARSING_MARKITDOWN = "parsing_markitdown"
    PARSING_UNSTRUCTURED = "parsing_unstructured"
    OCR_REQUIRED = "ocr_required"
    OCR_RUNNING = "ocr_running"
    NORMALIZED = "normalized"
    ELEMENTS_EXTRACTED = "elements_extracted"
    CHUNKING = "chunking"
    CHUNKED = "chunked"
    EMBEDDING = "embedding"
    EMBEDDED = "embedded"
    FTS_INDEXING = "fts_indexing"
    VECTOR_INDEXING = "vector_indexing"
    INDEXED = "indexed"
    VALIDATION_RUNNING = "validation_running"
    COMPLETED = "completed"
    COMPLETED_NO_CHANGE = "completed_no_change"
    QUARANTINED = "quarantined"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VersionStatus(str, enum.Enum):
    """Lifecycle of a document_version through the ingestion pipeline."""

    PENDING = "pending"
    PARSING = "parsing"
    CHUNKED = "chunked"
    EMBEDDING = "embedding"
    INDEXING = "indexing"
    COMPLETE = "complete"
    SUPERSEDED = "superseded"
    FAILED = "failed"


class VectorStatus(str, enum.Enum):
    PENDING = "pending"
    INDEXED = "indexed"
    STALE = "stale"
    FAILED = "failed"


class PromptKind(str, enum.Enum):
    QA = "qa"
    DRAFT = "draft"
    SUMMARIZE = "summarize"


class PromptStatus(str, enum.Enum):
    CREATED = "created"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AnswerType(str, enum.Enum):
    GROUNDED = "grounded"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class DraftStatus(str, enum.Enum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReviewSubject(str, enum.Enum):
    DRAFT = "draft"
    ANSWER = "answer"


class ReviewDecision(str, enum.Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    CHANGES_REQUESTED = "changes_requested"
