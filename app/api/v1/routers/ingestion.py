"""Ingestion endpoints: upload a document and poll its version status."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_contract_id, get_db
from app.integrations.redis.client import distributed_lock
from app.models.document import DocumentVersion
from app.schemas.ingestion import DeleteDocumentResponse, UploadResponse, VersionStatusResponse
from app.services.documents.delete import DocumentNotFoundError, delete_document
from app.services.indexing.service import purge_points
from app.services.ingestion.service import get_or_create_upload_source, intake
from app.workers.tasks.ingestion import ingest_document

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
def upload_document(
    file: UploadFile = File(...),
    external_id: str | None = Form(
        default=None,
        description="Stable logical id for the document; defaults to the filename.",
    ),
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> UploadResponse:
    """Upload -> Queue. Idempotent on content: identical re-uploads are no-ops,
    changed content creates a new version (the chain supersedes the old one)."""
    data = file.file.read()
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file")

    filename = file.filename or "upload.bin"
    source_item_id = external_id or filename

    source = get_or_create_upload_source(db, contract_id)

    # Serialise concurrent uploads of the same logical document.
    lock_name = f"ingest:{contract_id}:{source.id}:{source_item_id}"
    with distributed_lock(lock_name):
        result = intake(
            db,
            contract_id=contract_id,
            source_id=source.id,
            source_item_id=source_item_id,
            filename=filename,
            data=data,
            mime_type=file.content_type,
        )

    queued = False
    if result.needs_processing:
        ingest_document.delay(str(result.version_id))
        queued = True

    return UploadResponse(
        document_id=result.document_id,
        version_id=result.version_id,
        content_hash=result.content_hash,
        status=_version_status(db, result.version_id),
        is_new_version=result.is_new_version,
        is_duplicate=result.is_duplicate,
        queued=queued,
    )


@router.get("/versions/{version_id}", response_model=VersionStatusResponse)
def get_version_status(
    version_id: uuid.UUID,
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> DocumentVersion:
    version = db.get(DocumentVersion, version_id)
    if version is None or version.contract_id != contract_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    return version


@router.delete("/documents/{document_id}", response_model=DeleteDocumentResponse)
def remove_document(
    document_id: uuid.UUID,
    contract_id: uuid.UUID = Depends(get_contract_id),
    db: Session = Depends(get_db),
) -> DeleteDocumentResponse:
    """Soft-delete a document and purge its vectors from Qdrant."""
    try:
        result = delete_document(db, contract_id=contract_id, document_id=document_id)
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    purge_points(result.contract_id, result.stale_point_ids)
    return DeleteDocumentResponse(
        document_id=result.document_id,
        deleted=True,
        vectors_purged=len(result.stale_point_ids),
    )


def _version_status(db: Session, version_id: uuid.UUID):
    version = db.get(DocumentVersion, version_id)
    return version.status
