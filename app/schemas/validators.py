import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, LiteralString, cast

from pydantic import Field, ValidationInfo
from pydantic_core import PydanticCustomError
from sessionwarden import (
    MAX_PASSWORD_LENGTH,
    is_supported_email,
    normalize_email,
    normalize_password,
    password_length,
)

from app.core import AMOUNT_SCALE, AMOUNT_STEP, MAX_AMOUNT
from app.core.auth import MIN_PASSWORD_LENGTH
from app.core.error_codes import FieldErrorCode
from app.models.enums import AccountType

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]+$")

MAX_DATE_RANGE_DAYS = 365

MAX_DESCRIPTION_LENGTH = 1024

MAX_NAME_LENGTH = 100

# Shared by transactions and templates so the two limits cannot drift apart
MAX_SPLITS = 50

# Record ids are Integer (int4) columns. asyncpg cannot encode a larger value, so an id beyond
# this bound would reach the client as a 500; the bound turns it into a 422.
MAX_RECORD_ID = 2_147_483_647

# The id of a record as the API accepts it: in a path, a request body, a filter or a cursor
RecordId = Annotated[int, Field(ge=1, le=MAX_RECORD_ID)]


def field_error(
    code: FieldErrorCode,
    message: LiteralString,
    context: dict[str, Any] | None = None,
) -> PydanticCustomError:
    # Enum members are compile-time constants, which is what LiteralString protects
    return PydanticCustomError(cast(LiteralString, code.value), message, context)


def name_validator(name: str, entity: str) -> str:
    name = name.strip()

    if len(name) < 1:
        raise field_error(
            FieldErrorCode.STRING_TOO_SHORT,
            "{entity} name must be at least 1 character",
            {"entity": entity},
        )

    if len(name) > MAX_NAME_LENGTH:
        raise field_error(
            FieldErrorCode.STRING_TOO_LONG,
            "{entity} name must be less than {max_length} characters",
            {"entity": entity, "max_length": MAX_NAME_LENGTH},
        )

    return name


def password_max_length_validator(password: str) -> str:
    # Counted on the form that gets hashed. password_length does not normalize a string too long
    # to be a password at all, which would hold up the event loop for a body of megabytes.
    # The only rule for a password being checked rather than set: strength rules
    # may tighten later and must not lock out existing users
    if password_length(password) > MAX_PASSWORD_LENGTH:
        raise field_error(
            FieldErrorCode.STRING_TOO_LONG,
            "Password must be at most {max_length} characters",
            {"max_length": MAX_PASSWORD_LENGTH},
        )

    return normalize_password(password)


def password_validator(password: str) -> str:
    # Normalized and capped first, so the minimum counts the form that gets hashed
    password = password_max_length_validator(password)

    if len(password) < MIN_PASSWORD_LENGTH:
        raise field_error(
            FieldErrorCode.STRING_TOO_SHORT,
            "Password must be at least {min_length} characters",
            {"min_length": MIN_PASSWORD_LENGTH},
        )

    return password


def email_address_validator(email: str) -> str:
    # Runs after EmailStr has checked the syntax; this narrows it to what the users table stores
    email = normalize_email(email)

    if not is_supported_email(email):
        raise field_error(
            FieldErrorCode.INVALID_FORMAT,
            "Email address must contain only ASCII letters, digits and symbols",
        )

    return email


def username_validator(username: str) -> str:
    username = username.strip()

    if len(username) < 3:
        raise field_error(FieldErrorCode.STRING_TOO_SHORT, "Username must be at least 3 characters")

    if len(username) > 50:
        raise field_error(
            FieldErrorCode.STRING_TOO_LONG, "Username must be less than 50 characters"
        )

    if not USERNAME_PATTERN.match(username):
        raise field_error(
            FieldErrorCode.STRING_PATTERN_MISMATCH,
            "Username can only contain letters, numbers and underscores",
        )

    return username


def amount_validator(amount: Decimal, *, value_name: str = "Amount") -> Decimal:
    if not amount.is_finite():
        raise field_error(
            FieldErrorCode.FINITE_NUMBER,
            "{value_name} must be a finite number",
            {"value_name": value_name},
        )

    if amount < 0:
        raise field_error(
            FieldErrorCode.GREATER_THAN_EQUAL,
            "{value_name} cannot be negative",
            {"value_name": value_name},
        )

    if amount != amount.quantize(AMOUNT_STEP):
        raise field_error(
            FieldErrorCode.DECIMAL_MAX_PLACES,
            "{value_name} cannot have more than {decimal_places} decimal places",
            {"value_name": value_name, "decimal_places": AMOUNT_SCALE},
        )

    if amount > MAX_AMOUNT:
        raise field_error(
            FieldErrorCode.LESS_THAN_EQUAL,
            "{value_name} cannot exceed {max_amount}",
            {"value_name": value_name, "max_amount": str(MAX_AMOUNT)},
        )

    return amount


def credit_limit_validator(credit_limit: Decimal, info: ValidationInfo) -> Decimal:
    credit_limit = amount_validator(credit_limit, value_name="Credit limit")

    # type is absent from info.data if it failed its own validation: one error, not two
    if info.data.get("type") == AccountType.CASH and credit_limit != 0:
        raise field_error(FieldErrorCode.NOT_ALLOWED, "A cash account cannot have a credit limit")

    return credit_limit


def balance_validator(balance: Decimal) -> Decimal:
    if not balance.is_finite():
        raise field_error(FieldErrorCode.FINITE_NUMBER, "Balance must be a finite number")

    if balance != balance.quantize(AMOUNT_STEP):
        raise field_error(
            FieldErrorCode.DECIMAL_MAX_PLACES,
            "Balance cannot have more than {decimal_places} decimal places",
            {"decimal_places": AMOUNT_SCALE},
        )

    if balance < -MAX_AMOUNT:
        raise field_error(
            FieldErrorCode.GREATER_THAN_EQUAL,
            "Balance cannot be less than {min_balance}",
            {"min_balance": str(-MAX_AMOUNT)},
        )

    if balance > MAX_AMOUNT:
        raise field_error(
            FieldErrorCode.LESS_THAN_EQUAL,
            "Balance cannot exceed {max_balance}",
            {"max_balance": str(MAX_AMOUNT)},
        )

    return balance


def currency_code_validator(currency_code: str) -> str:
    currency_code = currency_code.strip().upper()

    if len(currency_code) != 3:
        raise field_error(FieldErrorCode.INVALID_FORMAT, "Currency code must be 3 letters")

    return currency_code


def validate_date_order(start_date: date, end_date: date) -> None:
    if start_date > end_date:
        raise field_error(
            FieldErrorCode.END_BEFORE_START, "Start date cannot be greater than end date"
        )


def validate_date_range(start_date: date, end_date: date) -> None:
    validate_date_order(start_date, end_date)
    if (end_date - start_date).days > MAX_DATE_RANGE_DAYS:
        raise field_error(
            FieldErrorCode.RANGE_TOO_LONG,
            "Date range cannot exceed 1 year — split into multiple requests",
        )


def validate_end_date_against_start(
    end_date: date | None,
    info: ValidationInfo,
    *,
    check_dates: Callable[[date, date], None],
) -> date | None:
    # start_date is absent from info.data if it failed its own validation
    start_date = info.data.get("start_date")
    if end_date is not None and start_date is not None:
        check_dates(start_date, end_date)
    return end_date
