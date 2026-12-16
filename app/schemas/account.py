from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ValidationInfo, field_serializer, field_validator

from app.core import AMOUNT_STEP
from app.models import AccountType
from app.schemas.validators import (
    balance_validator,
    credit_limit_validator,
    currency_code_validator,
    name_validator,
)


class AccountStatus(str, Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    ALL = "all"


class InitialBalanceKind(str, Enum):
    """How to treat the opening balance of a new account.

    EXISTING — the money was already there (ADJUSTMENT, excluded from stats).
    RECEIVED — the money just arrived (REGULAR, counted as income/expense).
    """

    EXISTING = "EXISTING"
    RECEIVED = "RECEIVED"


class AccountCreate(BaseModel):
    name: str
    # Above credit_limit: its validator reads the type from the fields validated before it
    type: AccountType
    currency_code: str
    credit_limit: Decimal = Decimal("0")

    initial_balance: Decimal = Decimal("0")
    initial_balance_kind: InitialBalanceKind = InitialBalanceKind.EXISTING

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return name_validator(v, "Account")

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code(cls, v: str) -> str:
        return currency_code_validator(v)

    @field_validator("credit_limit")
    @classmethod
    def validate_credit_limit(cls, v: Decimal, info: ValidationInfo) -> Decimal:
        return credit_limit_validator(v, info)

    @field_validator("initial_balance")
    @classmethod
    def validate_initial_balance(cls, v: Decimal) -> Decimal:
        return balance_validator(v)


class AccountUpdate(BaseModel):
    name: str
    # Above credit_limit: its validator reads the type from the fields validated before it
    type: AccountType
    credit_limit: Decimal

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return name_validator(v, "Account")

    @field_validator("credit_limit")
    @classmethod
    def validate_credit_limit(cls, v: Decimal, info: ValidationInfo) -> Decimal:
        return credit_limit_validator(v, info)


class AccountReconcile(BaseModel):
    actual_balance: Decimal

    @field_validator("actual_balance")
    @classmethod
    def validate_actual_balance(cls, v: Decimal) -> Decimal:
        return balance_validator(v)


class AccountResponse(BaseModel):
    id: int
    name: str
    type: AccountType
    currency_code: str
    credit_limit: Decimal
    user_id: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None

    balance: Decimal

    @field_serializer("balance", "credit_limit")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class AccountReconcileResponse(BaseModel):
    account: AccountResponse
    difference: Decimal
    adjusted: bool

    @field_serializer("difference")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)
