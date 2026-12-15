import calendar
from datetime import date
from decimal import Decimal

import pytest
from fastapi import status
from httpx import AsyncClient

from app.core import today
from app.core.error_codes import FieldErrorCode
from tests.integration.endpoints.helpers import (
    account_payload,
    archive_category,
    assert_validation_error,
    category_payload,
    create_account,
    create_category,
    create_transaction,
    split_payload,
    transaction_payload,
)
from tests.integration.endpoints.types import (
    AccountData,
    AuthenticatedUser,
    CategoryData,
    CurrencyData,
)

API_SUMMARY = "/api/v1/statistics/summary"

API_CATEGORIES = "/api/v1/statistics/categories"

PERIOD = {"start_date": "2026-01-01", "end_date": "2026-03-31"}
EXPENSE_DATE = "2026-02-10"
SUBCATEGORY_NAME = "Subcategory"
HOUSEHOLD_NAME = "Household"
PARENT_PART = "30.00"
SUBCATEGORY_PART = "50.00"
HOUSEHOLD_PART = "20.00"
PARENT_EXPENSE = "100.00"
SUBCATEGORY_EXPENSE = "40.00"
# A category whose period has expenses only in its subcategories
NO_OWN_TOTAL = "0.00"
ZERO_AMOUNT = "0.00"


@pytest.fixture
async def subcategory_with_split_expense(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    created_account: AccountData,
    active_currency: CurrencyData,
    created_category: CategoryData,
) -> CategoryData:
    """A subcategory of created_category and one expense split across created_category,
    the subcategory and an unrelated Household."""
    headers = authenticated_user["headers"]

    subcategory = await create_category(
        client, category_payload(SUBCATEGORY_NAME, parent_id=created_category["id"]), headers
    )
    household = await create_category(client, category_payload(name=HOUSEHOLD_NAME), headers)

    await create_transaction(
        client,
        transaction_payload(
            date=EXPENSE_DATE,
            amount=str(Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART) + Decimal(HOUSEHOLD_PART)),
            transaction_type="EXPENSE",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], PARENT_PART),
                split_payload(subcategory["id"], SUBCATEGORY_PART),
                split_payload(household["id"], HOUSEHOLD_PART),
            ],
        ),
        headers,
    )

    return subcategory


@pytest.fixture
async def second_account(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    second_currency: CurrencyData,
) -> AccountData:
    return await create_account(
        client,
        account_payload(name="UAH Account", currency_code=second_currency["code"]),
        authenticated_user["headers"],
    )


@pytest.fixture
async def subcategory(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    created_category: CategoryData,
) -> CategoryData:
    return await create_category(
        client,
        category_payload(SUBCATEGORY_NAME, parent_id=created_category["id"]),
        authenticated_user["headers"],
    )


async def add_expense(
    client: AsyncClient,
    headers: dict[str, str],
    account: AccountData,
    category_id: int | None,
    amount: str,
) -> None:
    await create_transaction(
        client,
        transaction_payload(
            date=EXPENSE_DATE,
            amount=amount,
            transaction_type="EXPENSE",
            currency_code=account["currency_code"],
            category_id=category_id,
            account_id=account["id"],
        ),
        headers,
    )


def summaries_by_code(body: dict) -> dict[str, dict]:
    """Index the currencies list by currency_code for order-independent lookup."""
    return {c["currency_code"]: c for c in body["currencies"]}


class TestGetSummary:
    async def test_get_summary_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        second_account: AccountData,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
    ):
        # USD: income 10000 + 500 = 10500, expense 50
        await create_transaction(
            client,
            transaction_payload(
                date="2026-01-15",
                amount="10000.00",
                transaction_type="INCOME",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-03-01",
                amount="500.00",
                transaction_type="INCOME",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="50.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        # UAH: expense 350 (no income at all)
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="350.00",
                transaction_type="EXPENSE",
                currency_code=second_currency["code"],
                account_id=second_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        # period echoes the applied range
        assert body["period"]["start_date"] == "2026-01-01"
        assert body["period"]["end_date"] == "2026-03-31"

        assert len(body["currencies"]) == 2

        by_code = summaries_by_code(body)

        # Amounts come back as strings (Decimal serialization)
        assert by_code["USD"]["income"] == "10500.00"
        assert by_code["USD"]["expense"] == "50.00"
        assert by_code["USD"]["net"] == "10450.00"

        assert by_code["UAH"]["income"] == "0.00"
        assert by_code["UAH"]["expense"] == "350.00"
        assert by_code["UAH"]["net"] == "-350.00"

    async def test_get_summary_sorted_by_currency(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        second_account: AccountData,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
    ):
        # Create UAH first, USD second — response must still be alphabetical.
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="350.00",
                transaction_type="EXPENSE",
                currency_code=second_currency["code"],  # UAH
                account_id=second_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-11",
                amount="50.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],  # USD
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        codes = [c["currency_code"] for c in body["currencies"]]

        assert codes == ["UAH", "USD"]

    async def test_get_summary_uses_settled_currency(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        second_account: AccountData,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="24.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                settled_amount="1050.00",
                account_id=second_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert len(body["currencies"]) == 1

        by_code = summaries_by_code(body)

        assert by_code[second_currency["code"]]["expense"] == "1050.00"
        assert by_code[second_currency["code"]]["net"] == "-1050.00"

    async def test_get_summary_fills_missing_type_with_zero(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        # Only an expense — income must still be present as "0.00".
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="350.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        by_code = summaries_by_code(body)

        assert by_code["USD"]["income"] == "0.00"
        assert by_code["USD"]["expense"] == "350.00"
        assert by_code["USD"]["net"] == "-350.00"

    async def test_get_summary_returns_only_own(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        # Our expense: 350 USD
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="350.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        other_account = await create_account(
            client,
            account_payload(currency_code=active_currency["code"]),
            other_authenticated_user["headers"],
        )

        # Other user's expense in the SAME currency+type — must NOT leak into our sum.
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-20",
                amount="999.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=other_account["id"],
            ),
            other_authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        by_code = summaries_by_code(body)

        # 350, not 1349 — the other user's 999 did not bleed in.
        assert by_code["USD"]["expense"] == "350.00"
        assert by_code["USD"]["net"] == "-350.00"

    async def test_get_summary_empty(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["currencies"] == []
        assert body["period"]["start_date"] == "2026-01-01"
        assert body["period"]["end_date"] == "2026-03-31"

    async def test_get_summary_default_period_is_current_month(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        # No dates supplied — server should default to the current month.
        response = await client.get(
            API_SUMMARY,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        current_day = today()
        last_day = calendar.monthrange(current_day.year, current_day.month)[1]
        expected_start = current_day.replace(day=1).isoformat()
        expected_end = date(current_day.year, current_day.month, last_day).isoformat()

        assert body["period"]["start_date"] == expected_start
        assert body["period"]["end_date"] == expected_end

    async def test_get_summary_range_over_one_year_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2024-01-01", "end_date": "2025-01-01"},  # 366 days
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "end_date"], FieldErrorCode.RANGE_TOO_LONG)

    async def test_get_summary_exactly_one_year_passes(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2024-01-01", "end_date": "2024-12-31"},  # 365 days
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

    async def test_get_summary_only_start_date_provided_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-01-01"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query"], FieldErrorCode.INCOMPLETE_RANGE)

    async def test_get_summary_start_date_after_end_date_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-03-01", "end_date": "2026-01-01"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "end_date"], FieldErrorCode.END_BEFORE_START)

    async def test_get_summary_invalid_currency_code_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        invalid_currency_code = f"{active_currency['code']}D"
        response = await client.get(
            API_SUMMARY,
            params={"currency_code": invalid_currency_code},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "currency_code"], FieldErrorCode.INVALID_FORMAT)

    async def test_get_summary_filter_by_currency(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        second_account: AccountData,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="50.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],  # USD
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-11",
                amount="350.00",
                transaction_type="EXPENSE",
                currency_code=second_currency["code"],  # UAH
                account_id=second_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
                "currency_code": active_currency["code"],
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        # Only USD should remain after filtering.
        assert len(body["currencies"]) == 1
        assert body["currencies"][0]["currency_code"] == "USD"

    async def test_get_summary_filter_by_date_range(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        # In range
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="100.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        # Out of range (later)
        await create_transaction(
            client,
            transaction_payload(
                date="2026-05-15",
                amount="999.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_SUMMARY,
            params={"start_date": "2026-02-01", "end_date": "2026-02-28"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        by_code = summaries_by_code(body)

        # Only the in-range 100 counts, not the 999 from May.
        assert by_code["USD"]["expense"] == "100.00"

    async def test_get_summary_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(API_SUMMARY)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()

    async def test_get_summary_filter_by_category_includes_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory_with_split_expense: CategoryData,
    ):
        """Parts on the category and its subcategory count; the Household part not."""
        response = await client.get(
            API_SUMMARY,
            params={**PERIOD, "category_id": created_category["id"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        summary = summaries_by_code(response.json())[active_currency["code"]]

        assert Decimal(summary["expense"]) == Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART)


def categories_of(body: dict, currency_code: str) -> list[dict]:
    """Pull the categories list for a given currency out of the response."""
    for c in body["currencies"]:
        if c["currency_code"] == currency_code:
            return c["categories"]
    return []


class TestGetCategories:
    async def test_get_categories_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        category = await create_category(
            client,
            category_payload(name="Groceries"),
            authenticated_user["headers"],
        )

        # Two expenses in the same category (should sum to 350),
        # one expense with no category (500).
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="150.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="200.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-03-01",
                amount="500.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=None,
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={
                "type": "EXPENSE",
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["period"]["start_date"] == "2026-01-01"
        assert body["period"]["end_date"] == "2026-03-31"

        cats = categories_of(body, active_currency["code"])
        by_name = {c["category_name"]: c for c in cats}

        # Amounts come back as strings (Decimal serialization)
        assert by_name["Groceries"]["total"] == "350.00"
        assert by_name["Groceries"]["category_id"] == category["id"]

        # Uncategorized group present with null id/name
        assert None in by_name
        assert by_name[None]["total"] == "500.00"
        assert by_name[None]["category_id"] is None

    async def test_get_categories_requires_type(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        # No `type` param -> 422, because a category breakdown without
        # income/expense selection is meaningless.
        response = await client.get(
            API_CATEGORIES,
            params={
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_get_categories_sorted_by_total_desc(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        big = await create_category(
            client, category_payload(name="Big"), authenticated_user["headers"]
        )
        small = await create_category(
            client, category_payload(name="Small"), authenticated_user["headers"]
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="100.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=small["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-11",
                amount="900.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=big["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])
        names = [c["category_name"] for c in cats]

        # Largest total first
        assert names == ["Big", "Small"]

    async def test_get_categories_uncategorized_has_null_fields(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="120.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=None,
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])
        assert len(cats) == 1
        assert cats[0]["category_id"] is None
        assert cats[0]["category_name"] is None
        assert cats[0]["total"] == "120.00"

    async def test_get_categories_does_not_mix_types(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        category = await create_category(
            client,
            category_payload(name="Mixed"),
            authenticated_user["headers"],
        )

        # Same category: an income and an expense.
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="1000.00",
                transaction_type="INCOME",
                currency_code=active_currency["code"],
                category_id=category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-11",
                amount="300.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])
        by_name = {c["category_name"]: c for c in cats}

        # Only the expense counts: 300, NOT 1300.
        assert by_name["Mixed"]["total"] == "300.00"

    async def test_get_categories_returns_only_own(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        my_category = await create_category(
            client,
            category_payload(name="Mine"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="100.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=my_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        other_account = await create_account(
            client,
            account_payload(currency_code=active_currency["code"]),
            other_authenticated_user["headers"],
        )

        # Other user's expense in same currency, no category.
        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-11",
                amount="999.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=None,
                account_id=other_account["id"],
            ),
            other_authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])
        # Only my one category, other user's 999 did not leak in.
        assert len(cats) == 1
        assert cats[0]["category_name"] == "Mine"
        assert cats[0]["total"] == "100.00"

    async def test_get_categories_empty(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": "2026-01-01", "end_date": "2026-03-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["currencies"] == []
        assert body["period"]["start_date"] == "2026-01-01"

    async def test_get_categories_range_over_one_year_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_CATEGORIES,
            params={
                "type": "EXPENSE",
                "start_date": "2024-01-01",
                "end_date": "2025-01-01",  # 366 days
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query", "end_date"]

    async def test_get_categories_start_date_after_end_date_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        start_date = "2026-03-01"
        end_date = "2026-01-01"
        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": start_date, "end_date": end_date},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query", "end_date"]

    async def test_get_categories_single_date_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        start_date = "2026-01-01"
        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "start_date": start_date},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query"]

    async def test_get_categories_invalid_currency_code_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        invalid_currency_code = f"{active_currency['code']}D"
        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE", "currency_code": invalid_currency_code},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query", "currency_code"]

    async def test_get_categories_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(
            API_CATEGORIES,
            params={"type": "EXPENSE"},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()

    async def test_get_categories_counts_splits(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """A split receipt lands in its categories, not in the uncategorized group."""
        food = await create_category(
            client,
            category_payload(name="Groceries"),
            authenticated_user["headers"],
        )

        household = await create_category(
            client,
            category_payload(name="Household"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="1000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(food["id"], "800.00"),
                    split_payload(household["id"], "200.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={
                "type": "EXPENSE",
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        cats = categories_of(body, active_currency["code"])
        by_name = {c["category_name"]: c for c in cats}

        assert by_name["Groceries"]["total"] == "800.00"
        assert by_name["Household"]["total"] == "200.00"

        assert None not in by_name

    async def test_get_categories_counts_uncategorized_split_part(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """An unsorted part of a receipt is uncategorized money, and the report says so."""
        food = await create_category(
            client,
            category_payload(name="Groceries"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="1000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(food["id"], "700.00"),
                    split_payload(None, "300.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={
                "type": "EXPENSE",
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
            },
            headers=authenticated_user["headers"],
        )

        body = response.json()

        cats = categories_of(body, active_currency["code"])
        by_name = {c["category_name"]: c for c in cats}

        assert by_name["Groceries"]["total"] == "700.00"

        assert by_name[None]["total"] == "300.00"
        assert by_name[None]["category_id"] is None

    async def test_get_categories_sums_plain_and_split_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """Both sources land in the same row, and neither is counted twice."""
        food = await create_category(
            client,
            category_payload(name="Groceries"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-05",
                amount="300.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=food["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="1000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(food["id"], "800.00"),
                    split_payload(None, "200.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_CATEGORIES,
            params={
                "type": "EXPENSE",
                "start_date": "2026-01-01",
                "end_date": "2026-03-31",
            },
            headers=authenticated_user["headers"],
        )

        body = response.json()

        cats = categories_of(body, active_currency["code"])
        by_name = {c["category_name"]: c for c in cats}

        assert by_name["Groceries"]["total"] == "1100.00"
        assert by_name[None]["total"] == "200.00"

    async def test_get_categories_total_matches_summary(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """Two endpoints, two queries: every unit of money is counted exactly once."""
        food = await create_category(
            client,
            category_payload(name="Groceries"),
            authenticated_user["headers"],
        )

        household = await create_category(
            client,
            category_payload(name="Household"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-05",
                amount="300.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=food["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-06",
                amount="150.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=None,
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-02-10",
                amount="1000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(food["id"], "500.00"),
                    split_payload(household["id"], "300.00"),
                    split_payload(None, "200.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        params = {
            "start_date": "2026-01-01",
            "end_date": "2026-03-31",
        }

        summary_response = await client.get(
            API_SUMMARY,
            params=params,
            headers=authenticated_user["headers"],
        )

        categories_response = await client.get(
            API_CATEGORIES,
            params={**params, "type": "EXPENSE"},
            headers=authenticated_user["headers"],
        )

        summary = summaries_by_code(summary_response.json())[active_currency["code"]]

        assert summary["expense"] == "1450.00"

        cats = categories_of(categories_response.json(), active_currency["code"])

        assert sum(Decimal(c["total"]) for c in cats) == Decimal(summary["expense"])

    async def test_get_categories_filter_by_category_includes_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory_with_split_expense: CategoryData,
    ):
        """One row of the category with its subcategory nested in it; Household is left out."""
        response = await client.get(
            API_CATEGORIES,
            params={**PERIOD, "type": "EXPENSE", "category_id": created_category["id"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["category_id"] == created_category["id"]
        assert Decimal(cats[0]["total"]) == Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART)
        assert Decimal(cats[0]["own_total"]) == Decimal(PARENT_PART)
        assert [
            (subcategory["category_id"], Decimal(subcategory["total"]))
            for subcategory in cats[0]["subcategories"]
        ] == [(subcategory_with_split_expense["id"], Decimal(SUBCATEGORY_PART))]

    @pytest.mark.parametrize(
        "filtered, expected_expense",
        [
            pytest.param("parent", Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART), id="parent"),
            pytest.param("subcategory", Decimal(SUBCATEGORY_PART), id="subcategory"),
        ],
    )
    async def test_get_categories_filtered_total_matches_filtered_summary(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory_with_split_expense: CategoryData,
        filtered: str,
        expected_expense: Decimal,
    ):
        """With the same category filter both endpoints count the same money."""
        category = created_category if filtered == "parent" else subcategory_with_split_expense
        params = {
            **PERIOD,
            "currency_code": active_currency["code"],
            "category_id": category["id"],
        }

        summary_response = await client.get(
            API_SUMMARY, params=params, headers=authenticated_user["headers"]
        )
        categories_response = await client.get(
            API_CATEGORIES,
            params={**params, "type": "EXPENSE"},
            headers=authenticated_user["headers"],
        )

        assert summary_response.status_code == status.HTTP_200_OK
        assert categories_response.status_code == status.HTTP_200_OK

        summary = summaries_by_code(summary_response.json())[active_currency["code"]]
        cats = categories_of(categories_response.json(), active_currency["code"])

        assert Decimal(summary["expense"]) == expected_expense
        assert sum(Decimal(c["total"]) for c in cats) == expected_expense

    async def test_get_categories_subcategory_nested_under_parent(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, created_category["id"], PARENT_EXPENSE)
        await add_expense(client, headers, created_account, subcategory["id"], SUBCATEGORY_EXPENSE)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert categories_of(response.json(), active_currency["code"]) == [
            {
                "category_id": created_category["id"],
                "category_name": created_category["name"],
                "total": str(Decimal(PARENT_EXPENSE) + Decimal(SUBCATEGORY_EXPENSE)),
                "own_total": PARENT_EXPENSE,
                "subcategories": [
                    {
                        "category_id": subcategory["id"],
                        "category_name": subcategory["name"],
                        "total": SUBCATEGORY_EXPENSE,
                    }
                ],
            }
        ]

    async def test_get_categories_subcategory_only_parent_own_total_zero(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, subcategory["id"], SUBCATEGORY_EXPENSE)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["category_id"] == created_category["id"]
        assert cats[0]["category_name"] == created_category["name"]
        assert cats[0]["own_total"] == NO_OWN_TOTAL
        assert cats[0]["total"] == SUBCATEGORY_EXPENSE
        assert cats[0]["subcategories"] == [
            {
                "category_id": subcategory["id"],
                "category_name": subcategory["name"],
                "total": SUBCATEGORY_EXPENSE,
            }
        ]

    async def test_get_categories_without_subcategories_own_total_equals_total(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, created_category["id"], PARENT_EXPENSE)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["total"] == PARENT_EXPENSE
        assert cats[0]["own_total"] == PARENT_EXPENSE
        assert cats[0]["subcategories"] == []

    async def test_get_categories_uncategorized_own_total_equals_total(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, None, PARENT_EXPENSE)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["category_id"] is None
        assert cats[0]["total"] == PARENT_EXPENSE
        assert cats[0]["own_total"] == PARENT_EXPENSE
        assert cats[0]["subcategories"] == []

    async def test_get_categories_archived_subcategory_in_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, subcategory["id"], SUBCATEGORY_EXPENSE)
        await archive_category(client, subcategory["id"], headers)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["category_id"] == created_category["id"]
        assert [s["category_id"] for s in cats[0]["subcategories"]] == [subcategory["id"]]

    async def test_get_categories_filter_by_subcategory_returns_top_level_row(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        subcategory_with_split_expense: CategoryData,
    ):
        response = await client.get(
            API_CATEGORIES,
            params={
                **PERIOD,
                "type": "EXPENSE",
                "category_id": subcategory_with_split_expense["id"],
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert categories_of(response.json(), active_currency["code"]) == [
            {
                "category_id": subcategory_with_split_expense["id"],
                "category_name": subcategory_with_split_expense["name"],
                "total": SUBCATEGORY_PART,
                "own_total": SUBCATEGORY_PART,
                "subcategories": [],
            }
        ]

    async def test_get_categories_top_level_totals_match_summary(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        subcategory_with_split_expense: CategoryData,
    ):
        """The subcategory counts inside its parent only, beside the Household row."""
        headers = authenticated_user["headers"]

        summary_response = await client.get(API_SUMMARY, params=PERIOD, headers=headers)
        categories_response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert summary_response.status_code == status.HTTP_200_OK
        assert categories_response.status_code == status.HTTP_200_OK

        summary = summaries_by_code(summary_response.json())[active_currency["code"]]
        cats = categories_of(categories_response.json(), active_currency["code"])

        expected_expense = (
            Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART) + Decimal(HOUSEHOLD_PART)
        )

        assert {c["category_name"] for c in cats} == {created_category["name"], HOUSEHOLD_NAME}
        assert Decimal(summary["expense"]) == expected_expense
        assert sum(Decimal(c["total"]) for c in cats) == expected_expense

    async def test_get_categories_zero_expense_returns_row(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await add_expense(client, headers, created_account, created_category["id"], ZERO_AMOUNT)

        response = await client.get(
            API_CATEGORIES, params={**PERIOD, "type": "EXPENSE"}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK

        cats = categories_of(response.json(), active_currency["code"])

        assert len(cats) == 1
        assert cats[0]["category_id"] == created_category["id"]
        assert cats[0]["total"] == ZERO_AMOUNT
