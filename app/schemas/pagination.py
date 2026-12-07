import base64
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, Field

MAX_RECORD_PAGE_SIZE = 100

# Page size of the record lists, shared by the offset and the cursor pagination
RecordLimit = Annotated[int, Field(ge=1, le=MAX_RECORD_PAGE_SIZE)]

# Upper bound for the `offset` of every offset-paginated list the app owns itself. The session list
# is not covered: its bound comes from sessionwarden (MAX_SESSION_PAGE_OFFSET). A value beyond the
# bigint range is rejected by asyncpg and would reach the client as a 500; this bound turns it into
# a 422. It is far deeper than any real paging, so do not tighten it without checking how deep
# clients actually page.
MAX_PAGE_OFFSET = 1_000_000

T = TypeVar("T")
CursorModel = TypeVar("CursorModel", bound=BaseModel)


class RecordPagination(BaseModel):
    """Pagination for record lists (budgets): small pages, growing data."""

    limit: RecordLimit = 20
    offset: int = Field(0, ge=0, le=MAX_PAGE_OFFSET)


class Page(BaseModel, Generic[T]):
    items: list[T]
    limit: int
    offset: int
    has_more: bool


class CursorPage(BaseModel, Generic[T]):
    items: list[T]
    limit: int
    # None means the last page
    next_cursor: str | None


def encode_cursor(payload: BaseModel) -> str:
    """Turn a cursor payload into an opaque URL-safe string."""
    raw = payload.model_dump_json().encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_cursor(cursor: str, model: type[CursorModel]) -> CursorModel:
    """Turn a cursor string back into its payload.

    Raises ValueError for anything that is not a cursor of this model: binascii.Error,
    the error for non-ASCII input and pydantic.ValidationError are all its subclasses.
    Turning that into a field error is up to the schema that owns the field.
    """
    padded = cursor + "=" * (-len(cursor) % 4)
    # urlsafe_b64decode has no `validate` and silently drops characters outside the alphabet
    raw = base64.b64decode(padded, altchars=b"-_", validate=True)
    # JSON mode, so that a strict model accepts a date written as a string
    return model.model_validate_json(raw)
