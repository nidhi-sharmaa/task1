"""S3-compatible object storage client (MinIO/S3) for raw + processed artifacts.

Keys are always contract-prefixed so a contract's blobs live under a single
namespace:

    {contract_id}/{document_id}/{version_id}/original/{content_hash}{ext}
    {contract_id}/{document_id}/{version_id}/markdown/content.md
    {contract_id}/{document_id}/{version_id}/normalized/content.json
"""

from __future__ import annotations

import uuid
from functools import lru_cache

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from app.core.config import settings


class ObjectStorage:
    def __init__(self) -> None:
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.object_storage_endpoint,
            aws_access_key_id=settings.object_storage_access_key,
            aws_secret_access_key=settings.object_storage_secret_key,
            region_name=settings.object_storage_region,
            use_ssl=settings.object_storage_use_ssl,
            config=Config(signature_version="s3v4"),
        )
        self._bucket = settings.object_storage_bucket

    def ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self._client.get_object(Bucket=self._bucket, Key=key)
        return resp["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False


# --- Key builders -----------------------------------------------------------

def _prefix(contract_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID) -> str:
    return f"{contract_id}/{document_id}/{version_id}"


def original_key(
    contract_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    content_hash: str,
    extension: str = "",
) -> str:
    ext = extension if extension.startswith(".") or not extension else f".{extension}"
    return f"{_prefix(contract_id, document_id, version_id)}/original/{content_hash}{ext}"


def markdown_key(contract_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID) -> str:
    return f"{_prefix(contract_id, document_id, version_id)}/markdown/content.md"


def normalized_key(contract_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID) -> str:
    return f"{_prefix(contract_id, document_id, version_id)}/normalized/content.json"


@lru_cache
def get_object_storage() -> ObjectStorage:
    return ObjectStorage()
