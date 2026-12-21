"""Add api_keys.monthly_quota, a per-key override of the default monthly quota (issue #43).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21

Nullable, no default: existing keys keep the default from settings (metadata-only change). The
CHECK constraint scans the table under a lock to validate it: instant at this size (see 0002).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("monthly_quota", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_api_keys_monthly_quota_positive"), "api_keys", "monthly_quota > 0"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_api_keys_monthly_quota_positive"), "api_keys", type_="check")
    op.drop_column("api_keys", "monthly_quota")
