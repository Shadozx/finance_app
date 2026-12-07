from typing import Generic, TypeVar

from pydantic import BaseModel, Field

MAX_RECORD_PAGE_SIZE = 100

# Upper bound for the `offset` of every offset-paginated list the app owns itself. The session list
# is not covered: its bound comes from sessionwarden (MAX_SESSION_PAGE_OFFSET). A value beyond the
# bigint range is rejected by asyncpg and would reach the client as a 500; this bound turns it into
# a 422. It is far deeper than any real paging, so do not tighten it without checking how deep
# clients actually page.
MAX_PAGE_OFFSET = 1_000_000

T = TypeVar("T")


class RecordPagination(BaseModel):
    """Pagination for record lists (transactions, budgets): small pages, growing data."""

    limit: int = Field(20, ge=1, le=MAX_RECORD_PAGE_SIZE)
    offset: int = Field(0, ge=0, le=MAX_PAGE_OFFSET)


class Page(BaseModel, Generic[T]):
    items: list[T]
    limit: int
    offset: int
    has_more: bool
