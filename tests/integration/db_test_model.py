"""A test-only table and repository for exercising the database layer before real tables exist
(issue #37). It has its own metadata, so it never appears in Lexis migrations (#38).
"""

from sqlalchemy import MetaData, String, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from lexis.db.base import NAMING_CONVENTION
from lexis.db.repository import Repository


class TestBase(DeclarativeBase):
    __test__ = False  # not a pytest test class
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Note(TestBase):
    __tablename__ = "test_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)


class NoteRepository(Repository):
    async def add(self, slug: str) -> Note:
        note = Note(slug=slug)
        self.session.add(note)
        await self.session.flush()  # assigns the id; the caller decides when to commit
        return note

    async def count(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(Note)) or 0
