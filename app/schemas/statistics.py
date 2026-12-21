import calendar
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ValidationInfo, field_serializer, field_validator, model_validator

from app.core import AMOUNT_STEP, today
from app.core.error_codes import FieldErrorCode
from app.models.enums import TransactionType
from app.schemas.validators import (
    RecordId,
    currency_code_validator,
    field_error,
    validate_date_range,
    validate_end_date_against_start,
)


class StatisticsFilters(BaseModel):
    type: TransactionType | None = None
    currency_code: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    category_id: RecordId | None = None

    @field_validator("currency_code")
    @classmethod
    def validate_currency_code_if_provided(cls, v: str | None) -> str | None:
        if v is not None:
            return currency_code_validator(v)
        return v

    @field_validator("end_date")
    @classmethod
    def validate_end_date(cls, v: date | None, info: ValidationInfo) -> date | None:
        return validate_end_date_against_start(v, info, check_dates=validate_date_range)

    @model_validator(mode="after")
    def validate_dates(self) -> "StatisticsFilters":
        if self.start_date is None and self.end_date is None:
            current_day = today()
            self.start_date = current_day.replace(day=1)
            last_day = calendar.monthrange(current_day.year, current_day.month)[1]
            self.end_date = date(current_day.year, current_day.month, last_day)

        if self.start_date is None or self.end_date is None:
            raise field_error(
                FieldErrorCode.INCOMPLETE_RANGE, "Both dates must be provided, or neither"
            )

        return self


class CategoryStatisticsFilters(StatisticsFilters):
    type: TransactionType


class CurrencySummary(BaseModel):
    currency_code: str
    income: Decimal
    expense: Decimal
    net: Decimal

    @field_serializer("income", "expense", "net")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class SummaryPeriod(BaseModel):
    start_date: date
    end_date: date


class SummaryResponse(BaseModel):
    period: SummaryPeriod
    currencies: list[CurrencySummary]


class SubcategoryAmount(BaseModel):
    category_id: int
    category_name: str
    total: Decimal

    @field_serializer("total")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class CategoryAmount(BaseModel):
    category_id: int | None
    category_name: str | None
    total: Decimal
    own_total: Decimal
    subcategories: list[SubcategoryAmount]

    @field_serializer("total", "own_total")
    def serialize_money(self, value: Decimal) -> Decimal:
        return value.quantize(AMOUNT_STEP)


class CurrencyCategories(BaseModel):
    currency_code: str
    categories: list[CategoryAmount]


class CategorySummaryResponse(BaseModel):
    period: SummaryPeriod
    currencies: list[CurrencyCategories]
