# Concept: ORMs, async sessions, the unit of work and repositories

- **First used in:** issue #37 · `src/lexis/db/`, ADR 0018

## In one sentence

The ORM maps rows to typed Python objects; a session collects changes into one transaction (the unit of
work) that you commit explicitly; repositories keep queries out of endpoints.

## The problem it solves

Hand-written SQL scattered through endpoints is hard to test, easy to make inconsistent, and loses type
information. Writes that span several steps must succeed or fail together.

## How it works

**Mapping.** A model class describes a table; `Mapped[int]` columns let pyright check attribute names and
types:

```python
class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
```

**The session (unit of work).** `session.add(obj)` stages a change; `flush()` sends pending SQL inside the
current transaction (ids get assigned, constraint errors surface) without committing; `commit()` makes it
permanent; `rollback()` discards everything since the transaction began.

```text
add(a) → add(b) → flush() → (more work) → commit()     all or nothing
                                └─ error → rollback()
```

**Async specifics.** Each `await` can yield to other requests, so one session must never be shared between
concurrent tasks (one per request). Async sessions can't lazy-load attributes behind your back; after
commit, objects would be "expired" and reloading needs an `await`, hence `expire_on_commit=False`.

**Repositories.** A class per aggregate with methods like `by_public_id()`. They receive the session and
never commit, so the caller can combine several calls into one atomic commit.

**Who commits, and when.** Lexis commits explicitly in the code that changes data. The session dependency
only rolls back on errors and closes, and does so *before* the response is sent
(`Depends(get_session, scope="function")`). With FastAPI's default scope, cleanup runs after the response:
a commit failure there would be invisible to the client, who already got a 200.

## How Lexis uses it

`SessionDep` → repository → `await session.commit()`. Tested with a fake session that records events:
`endpoint → close → response 200`, and on failure `endpoint → rollback → close → response 500`.

## Pitfalls

- Auto-committing in a dependency: hidden writes, and possibly after the response.
- Sharing one session across `asyncio.gather` tasks.
- Forgetting `commit()`: the data silently disappears when the session closes.
- Expecting lazy loading in async code.

## Interview check

- *What's the unit of work pattern?* Collect changes, apply them in one transaction, commit or roll back.
- *`flush` vs `commit`?* Flush sends SQL inside the transaction; commit ends it durably.
- *Why repositories?* Testable queries in one place; callers own transactions.

## Further reading

- SQLAlchemy 2 ORM quickstart: https://docs.sqlalchemy.org/en/20/orm/quickstart.html
- asyncio extension: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- FastAPI dependencies with yield (scope): https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/
