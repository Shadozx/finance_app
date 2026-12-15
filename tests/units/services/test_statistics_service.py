from datetime import date
from decimal import Decimal

import pytest

from app.models import TransactionType
from app.repositories import TransactionRepository
from app.repositories.types import CategorySummaryRow, SummaryRow
from app.schemas import (
    CategoryAmount,
    CategoryStatisticsFilters,
    StatisticsFilters,
    SubcategoryAmount,
)
from app.services import StatisticsService

USER_ID = 1
PERIOD_START = date(2026, 7, 1)
PERIOD_END = date(2026, 7, 31)
UAH = "UAH"
USD = "USD"
FOOD_ID = 10
FOOD_NAME = "Food"
GROCERIES_ID = 11
GROCERIES_NAME = "Groceries"
BAKERY_ID = 12
BAKERY_NAME = "Bakery"
CAFES_ID = 13
CAFES_NAME = "Cafes"
TRANSPORT_ID = 20
TRANSPORT_NAME = "Transport"
OWN_TOTAL = Decimal("30.00")
SUBCATEGORY_TOTAL = Decimal("50.00")
SMALL_SUBCATEGORY_TOTAL = Decimal("20.00")
# Above the parent's own total, below its total with subcategories
TRANSPORT_TOTAL = Decimal("40.00")
SMALL_OWN_TOTAL = Decimal("10.00")
# A parent category with no expenses of its own
NO_OWN_TOTAL = Decimal("0")


def category_filters(*, category_id: int | None = None) -> CategoryStatisticsFilters:
    return CategoryStatisticsFilters(
        type=TransactionType.EXPENSE,
        start_date=PERIOD_START,
        end_date=PERIOD_END,
        category_id=category_id,
    )


def parent_row(*, currency_code: str = UAH, total: Decimal = OWN_TOTAL) -> CategorySummaryRow:
    return CategorySummaryRow(
        currency_code=currency_code, category_id=FOOD_ID, category_name=FOOD_NAME, total=total
    )


def subcategory_row(
    *,
    category_id: int = GROCERIES_ID,
    category_name: str = GROCERIES_NAME,
    total: Decimal = SUBCATEGORY_TOTAL,
    currency_code: str = UAH,
) -> CategorySummaryRow:
    return CategorySummaryRow(
        currency_code=currency_code,
        category_id=category_id,
        category_name=category_name,
        total=total,
        parent_id=FOOD_ID,
        parent_name=FOOD_NAME,
    )


def groceries() -> SubcategoryAmount:
    return SubcategoryAmount(
        category_id=GROCERIES_ID, category_name=GROCERIES_NAME, total=SUBCATEGORY_TOTAL
    )


@pytest.fixture
def statistics_service(
    transaction_repo_mock: TransactionRepository,
):
    return StatisticsService(transaction_repo_mock)


class TestGetSummary:
    async def test_get_summary_success(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1

        transaction_repo_mock.get_summary.return_value = [
            SummaryRow("USD", TransactionType.INCOME, Decimal("10500.00")),
            SummaryRow("USD", TransactionType.EXPENSE, Decimal("50.00")),
            SummaryRow("UAH", TransactionType.EXPENSE, Decimal("350.00")),
        ]

        filters = StatisticsFilters(start_date=date(2026, 1, 1), end_date=date(2026, 1, 31))

        summary = await statistics_service.get_summary(user_id, filters)

        assert len(summary.currencies) == 2

        by_code = {c.currency_code: c for c in summary.currencies}

        assert by_code["UAH"].income == Decimal("0")
        assert by_code["UAH"].expense == Decimal("350.00")
        assert by_code["UAH"].net == Decimal("-350.00")

        assert by_code["USD"].income == Decimal("10500.00")
        assert by_code["USD"].expense == Decimal("50.00")
        assert by_code["USD"].net == Decimal("10450.00")

        assert [c.currency_code for c in summary.currencies] == ["UAH", "USD"]

        assert summary.period.start_date == filters.start_date
        assert summary.period.end_date == filters.end_date

        transaction_repo_mock.get_summary.assert_called_once_with(user_id, filters)

    async def test_get_summary_fills_missing_type(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1

        transaction_repo_mock.get_summary.return_value = [
            SummaryRow("UAH", TransactionType.EXPENSE, Decimal("350.00"))
        ]

        filters = StatisticsFilters()

        summary = await statistics_service.get_summary(user_id, filters)

        assert len(summary.currencies) == 1

        by_code = {c.currency_code: c for c in summary.currencies}

        assert by_code["UAH"].income == Decimal("0")
        assert by_code["UAH"].expense == Decimal("350.00")
        assert by_code["UAH"].net == Decimal("-350.00")

        transaction_repo_mock.get_summary.assert_called_once_with(user_id, filters)

    async def test_get_summary_sorted_by_currency(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1

        transaction_repo_mock.get_summary.return_value = [
            SummaryRow("USD", TransactionType.EXPENSE, Decimal("50.00")),
            SummaryRow("EUR", TransactionType.EXPENSE, Decimal("30.00")),
            SummaryRow("UAH", TransactionType.EXPENSE, Decimal("100.00")),
        ]

        filters = StatisticsFilters()

        summary = await statistics_service.get_summary(user_id, filters)

        assert len(summary.currencies) == 3

        by_code = {c.currency_code: c for c in summary.currencies}

        assert by_code["EUR"].expense == Decimal("30.00")

        assert [c.currency_code for c in summary.currencies] == ["EUR", "UAH", "USD"]

        transaction_repo_mock.get_summary.assert_called_once_with(user_id, filters)

    async def test_get_summary_empty(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1

        transaction_repo_mock.get_summary.return_value = []

        filters = StatisticsFilters()

        summary = await statistics_service.get_summary(user_id, filters)

        assert len(summary.currencies) == 0

        assert summary.period.start_date == filters.start_date
        assert summary.period.end_date == filters.end_date

        transaction_repo_mock.get_summary.assert_called_once_with(user_id, filters)


class TestGetByCategory:
    async def test_get_by_category_success(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        # Two currencies, several categories, one uncategorized row.
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow("USD", 5, "Food", Decimal("200.00")),
            CategorySummaryRow("UAH", 5, "Food", Decimal("350.00")),
            CategorySummaryRow("UAH", None, None, Decimal("100.00")),
        ]

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        )

        result = await statistics_service.get_by_category(1, filters)

        # Grouped into two currencies
        assert len(result.currencies) == 2

        by_currency = {c.currency_code: c for c in result.currencies}

        # USD has one category
        usd_cats = by_currency["USD"].categories
        assert len(usd_cats) == 1
        assert usd_cats[0].category_id == 5
        assert usd_cats[0].category_name == "Food"
        assert usd_cats[0].total == Decimal("200.00")

        # UAH has two categories (Food + uncategorized)
        uah_cats = by_currency["UAH"].categories
        assert len(uah_cats) == 2

        # Period is echoed
        assert result.period.start_date == filters.start_date
        assert result.period.end_date == filters.end_date

        transaction_repo_mock.get_by_category.assert_called_once_with(1, filters)

    async def test_get_by_category_currencies_sorted_by_code(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        # Deliberately reversed currency order in the input.
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow("USD", 5, "Food", Decimal("50.00")),
            CategorySummaryRow("EUR", 5, "Food", Decimal("30.00")),
            CategorySummaryRow("UAH", 5, "Food", Decimal("100.00")),
        ]

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        )

        result = await statistics_service.get_by_category(1, filters)

        codes = [c.currency_code for c in result.currencies]
        assert codes == ["EUR", "UAH", "USD"]

    async def test_get_by_category_categories_sorted_by_total_desc(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        # Same currency, categories in ascending order in the input;
        # output must be descending by total.
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow("UAH", 1, "Small", Decimal("100.00")),
            CategorySummaryRow("UAH", 2, "Big", Decimal("500.00")),
            CategorySummaryRow("UAH", 3, "Medium", Decimal("300.00")),
        ]

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        )

        result = await statistics_service.get_by_category(1, filters)

        cats = result.currencies[0].categories
        totals = [c.total for c in cats]
        assert totals == [Decimal("500.00"), Decimal("300.00"), Decimal("100.00")]

    async def test_get_by_category_equal_totals_tiebreak_by_name(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        # Two categories with the SAME total -> order must be deterministic,
        # broken by name alphabetically.
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow("UAH", 1, "Transport", Decimal("200.00")),
            CategorySummaryRow("UAH", 2, "Food", Decimal("200.00")),
        ]

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        )

        result = await statistics_service.get_by_category(1, filters)

        names = [c.category_name for c in result.currencies[0].categories]
        # Equal totals -> alphabetical: Food before Transport
        assert names == ["Food", "Transport"]

    async def test_get_by_category_uncategorized_does_not_break_sorting(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        # An uncategorized row (name=None) with the SAME total as a named one.
        # This is the case that would raise TypeError if None hit string comparison.
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow("UAH", 1, "Food", Decimal("200.00")),
            CategorySummaryRow("UAH", None, None, Decimal("200.00")),
        ]

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 1, 31),
        )

        # Must not raise.
        result = await statistics_service.get_by_category(1, filters)

        cats = result.currencies[0].categories
        assert len(cats) == 2
        # "" (from None) sorts before "Food", so uncategorized comes first on tie.
        assert cats[0].category_name is None
        assert cats[1].category_name == "Food"

    async def test_get_by_category_empty(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = []

        filters = CategoryStatisticsFilters(
            type=TransactionType.EXPENSE,
            start_date=date(2026, 3, 1),
            end_date=date(2026, 3, 31),
        )

        result = await statistics_service.get_by_category(1, filters)

        assert result.currencies == []
        assert result.period.start_date == filters.start_date
        assert result.period.end_date == filters.end_date

    async def test_get_by_category_subcategory_only_adds_parent_with_zero_own_total(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [subcategory_row()]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=SUBCATEGORY_TOTAL,
                own_total=NO_OWN_TOTAL,
                subcategories=[groceries()],
            )
        ]

    @pytest.mark.parametrize(
        "rows",
        [
            pytest.param([parent_row(), subcategory_row()], id="parent_first"),
            pytest.param([subcategory_row(), parent_row()], id="subcategory_first"),
        ],
    )
    async def test_get_by_category_row_order_gives_same_result(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
        rows: list[CategorySummaryRow],
    ):
        transaction_repo_mock.get_by_category.return_value = rows

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=OWN_TOTAL + SUBCATEGORY_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[groceries()],
            )
        ]

    async def test_get_by_category_without_subcategories_own_total_equals_total(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [parent_row()]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=OWN_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[],
            )
        ]

    async def test_get_by_category_uncategorized_own_total_equals_total(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow(
                currency_code=UAH, category_id=None, category_name=None, total=OWN_TOTAL
            )
        ]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=None,
                category_name=None,
                total=OWN_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[],
            )
        ]

    async def test_get_by_category_subcategories_sorted_by_total_then_name(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [
            subcategory_row(
                category_id=CAFES_ID, category_name=CAFES_NAME, total=SMALL_SUBCATEGORY_TOTAL
            ),
            subcategory_row(
                category_id=BAKERY_ID, category_name=BAKERY_NAME, total=SMALL_SUBCATEGORY_TOTAL
            ),
            subcategory_row(),
        ]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        subcategories = result.currencies[0].categories[0].subcategories
        assert [s.category_name for s in subcategories] == [
            GROCERIES_NAME,
            BAKERY_NAME,
            CAFES_NAME,
        ]

    async def test_get_by_category_top_level_sorted_by_total_with_subcategories(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        """Food's own amount is below Transport's, its amount with Groceries is above."""
        transaction_repo_mock.get_by_category.return_value = [
            CategorySummaryRow(
                currency_code=UAH,
                category_id=TRANSPORT_ID,
                category_name=TRANSPORT_NAME,
                total=TRANSPORT_TOTAL,
            ),
            parent_row(total=SMALL_OWN_TOTAL),
            subcategory_row(),
        ]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        assert [c.category_name for c in result.currencies[0].categories] == [
            FOOD_NAME,
            TRANSPORT_NAME,
        ]

    async def test_get_by_category_filter_by_subcategory_returns_top_level_row(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [subcategory_row()]

        result = await statistics_service.get_by_category(
            USER_ID, category_filters(category_id=GROCERIES_ID)
        )

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=GROCERIES_ID,
                category_name=GROCERIES_NAME,
                total=SUBCATEGORY_TOTAL,
                own_total=SUBCATEGORY_TOTAL,
                subcategories=[],
            )
        ]

    async def test_get_by_category_filter_by_parent_nests_subcategory(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [parent_row(), subcategory_row()]

        result = await statistics_service.get_by_category(
            USER_ID, category_filters(category_id=FOOD_ID)
        )

        assert result.currencies[0].categories == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=OWN_TOTAL + SUBCATEGORY_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[groceries()],
            )
        ]

    async def test_get_by_category_nests_each_currency_separately(
        self,
        statistics_service: StatisticsService,
        transaction_repo_mock: TransactionRepository,
    ):
        transaction_repo_mock.get_by_category.return_value = [
            parent_row(currency_code=UAH),
            subcategory_row(currency_code=UAH),
            parent_row(currency_code=USD),
        ]

        result = await statistics_service.get_by_category(USER_ID, category_filters())

        by_currency = {c.currency_code: c.categories for c in result.currencies}
        assert by_currency[UAH] == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=OWN_TOTAL + SUBCATEGORY_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[groceries()],
            )
        ]
        assert by_currency[USD] == [
            CategoryAmount(
                category_id=FOOD_ID,
                category_name=FOOD_NAME,
                total=OWN_TOTAL,
                own_total=OWN_TOTAL,
                subcategories=[],
            )
        ]
