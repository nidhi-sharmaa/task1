"""Content hashing utilities (content-addressed idempotency).

Re-exports from ``identity`` for backward compatibility.
"""

from app.services.ingestion.identity import sha256_bytes, sha256_text

__all__ = ["sha256_bytes", "sha256_text"]
