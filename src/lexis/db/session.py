"""One database session per request (ADR 0018).

    @router.post("/things")
    async def create(session: SessionDep) -> ...:
        thing = await ThingRepository(session).add(...)
        await session.commit()   # explicit: the code that changes data commits

Rules:
- The dependency never commits. Writes are committed explicitly by the code that makes them.
- On any exception the session is rolled back; it is always closed.
- `scope="function"`: that cleanup runs *before* the response is sent. FastAPI's default
  ("request") would run it after, when a failure can no longer change what the client got.
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False: objects stay readable after commit (e.g. to build the response)
    # instead of triggering a lazy reload, which async sessions can't do implicitly.
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    session: AsyncSession = request.app.state.sessionmaker()
    try:
        yield session
    except BaseException:
        await session.rollback()
        raise
    finally:
        await session.close()


SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]
