"""Declarative base for Lexis models (ADR 0018).

Models use typed columns, so pyright checks attribute names and types:

    class ApiKey(Base):
        __tablename__ = "api_keys"
        id: Mapped[int] = mapped_column(primary_key=True)
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Deterministic constraint and index names, so migrations (#38) can refer to them by name
# (Postgres would otherwise invent names, and dropping a constraint needs its name).
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
