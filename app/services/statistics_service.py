from dataclasses import dataclass, field
from decimal import Decimal

from app.models import TransactionType
from app.repositories import TransactionRepository
from app.schemas import (
    CategoryAmount,
    CategoryStatisticsFilters,
    CategorySummaryResponse,
    CurrencyCategories,
    CurrencySummary,
    StatisticsFilters,
    SubcategoryAmount,
    SummaryPeriod,
    SummaryResponse,
)


@dataclass
class _TopLevelCategory:
    """A top-level row while the rows of one currency are being laid out."""

    category_name: str | None
    own_total: Decimal = Decimal("0")
    subcategories: list[SubcategoryAmount] = field(default_factory=list)


class StatisticsService:
    def __init__(self, transaction_repository: TransactionRepository):
        self.transaction_repository = transaction_repository

    async def get_summary(self, user_id: int, filters: StatisticsFilters) -> SummaryResponse:
        rows = await self.transaction_repository.get_summary(user_id, filters)

        accumulator: dict[str, dict[str, Decimal]] = {}

        for row in rows:
            entry = accumulator.setdefault(
                row.currency_code,
                {"income": Decimal("0"), "expense": Decimal("0")},
            )
            if row.type == TransactionType.INCOME:
                entry["income"] = row.total
            else:
                entry["expense"] = row.total

        currencies = [
            CurrencySummary(
                currency_code=code,
                income=data["income"],
                expense=data["expense"],
                net=data["income"] - data["expense"],
            )
            for code, data in accumulator.items()
        ]

        currencies.sort(key=lambda c: c.currency_code)

        assert filters.start_date is not None
        assert filters.end_date is not None

        return SummaryResponse(
            period=SummaryPeriod(
                start_date=filters.start_date,
                end_date=filters.end_date,
            ),
            currencies=currencies,
        )

    async def get_by_category(
        self, user_id: int, filters: CategoryStatisticsFilters
    ) -> CategorySummaryResponse:
        rows = await self.transaction_repository.get_by_category(user_id, filters)

        # currency -> top-level category id -> its own amount and its subcategories
        accumulator: dict[str, dict[int | None, _TopLevelCategory]] = {}

        for row in rows:
            top_level = accumulator.setdefault(row.currency_code, {})

            # The filtered category stays a top-level row even when it is a subcategory
            if row.parent_id is None or row.category_id == filters.category_id:
                # The row of the category may come after the row of its subcategory
                entry = top_level.setdefault(row.category_id, _TopLevelCategory(row.category_name))
                entry.own_total = row.total
            else:
                # A row with a parent comes from the categories table, so its id and name are set
                assert row.category_id is not None
                assert row.category_name is not None

                entry = top_level.setdefault(row.parent_id, _TopLevelCategory(row.parent_name))
                entry.subcategories.append(
                    SubcategoryAmount(
                        category_id=row.category_id,
                        category_name=row.category_name,
                        total=row.total,
                    )
                )

        currencies = [
            CurrencyCategories(
                currency_code=code,
                categories=self._to_category_amounts(top_level),
            )
            for code, top_level in accumulator.items()
        ]

        currencies.sort(key=lambda c: c.currency_code)

        assert filters.start_date is not None
        assert filters.end_date is not None

        return CategorySummaryResponse(
            period=SummaryPeriod(
                start_date=filters.start_date,
                end_date=filters.end_date,
            ),
            currencies=currencies,
        )

    @staticmethod
    def _to_category_amounts(
        top_level: dict[int | None, _TopLevelCategory],
    ) -> list[CategoryAmount]:
        """Totals are summed once every row is laid out, so the order of rows does not matter."""
        categories = []

        for category_id, entry in top_level.items():
            entry.subcategories.sort(key=lambda s: (-s.total, s.category_name))
            # The start value keeps the sum a Decimal when there are no subcategories
            subcategories_total = sum((s.total for s in entry.subcategories), Decimal("0"))

            categories.append(
                CategoryAmount(
                    category_id=category_id,
                    category_name=entry.category_name,
                    total=entry.own_total + subcategories_total,
                    own_total=entry.own_total,
                    subcategories=entry.subcategories,
                )
            )

        categories.sort(key=lambda c: (-c.total, c.category_name or ""))

        return categories
