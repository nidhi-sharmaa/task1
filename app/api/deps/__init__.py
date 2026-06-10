"""Reusable FastAPI dependencies (auth, contract resolution, pagination).

Authentication is added in a later phase; for now the contract scope is taken
from the ``X-Contract-Id`` header and validated against existing contracts.
"""

from __future__ import annotations

import uuid
from typing import Iterator

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.contract import Contract


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_contract_id(
    x_contract_id: uuid.UUID = Header(..., alias="X-Contract-Id"),
    db: Session = Depends(get_db),
) -> uuid.UUID:
    contract = db.get(Contract, x_contract_id)
    if contract is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Contract not found"
        )
    return x_contract_id
