from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

migration_business: ContextVar[UUID | None] = ContextVar("migration_business", default=None)


@contextmanager
def migration_scope(business_id: UUID) -> Iterator[None]:
    token = migration_business.set(business_id)
    try:
        yield
    finally:
        migration_business.reset(token)
