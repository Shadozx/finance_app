import base64
import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.error_codes import FieldErrorCode
from app.models import TransactionType
from app.schemas import TransactionCreate, TransactionFilters
from app.schemas.pagination import MAX_RECORD_PAGE_SIZE
from app.schemas.transaction import (
    CURSOR_VERSION,
    FINGERPRINT_LENGTH,
    MAX_CURSOR_LENGTH,
    MAX_TRANSACTION_ID,
    filters_fingerprint,
)

CURSOR_DATE = date(2026, 8, 20)
CURSOR_ID = 42
# Pydantic's own code for an unknown field: it is not in FieldErrorCode, the validators never raise it
EXTRA_FORBIDDEN = "extra_forbidden"
CHARS_OUTSIDE_ALPHABET = "****"


def cursor_for(filters: TransactionFilters, **payload_overrides) -> str:
    payload = {
        "v": CURSOR_VERSION,
        "d": CURSOR_DATE.isoformat(),
        "i": CURSOR_ID,
        "f": filters_fingerprint(filters.model_dump()),
        **payload_overrides,
    }
    return raw_cursor(json.dumps(payload).encode())


def raw_cursor(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def assert_single_error(error: ValidationError, loc: tuple[str, ...], code: str) -> None:
    errors = error.errors()

    assert len(errors) == 1
    assert errors[0]["loc"] == loc
    assert errors[0]["type"] == code


class TestTransactionCreate:
    def test_without_splits_success(self):
        t = TransactionCreate(
            type=TransactionType.EXPENSE,
            amount=Decimal("1000.00"),
            currency_code="UAH",
            category_id=7,
            account_id=1,
            date=date(2026, 8, 20),
        )
        assert t.splits is None
        assert t.category_id == 7

    def test_with_splits_success(self):
        t = TransactionCreate(
            type=TransactionType.EXPENSE,
            amount=Decimal("1000.00"),
            currency_code="UAH",
            account_id=1,
            date=date(2026, 8, 20),
            splits=[
                {"category_id": 7, "amount": Decimal("800.00"), "description": "Groceries"},
                {"category_id": 12, "amount": Decimal("200.00"), "description": "Household"},
            ],
        )
        assert len(t.splits) == 2
        assert t.category_id is None
        assert t.splits[0].description == "Groceries"

    def test_split_without_category_allowed(self):
        t = TransactionCreate(
            type=TransactionType.EXPENSE,
            amount=Decimal("1000.00"),
            currency_code="UAH",
            account_id=1,
            date=date(2026, 8, 20),
            splits=[
                {"category_id": None, "amount": Decimal("600.00")},
                {"category_id": 7, "amount": Decimal("400.00")},
            ],
        )
        assert t.splits[0].category_id is None

    def test_splits_with_own_category_raises(self):
        with pytest.raises(ValidationError, match="cannot have its own category"):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                category_id=7,
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("800.00")},
                    {"category_id": 12, "amount": Decimal("200.00")},
                ],
            )

    def test_splits_sum_below_amount_mismatch(self):
        with pytest.raises(ValidationError, match="must add up to"):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("800.00")},
                    {"category_id": 12, "amount": Decimal("100.00")},
                ],
            )

    def test_splits_sum_above_amount_mismatch(self):
        with pytest.raises(ValidationError, match="must add up to"):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("800.00")},
                    {"category_id": 12, "amount": Decimal("300.00")},
                ],
            )

    def test_splits_sum_off_by_one_cent_mismatch(self):
        with pytest.raises(ValidationError, match="must add up to"):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("800.00")},
                    {"category_id": 12, "amount": Decimal("199.99")},
                ],
            )

    def test_single_split_raises(self):
        with pytest.raises(ValidationError):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[{"category_id": 7, "amount": Decimal("1000.00")}],
            )

    def test_empty_splits_raises(self):
        with pytest.raises(ValidationError):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[],
            )

    def test_fifty_splits_allowed(self):
        t = TransactionCreate(
            type=TransactionType.EXPENSE,
            amount=Decimal("50.00"),
            currency_code="UAH",
            account_id=1,
            date=date(2026, 8, 20),
            splits=[{"category_id": 7, "amount": Decimal("1.00")} for _ in range(50)],
        )
        assert len(t.splits) == 50

    def test_too_many_splits_raises(self):
        with pytest.raises(ValidationError):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("51.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[{"category_id": 7, "amount": Decimal("1.00")} for _ in range(51)],
            )

    def test_negative_split_amount_raises(self):
        with pytest.raises(ValidationError):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("1100.00")},
                    {"category_id": 12, "amount": Decimal("-100.00")},
                ],
            )

    def test_split_description_too_long_raises(self):
        with pytest.raises(ValidationError):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("1000.00"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("800.00"), "description": "x" * 1025},
                    {"category_id": 12, "amount": Decimal("200.00")},
                ],
            )

    def test_zero_amount_with_splits_raises(self):
        with pytest.raises(ValidationError, match="zero amount"):
            TransactionCreate(
                type=TransactionType.EXPENSE,
                amount=Decimal("0"),
                currency_code="UAH",
                account_id=1,
                date=date(2026, 8, 20),
                splits=[
                    {"category_id": 7, "amount": Decimal("0")},
                    {"category_id": 12, "amount": Decimal("0")},
                ],
            )

    def test_zero_amount_without_splits_allowed(self):
        t = TransactionCreate(
            type=TransactionType.EXPENSE,
            amount=Decimal("0"),
            currency_code="UAH",
            category_id=7,
            account_id=1,
            date=date(2026, 8, 20),
        )
        assert t.amount == Decimal("0")


class TestTransactionFilters:
    def test_without_cursor_success(self):
        filters = TransactionFilters()

        assert filters.cursor is None
        assert filters.cursor_position is None

    def test_cursor_position_success(self):
        filters = TransactionFilters()
        cursor = cursor_for(filters)

        assert TransactionFilters(cursor=cursor).cursor_position == (CURSOR_DATE, CURSOR_ID)

    def test_cursor_kept_as_given_success(self):
        cursor = cursor_for(TransactionFilters())

        assert TransactionFilters(cursor=cursor).cursor == cursor

    def test_unknown_field_raises(self):
        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(offset=0)

        assert_single_error(exc_info.value, ("offset",), EXTRA_FORBIDDEN)

    def test_limit_above_max_raises(self):
        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(limit=MAX_RECORD_PAGE_SIZE + 1)

        assert_single_error(exc_info.value, ("limit",), FieldErrorCode.LESS_THAN_EQUAL)

    @pytest.mark.parametrize(
        "cursor",
        [
            pytest.param(
                cursor_for(TransactionFilters())[:10]
                + CHARS_OUTSIDE_ALPHABET
                + cursor_for(TransactionFilters())[10:],
                id="char_outside_alphabet",
            ),
            pytest.param("A" * 5, id="length_remainder_one"),
            pytest.param("є" * 8, id="non_ascii"),
            pytest.param("", id="empty"),
            pytest.param(raw_cursor(b"not json"), id="not_json"),
            pytest.param(raw_cursor(b"[1, 2, 3]"), id="json_of_another_shape"),
            pytest.param(raw_cursor(b"\xff\xfe"), id="not_utf8"),
            pytest.param(cursor_for(TransactionFilters(), extra=1), id="extra_key"),
            pytest.param(
                cursor_for(TransactionFilters(), v=CURSOR_VERSION + 1), id="other_version"
            ),
            pytest.param(cursor_for(TransactionFilters(), i=str(CURSOR_ID)), id="id_as_string"),
            pytest.param(cursor_for(TransactionFilters(), i=0), id="id_zero"),
            pytest.param(
                cursor_for(TransactionFilters(), i=MAX_TRANSACTION_ID + 1), id="id_above_max"
            ),
            pytest.param(cursor_for(TransactionFilters(), d="2026-13-45"), id="corrupted_date"),
            pytest.param(cursor_for(TransactionFilters(), f=1), id="fingerprint_not_string"),
        ],
    )
    def test_cursor_malformed_raises_invalid_format(self, cursor: str):
        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(cursor=cursor)

        assert_single_error(exc_info.value, ("cursor",), FieldErrorCode.INVALID_FORMAT)

    def test_cursor_id_at_max_success(self):
        cursor = cursor_for(TransactionFilters(), i=MAX_TRANSACTION_ID)

        assert TransactionFilters(cursor=cursor).cursor_position == (
            CURSOR_DATE,
            MAX_TRANSACTION_ID,
        )

    def test_cursor_too_long_raises(self):
        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(cursor="A" * (MAX_CURSOR_LENGTH + 1))

        assert_single_error(exc_info.value, ("cursor",), FieldErrorCode.STRING_TOO_LONG)

    @pytest.mark.parametrize(
        "issued_for, requested",
        [
            pytest.param({"type": TransactionType.EXPENSE}, {}, id="filter_dropped"),
            pytest.param({}, {"type": TransactionType.EXPENSE}, id="filter_added"),
            pytest.param(
                {"type": TransactionType.EXPENSE},
                {"type": TransactionType.INCOME},
                id="filter_changed",
            ),
            pytest.param({"category_id": 7}, {"category_id": 8}, id="category_changed"),
            pytest.param(
                {"start_date": date(2026, 8, 1)},
                {"start_date": date(2026, 8, 2)},
                id="start_date_changed",
            ),
        ],
    )
    def test_cursor_of_other_filters_raises_cursor_mismatch(
        self, issued_for: dict, requested: dict
    ):
        cursor = cursor_for(TransactionFilters(**issued_for))

        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(cursor=cursor, **requested)

        assert_single_error(exc_info.value, ("cursor",), FieldErrorCode.CURSOR_MISMATCH)

    def test_cursor_with_other_limit_success(self):
        cursor = cursor_for(TransactionFilters(limit=10))

        filters = TransactionFilters(limit=50, cursor=cursor)

        assert filters.cursor_position == (CURSOR_DATE, CURSOR_ID)

    def test_cursor_with_currency_code_in_other_case_success(self):
        cursor = cursor_for(TransactionFilters(currency_code="UAH"))

        filters = TransactionFilters(currency_code="uah", cursor=cursor)

        assert filters.currency_code == "UAH"
        assert filters.cursor_position == (CURSOR_DATE, CURSOR_ID)

    def test_cursor_with_invalid_filter_raises_only_the_filter_error(self):
        cursor = cursor_for(TransactionFilters(currency_code="UAH"))

        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(currency_code="UA", cursor=cursor)

        assert_single_error(exc_info.value, ("currency_code",), FieldErrorCode.INVALID_FORMAT)

    def test_cursor_with_end_before_start_raises_only_the_filter_error(self):
        cursor = cursor_for(TransactionFilters())

        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(
                start_date=date(2026, 8, 20), end_date=date(2026, 8, 1), cursor=cursor
            )

        assert_single_error(exc_info.value, ("end_date",), FieldErrorCode.END_BEFORE_START)

    def test_malformed_cursor_with_invalid_filter_raises_both_errors(self):
        with pytest.raises(ValidationError) as exc_info:
            TransactionFilters(currency_code="UA", cursor="A" * 5)

        assert [error["loc"] for error in exc_info.value.errors()] == [
            ("currency_code",),
            ("cursor",),
        ]


class TestFiltersFingerprint:
    def test_same_filters_same_fingerprint(self):
        filters = TransactionFilters(type=TransactionType.EXPENSE, category_id=7)

        assert filters_fingerprint(filters.model_dump()) == filters_fingerprint(
            filters.model_dump()
        )

    def test_length(self):
        assert len(filters_fingerprint(TransactionFilters().model_dump())) == FINGERPRINT_LENGTH

    def test_ignores_limit_and_cursor(self):
        plain = TransactionFilters()
        paged = TransactionFilters(limit=50, cursor=cursor_for(plain))

        assert filters_fingerprint(paged.model_dump()) == filters_fingerprint(plain.model_dump())

    def test_ignores_key_order(self):
        values = {"category_id": 7, "account_id": 3}

        assert filters_fingerprint(values) == filters_fingerprint(dict(reversed(values.items())))

    def test_counts_a_filter_that_is_not_known_yet(self):
        values = TransactionFilters().model_dump()

        assert filters_fingerprint({**values, "new_filter": 1}) != filters_fingerprint(values)

    @pytest.mark.parametrize(
        "changed",
        [
            pytest.param({"type": TransactionType.INCOME}, id="type"),
            pytest.param({"currency_code": "USD"}, id="currency_code"),
            pytest.param({"start_date": date(2026, 8, 1)}, id="start_date"),
            pytest.param({"end_date": date(2026, 8, 1)}, id="end_date"),
            pytest.param({"category_id": 7}, id="category_id"),
            pytest.param({"account_id": 3}, id="account_id"),
        ],
    )
    def test_changes_with_each_filter(self, changed: dict):
        plain = TransactionFilters()

        assert filters_fingerprint(TransactionFilters(**changed).model_dump()) != (
            filters_fingerprint(plain.model_dump())
        )
