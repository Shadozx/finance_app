from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.error_codes import FieldErrorCode
from app.models import AccountType
from app.schemas import AccountCreate, AccountUpdate
from app.schemas.validators import MAX_AMOUNT

ACCOUNT_NAME = "Monobank"
CURRENCY_CODE = "UAH"
CREDIT_LIMIT = Decimal("5000.00")
NO_CREDIT_LIMIT = Decimal("0")
NEGATIVE_CREDIT_LIMIT = Decimal("-0.01")
THREE_PLACES_CREDIT_LIMIT = Decimal("5000.001")
OVER_MAX_CREDIT_LIMIT = MAX_AMOUNT + Decimal("0.01")
UNKNOWN_TYPE = "CRYPTO"
# How the bounds messages name the credit limit instead of the default "Amount"
CREDIT_LIMIT_NAME = "Credit limit"
# Pydantic's own error type for a required field left out
MISSING = "missing"
# Pydantic's own error type for a value outside an enum
ENUM = "enum"


class TestAccountCreate:
    def test_without_credit_limit_defaults_to_zero(self):
        account = AccountCreate(
            name=ACCOUNT_NAME, type=AccountType.BANK, currency_code=CURRENCY_CODE
        )

        assert account.credit_limit == NO_CREDIT_LIMIT

    def test_without_type_raises_missing(self):
        with pytest.raises(ValidationError) as exc_info:
            AccountCreate(name=ACCOUNT_NAME, currency_code=CURRENCY_CODE)

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [(("type",), MISSING)]

    @pytest.mark.parametrize("account_type", [AccountType.BANK, AccountType.OTHER])
    def test_credit_limit_accepted_for_non_cash_type(self, account_type: AccountType):
        account = AccountCreate(
            name=ACCOUNT_NAME,
            type=account_type,
            currency_code=CURRENCY_CODE,
            credit_limit=CREDIT_LIMIT,
        )

        assert account.credit_limit == CREDIT_LIMIT

    def test_cash_without_credit_limit_accepted(self):
        account = AccountCreate(
            name=ACCOUNT_NAME,
            type=AccountType.CASH,
            currency_code=CURRENCY_CODE,
            credit_limit=NO_CREDIT_LIMIT,
        )

        assert account.type == AccountType.CASH

    def test_cash_with_credit_limit_raises_not_allowed(self):
        with pytest.raises(ValidationError) as exc_info:
            AccountCreate(
                name=ACCOUNT_NAME,
                type=AccountType.CASH,
                currency_code=CURRENCY_CODE,
                credit_limit=CREDIT_LIMIT,
            )

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [
            (("credit_limit",), FieldErrorCode.NOT_ALLOWED)
        ]

    @pytest.mark.parametrize(
        "credit_limit, code",
        [
            pytest.param(NEGATIVE_CREDIT_LIMIT, FieldErrorCode.GREATER_THAN_EQUAL, id="negative"),
            pytest.param(
                THREE_PLACES_CREDIT_LIMIT, FieldErrorCode.DECIMAL_MAX_PLACES, id="three_places"
            ),
            pytest.param(OVER_MAX_CREDIT_LIMIT, FieldErrorCode.LESS_THAN_EQUAL, id="over_max"),
        ],
    )
    def test_credit_limit_out_of_bounds_raises_validation_error(
        self, credit_limit: Decimal, code: FieldErrorCode
    ):
        with pytest.raises(ValidationError) as exc_info:
            AccountCreate(
                name=ACCOUNT_NAME,
                type=AccountType.BANK,
                currency_code=CURRENCY_CODE,
                credit_limit=credit_limit,
            )

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [
            (("credit_limit",), code)
        ]
        assert exc_info.value.errors()[0]["msg"].startswith(CREDIT_LIMIT_NAME)

    def test_unknown_type_with_credit_limit_raises_one_error(self):
        """The type error alone: without a valid type the credit limit rule is skipped."""
        with pytest.raises(ValidationError) as exc_info:
            AccountCreate(
                name=ACCOUNT_NAME,
                type=UNKNOWN_TYPE,
                currency_code=CURRENCY_CODE,
                credit_limit=CREDIT_LIMIT,
            )

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [(("type",), ENUM)]


class TestAccountUpdate:
    def test_without_credit_limit_raises_missing(self):
        with pytest.raises(ValidationError) as exc_info:
            AccountUpdate(name=ACCOUNT_NAME, type=AccountType.BANK)

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [
            (("credit_limit",), MISSING)
        ]

    def test_without_type_raises_missing(self):
        with pytest.raises(ValidationError) as exc_info:
            AccountUpdate(name=ACCOUNT_NAME, credit_limit=NO_CREDIT_LIMIT)

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [(("type",), MISSING)]

    def test_cash_with_credit_limit_raises_not_allowed(self):
        with pytest.raises(ValidationError) as exc_info:
            AccountUpdate(name=ACCOUNT_NAME, type=AccountType.CASH, credit_limit=CREDIT_LIMIT)

        assert [(e["loc"], e["type"]) for e in exc_info.value.errors()] == [
            (("credit_limit",), FieldErrorCode.NOT_ALLOWED)
        ]
