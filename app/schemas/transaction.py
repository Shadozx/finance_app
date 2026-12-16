import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_serializer,
    field_validator,
    model_validator,
)
from pydantic_core import to_jsonable_python

from app.core import AMOUNT_STEP
from app.core.error_codes import FieldErrorCode
from app.models.enums import TransactionKind, TransactionType
from app.schemas.pagination import RecordLimit, decode_cursor, encode_cursor
from app.schemas.validators import (
    MAX_DESCRIPTION_LENGTH,
    MAX_SPLITS,
    amount_validator,
    currency_code_validator,
    field_error,
    validate_date_order,
    validate_end_date_against_start,
)


class TransactionSplitCreate(BaseModel):
    category_id: int | None = None
    amount: Decimal
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION_LENGTH)

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: Decimal) -> Decimal:
        return amount_validator(v)


class TransactionSplitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int | None
    amount: Decimal
    settled_amount: Decimal
    description: str | None

    @field_serializer("amount", "settled_amount")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class TransactionCreate(BaseModel):
    type: TransactionType

    amount: Decimal

    currency_code: str

    settled_amount: Decimal | None = None

    category_id: int | None = None

    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION_LENGTH)

    account_id: int

    date: date

    splits: list[TransactionSplitCreate] | None = Field(None, min_length=2, max_length=MAX_SPLITS)

    @model_validator(mode="after")
    def validate_splits(self):
        if self.splits is None:
            return self

        if self.category_id is not None:
            raise field_error(
                FieldErrorCode.NOT_ALLOWED, "Transaction with splits cannot have its own category"
            )

        if self.amount == 0:
            raise field_error(
                FieldErrorCode.NOT_ALLOWED, "Transaction with zero amount cannot be split"
            )

        return self

    @field_validator("splits")
    @classmethod
    def validate_split_total(
        cls, v: list[TransactionSplitCreate] | None, info: ValidationInfo
    ) -> list[TransactionSplitCreate] | None:
        if v is None:
            return v

        amount = info.data.get("amount")
        # Let model rules report zero amounts or a category paired with splits first.
        if amount is None or amount == 0 or info.data.get("category_id") is not None:
            return v

        total = sum(split.amount for split in v)
        if total != amount:
            raise field_error(
                FieldErrorCode.MUST_MATCH,
                "Split amounts must add up to {amount}, got {total}",
                {"amount": amount, "total": total},
            )
        return v

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: Decimal) -> Decimal:
        return amount_validator(v)

    @field_validator("settled_amount")
    @classmethod
    def validate_settled_amount_if_provided(cls, v: Decimal | None) -> Decimal | None:
        if v is not None:
            return amount_validator(v)
        return v

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code(cls, v: str) -> str:
        return currency_code_validator(v)


class TransactionUpdate(TransactionCreate):
    pass


class TransactionListItem(BaseModel):
    id: int

    amount: Decimal

    type: TransactionType

    kind: TransactionKind

    currency_code: str

    settled_amount: Decimal

    settled_currency_code: str

    category_id: int | None = None

    description: str | None = None

    date: date

    user_id: int

    created_at: datetime

    updated_at: datetime

    account_id: int

    transfer_group_id: UUID | None = None

    counterpart_account_id: int | None = None

    has_splits: bool = False

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("amount", "settled_amount")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class TransactionResponse(TransactionListItem):
    splits: list[TransactionSplitResponse] | None = None


CursorVersion = Literal[1]

CURSOR_VERSION: CursorVersion = 1

# transactions.id is an Integer (int4). asyncpg cannot encode a larger value, so a forged cursor
# with one would reach the client as a 500; this bound turns it into a 422.
MAX_TRANSACTION_ID = 2_147_483_647

# Longest cursor the API reads. A payload is about a hundred characters once encoded; the bound
# keeps an oversized string away from the decoder.
MAX_CURSOR_LENGTH = 256

# Characters of the SHA-256 digest kept in a filters fingerprint. It catches a client that changes
# filters between pages; it is not protection against forgery.
FINGERPRINT_LENGTH = 16

# Fields of TransactionFilters that are not filters. Everything else goes into the fingerprint,
# so a filter added later is covered without touching this set.
NON_FILTER_FIELDS = frozenset({"limit", "cursor"})

# The position of a row in the list: its date and id
TransactionPosition = tuple[date, int]


class TransactionCursor(BaseModel):
    """What a cursor carries: the position of the last row of a page and the filters fingerprint."""

    model_config = ConfigDict(strict=True, extra="forbid")

    v: CursorVersion
    d: date
    i: int = Field(ge=1, le=MAX_TRANSACTION_ID)
    f: str


def filters_fingerprint(values: Mapping[str, Any]) -> str:
    """Hash the filters of a request, ignoring the pagination fields.

    Takes a mapping because it is called with `info.data` while the filters are validated and with
    `model_dump()` when the next cursor is built.
    """
    filters = {key: value for key, value in values.items() if key not in NON_FILTER_FIELDS}
    canonical = json.dumps(to_jsonable_python(filters), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:FINGERPRINT_LENGTH]


class TransactionFilters(BaseModel):
    # Unknown query parameters are rejected: a client still sending `offset` gets a 422
    # instead of the first page again
    model_config = ConfigDict(extra="forbid")

    limit: RecordLimit = 20

    type: TransactionType | None = None

    currency_code: str | None = None

    start_date: date | None = None

    end_date: date | None = None

    category_id: int | None = None

    account_id: int | None = None

    # Keep it the last field: a validator sees only the fields declared above it, and the
    # fingerprint check needs every filter
    cursor: str | None = Field(None, max_length=MAX_CURSOR_LENGTH)

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code_if_provided(cls, v: str | None) -> str | None:
        if v is not None:
            return currency_code_validator(v)
        return v

    @field_validator("end_date")
    @classmethod
    def validate_end_date(cls, v: date | None, info: ValidationInfo) -> date | None:
        return validate_end_date_against_start(v, info, check_dates=validate_date_order)

    @field_validator("cursor")
    @classmethod
    def validate_cursor(cls, v: str | None, info: ValidationInfo) -> str | None:
        if v is None:
            return None

        try:
            payload = decode_cursor(v, TransactionCursor)
        except ValueError:
            raise field_error(FieldErrorCode.INVALID_FORMAT, "Cursor is malformed") from None

        # A filter that failed its own validation is absent from info.data; the fingerprint
        # would differ and the client would get a second, false error
        filter_names = cls.model_fields.keys() - NON_FILTER_FIELDS
        if filter_names <= info.data.keys() and payload.f != filters_fingerprint(info.data):
            raise field_error(
                FieldErrorCode.CURSOR_MISMATCH, "Cursor was issued for different filters"
            )

        return v

    @property
    def cursor_position(self) -> TransactionPosition | None:
        # Decoded a second time on purpose: the field stays the raw string that OpenAPI
        # describes, and the decoding costs microseconds
        if self.cursor is None:
            return None

        payload = decode_cursor(self.cursor, TransactionCursor)
        return payload.d, payload.i

    def cursor_after(self, position: TransactionPosition) -> str:
        """Build the cursor of the page that follows the row at this position.

        The mirror of `cursor_position`: the cursor format lives in this module only.
        """
        last_date, last_id = position

        return encode_cursor(
            TransactionCursor(
                v=CURSOR_VERSION,
                d=last_date,
                i=last_id,
                f=filters_fingerprint(self.model_dump()),
            )
        )
