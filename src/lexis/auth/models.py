"""Tables for API keys and their usage (issue #38, ADR 0019).

Schema changes go through migrations in `lexis/migrations/versions/` (a contract test fails if
these models and the migrations drift apart).
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from lexis.db.base import Base


class ApiKey(Base):
    """A client credential. Keys are revoked, never deleted, so usage history stays intact."""

    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("rate_limit > 0", name="rate_limit_positive"),
        CheckConstraint("monthly_quota > 0", name="monthly_quota_positive"),
    )

    # Internal only: never shown to clients (they see `public_id`).
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # The visible part of `lx_<public_id>_<secret>`, used to look the key up (#39).
    public_id: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    # HMAC-SHA256 of the secret (32 bytes, #39). The secret itself is never stored.
    secret_hash: Mapped[bytes] = mapped_column(LargeBinary(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Requests per rate-limit window for this key; NULL = LEXIS_RATE_LIMIT_REQUESTS (ADR 0023).
    rate_limit: Mapped[int | None]
    # Texts per UTC month for this key; NULL = LEXIS_QUOTA_TEXTS_PER_MONTH (ADR 0024).
    monthly_quota: Mapped[int | None]


class UsageEvent(Base):
    """One processed request, the durable record behind quotas (#43)."""

    __tablename__ = "usage_events"
    __table_args__ = (
        CheckConstraint("texts >= 0", name="texts_non_negative"),
        # Monthly usage per key: WHERE api_key_id = ? AND occurred_at >= ? (#43).
        Index("ix_usage_events_api_key_id_occurred_at", "api_key_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # RESTRICT: deleting a key that has usage fails instead of erasing its history.
    api_key_id: Mapped[int] = mapped_column(ForeignKey("api_keys.id", ondelete="RESTRICT"))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    route: Mapped[str] = mapped_column(String(200))  # route template, never the raw path
    texts: Mapped[int]  # the quota unit
    status: Mapped[int] = mapped_column(SmallInteger)
    request_id: Mapped[str] = mapped_column(String(128))
