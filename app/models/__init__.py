"""SQLAlchemy ORM models. Every domain entity is contract-scoped.

Importing this package registers all models on ``Base.metadata`` so Alembic
autogenerate and ``create_all`` see the full schema.
"""

from app.db.base import Base
from app.models.audit import AuditEvent
from app.models.chunk import Chunk, ChunkVector
from app.models.contract import Contract
from app.models.document import Document, DocumentElement, DocumentVersion
from app.models.drafting import Draft, Review, Template
from app.models.membership import ContractMembership
from app.models.retrieval import Answer, AnswerCitation, EvidenceItem, PromptRun
from app.models.ingestion import IngestionRunEvent, SyncRunEvent
from app.models.source import Source, SyncRun
from app.models.user import User

__all__ = [
    "Base",
    "Contract",
    "User",
    "ContractMembership",
    "Source",
    "SyncRun",
    "SyncRunEvent",
    "IngestionRunEvent",
    "Document",
    "DocumentVersion",
    "DocumentElement",
    "Chunk",
    "ChunkVector",
    "PromptRun",
    "EvidenceItem",
    "Answer",
    "AnswerCitation",
    "Template",
    "Draft",
    "Review",
    "AuditEvent",
]
