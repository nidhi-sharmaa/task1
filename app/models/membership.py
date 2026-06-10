"""ContractMembership — user ↔ contract with role; the scope-check authority."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import ContractScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.types import pg_enum
from app.models.enums import MembershipRole, MembershipStatus

if TYPE_CHECKING:
    from app.models.contract import Contract
    from app.models.user import User


class ContractMembership(
    UUIDPrimaryKeyMixin, TimestampMixin, ContractScopedMixin, Base
):
    __tablename__ = "contract_memberships"
    __table_args__ = (
        UniqueConstraint("contract_id", "user_id", name="uq_contract_memberships_contract_user"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[MembershipRole] = mapped_column(
        pg_enum(MembershipRole, "membership_role"), nullable=False
    )
    status: Mapped[MembershipStatus] = mapped_column(
        pg_enum(MembershipStatus, "membership_status"),
        nullable=False,
        default=MembershipStatus.ACTIVE,
        server_default=MembershipStatus.ACTIVE.value,
    )

    contract: Mapped["Contract"] = relationship(back_populates="memberships")
    user: Mapped["User"] = relationship(back_populates="memberships")
