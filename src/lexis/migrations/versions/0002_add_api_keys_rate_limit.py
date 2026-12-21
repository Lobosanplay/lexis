"""Add api_keys.rate_limit, a per-key override of the default rate limit (issue #42).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21

Nullable, no default: existing keys keep the default from settings. Adding a nullable column
without a default is metadata-only in Postgres (no table rewrite). The CHECK constraint is
validated by scanning the table under a lock: instant here (tens of rows). On a large table,
add it `NOT VALID` and `VALIDATE CONSTRAINT` separately, which doesn't block writes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("rate_limit", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_api_keys_rate_limit_positive"), "api_keys", "rate_limit > 0"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_api_keys_rate_limit_positive"), "api_keys", type_="check")
    op.drop_column("api_keys", "rate_limit")
