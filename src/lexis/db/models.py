"""Every Lexis model, imported in one place so `metadata` is complete (ADR 0019).

Alembic's autogenerate and the drift test compare the database against this `metadata`; a
model that isn't imported here would be invisible to both. Add new model modules below.
"""

from lexis.auth.models import ApiKey, UsageEvent
from lexis.db.base import Base

metadata = Base.metadata

__all__ = ["ApiKey", "UsageEvent", "metadata"]
