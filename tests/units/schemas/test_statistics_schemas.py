import calendar
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core import today
from app.models import TransactionType
from app.schemas import (
    CategoryAmount,
    CategoryStatisticsFilters,
    StatisticsFilters,
    SubcategoryAmount,
)

CATEGORY_ID = 1
CATEGORY_NAME = "Food"
SUBCATEGORY_ID = 2
SUBCATEGORY_NAME = "Groceries"
# More places than money keeps, so the serializer has to cut them to two
UNROUNDED_AMOUNT = Decimal("33.333")
ROUNDED_AMOUNT = Decimal("33.33")


class TestStatisticsFilters:
    def test_defaults_to_current_month(self):
        f = StatisticsFilters()
        current_day = today()
        last_day = calendar.monthrange(current_day.year, current_day.month)[1]
        assert f.start_date == current_day.replace(day=1)
        assert f.end_date == date(current_day.year, current_day.month, last_day)

    def test_only_one_date_raises(self):
        with pytest.raises(ValidationError):
            StatisticsFilters(start_date=date(2026, 1, 1))

    def test_start_after_end_raises(self):
        with pytest.raises(ValidationError):
            StatisticsFilters(start_date=date(2026, 3, 1), end_date=date(2026, 1, 1))

    def test_exactly_one_year_passes(self):
        f = StatisticsFilters(start_date=date(2024, 1, 1), end_date=date(2024, 12, 31))
        assert f.start_date == date(2024, 1, 1)

    def test_over_one_year_raises(self):
        with pytest.raises(ValidationError):
            StatisticsFilters(start_date=date(2024, 1, 1), end_date=date(2025, 1, 1))  # 366


class TestCategoryStatisticsFilters:
    def test_type_is_required(self):
        # No type provided at all -> must fail, because for a category
        # breakdown "income vs expense" is not optional.
        with pytest.raises(ValidationError):
            CategoryStatisticsFilters()

    def test_type_expense_is_accepted(self):
        f = CategoryStatisticsFilters(type=TransactionType.EXPENSE)
        assert f.type == TransactionType.EXPENSE

    def test_type_income_is_accepted(self):
        f = CategoryStatisticsFilters(type=TransactionType.INCOME)
        assert f.type == TransactionType.INCOME

    def test_inherited_date_default_still_works(self):
        # The date validator is inherited from StatisticsFilters:
        # with type present but no dates, it must default to the current month.
        f = CategoryStatisticsFilters(type=TransactionType.EXPENSE)

        current_day = today()
        last_day = calendar.monthrange(current_day.year, current_day.month)[1]

        assert f.start_date == current_day.replace(day=1)
        assert f.end_date == date(current_day.year, current_day.month, last_day)

    def test_inherited_range_over_one_year_fails(self):
        # The 1-year ceiling is inherited too.
        with pytest.raises(ValidationError):
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2024, 1, 1),
                end_date=date(2025, 1, 1),  # 366 days
            )

    def test_inherited_only_one_date_fails(self):
        with pytest.raises(ValidationError):
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
            )

    def test_valid_full_input_passes(self):
        f = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 3, 1),
            end_date=date(2026, 3, 7),
        )
        assert f.type == TransactionType.EXPENSE
        assert f.start_date == date(2026, 3, 1)
        assert f.end_date == date(2026, 3, 7)


class TestSubcategoryAmount:
    def test_total_quantized_to_two_decimals(self):
        subcategory = SubcategoryAmount(
            category_id=SUBCATEGORY_ID, category_name=SUBCATEGORY_NAME, total=UNROUNDED_AMOUNT
        )

        assert subcategory.model_dump()["total"] == ROUNDED_AMOUNT


class TestCategoryAmount:
    def test_money_fields_quantized_to_two_decimals(self):
        category = CategoryAmount(
            category_id=CATEGORY_ID,
            category_name=CATEGORY_NAME,
            total=UNROUNDED_AMOUNT,
            own_total=UNROUNDED_AMOUNT,
            subcategories=[
                SubcategoryAmount(
                    category_id=SUBCATEGORY_ID,
                    category_name=SUBCATEGORY_NAME,
                    total=UNROUNDED_AMOUNT,
                )
            ],
        )

        dumped = category.model_dump()

        assert dumped["total"] == ROUNDED_AMOUNT
        assert dumped["own_total"] == ROUNDED_AMOUNT
        assert dumped["subcategories"][0]["total"] == ROUNDED_AMOUNT
