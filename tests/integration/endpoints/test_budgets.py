from decimal import Decimal

import pytest
from fastapi import status
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import Category, CategoryType
from app.schemas.pagination import MAX_PAGE_OFFSET
from tests.integration.endpoints.helpers import (
    FRACTIONAL_YEN,
    MAX_AMOUNT_VALUE,
    OVER_MAX_AMOUNT_VALUE,
    OVER_MAX_ID,
    UNSCALED_WHOLE_YEN,
    WHOLE_YEN,
    archive_category,
    assert_field_error,
    assert_validation_error,
    category_payload,
    create_category,
    create_transaction,
    split_payload,
    transaction_payload,
)
from tests.integration.endpoints.types import (
    AccountData,
    AuthenticatedUser,
    BudgetData,
    CategoryData,
    CurrencyData,
)
from tests.integration.helpers import UNKNOWN_ID

API_BUDGETS = "/api/v1/budgets"

SUBCATEGORY_NAME = "Subcategory"
HOUSEHOLD_NAME = "Household"
PARENT_PART = "30.00"
SUBCATEGORY_PART = "50.00"
HOUSEHOLD_PART = "20.00"

# Values a strict boolean field refuses: only JSON true and false pass
NOT_BOOL_VALUES = [
    pytest.param("false", id="string"),
    pytest.param(1, id="number"),
    pytest.param(None, id="null"),
]


def budget_payload(
    amount: str = "5000.00",
    currency_code: str = "USD",
    category_id: int | None = None,
    start_date: str = "2026-07-01",
    end_date: str = "2026-07-31",
    name: str | None = None,
    *,
    include_subcategories: bool | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "amount": amount,
        "currency_code": currency_code,
        "start_date": start_date,
        "end_date": end_date,
    }
    if category_id is not None:
        payload["category_id"] = category_id
    if name is not None:
        payload["name"] = name
    if include_subcategories is not None:
        payload["include_subcategories"] = include_subcategories
    return payload


@pytest.fixture
async def created_budget(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    active_currency: CurrencyData,
    created_category: CategoryData,
) -> BudgetData:
    payload = budget_payload(
        currency_code=active_currency["code"],
        category_id=created_category["id"],
    )
    response = await client.post(
        API_BUDGETS,
        json=payload,
        headers=authenticated_user["headers"],
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()


@pytest.fixture
async def budget_without_subcategories(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    active_currency: CurrencyData,
    created_category: CategoryData,
) -> BudgetData:
    """Same category, currency and period as `created_budget`, counting the category alone."""
    payload = budget_payload(
        currency_code=active_currency["code"],
        category_id=created_category["id"],
        include_subcategories=False,
    )
    response = await client.post(
        API_BUDGETS,
        json=payload,
        headers=authenticated_user["headers"],
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()


class TestCreateBudget:
    async def test_create_budget_expense_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        payload = budget_payload(currency_code=active_currency["code"], category_id=category["id"])

        response = await client.post(API_BUDGETS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["category_id"] == category["id"]

    async def test_create_budget_income_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.INCOME), headers
        )
        payload = budget_payload(currency_code=active_currency["code"], category_id=category["id"])

        response = await client.post(API_BUDGETS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

    async def test_create_budget_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            name="Food budget",
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        body = response.json()
        assert body["id"] is not None
        assert body["amount"] == payload["amount"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["category_id"] == payload["category_id"]
        assert body["start_date"] == payload["start_date"]
        assert body["end_date"] == payload["end_date"]
        assert body["name"] == payload["name"]
        assert body["created_at"] is not None
        assert "updated_at" in body

    async def test_create_budget_without_name_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["name"] is None

    async def test_create_budget_zero_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount="0.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == "0.00"

    async def test_create_budget_max_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount=MAX_AMOUNT_VALUE,
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == payload["amount"]

    async def test_create_budget_amount_over_max_error_code(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount=OVER_MAX_AMOUNT_VALUE,
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_create_budget_duplicate_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body"])

    async def test_create_budget_without_include_subcategories_returns_true(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["include_subcategories"] is True

    async def test_create_budget_include_subcategories_false_returns_false(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        budget_without_subcategories: BudgetData,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{budget_without_subcategories['id']}",
            headers=authenticated_user["headers"],
        )

        assert budget_without_subcategories["include_subcategories"] is False
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["include_subcategories"] is False

    @pytest.mark.parametrize("include_subcategories", NOT_BOOL_VALUES)
    async def test_create_budget_not_bool_include_subcategories_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        include_subcategories: object,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        payload["include_subcategories"] = include_subcategories

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["body", "include_subcategories"], FieldErrorCode.BOOL_TYPE
        )

    async def test_create_budget_other_include_subcategories_succeeds(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            include_subcategories=not created_budget["include_subcategories"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED

    async def test_create_budget_same_include_subcategories_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        budget_without_subcategories: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            include_subcategories=budget_without_subcategories["include_subcategories"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body"])

    async def test_create_budget_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        other_category = await create_category(
            client,
            category_payload(name="Other cat"),
            other_authenticated_user["headers"],
        )
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=other_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_create_budget_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=archived_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    async def test_create_budget_inactive_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        inactive_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=inactive_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    @pytest.mark.parametrize(
        "payload_update, reason",
        [
            ({"amount": "-1.00"}, "negative_amount"),
            ({"amount": None}, "amount_null"),
            ({"currency_code": "US"}, "currency_too_short"),
            ({"currency_code": "USDD"}, "currency_too_long"),
            ({"start_date": "not-a-date"}, "invalid_start"),
            ({"start_date": "2026-08-01"}, "start_after_end"),
            ({"category_id": None}, "category_required"),
        ],
    )
    async def test_create_budget_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
        payload_update: dict,
        reason: str,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        payload.update(payload_update)
        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason

    async def test_create_budget_end_before_start_error_code(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        start_date = "2026-08-01"
        end_date = "2026-07-31"
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            start_date=start_date,
            end_date=end_date,
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "end_date"], FieldErrorCode.END_BEFORE_START)

    async def test_create_budget_without_token(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.post(API_BUDGETS, json=budget_payload())
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_create_budget_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount=FRACTIONAL_YEN,
            currency_code=yen_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_create_budget_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN

    async def test_create_budget_unscaled_whole_amount_returned_at_storage_scale(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount=UNSCALED_WHOLE_YEN,
            currency_code=yen_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN


class TestGetBudgets:
    async def test_get_budgets_default_active(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                start_date="2026-01-01",
                end_date="2026-12-31",
            ),
            headers=authenticated_user["headers"],
        )
        response = await client.get(API_BUDGETS, headers=authenticated_user["headers"])
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["limit"] == 20

    async def test_get_budgets_returns_only_own(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            API_BUDGETS,
            params={"start_date": "2026-07-01", "end_date": "2026-07-31"},
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_200_OK
        ids = {b["budget"]["id"] for b in response.json()["items"]}
        assert created_budget["id"] in ids

        other_response = await client.get(
            API_BUDGETS,
            params={"start_date": "2026-07-01", "end_date": "2026-07-31"},
            headers=other_authenticated_user["headers"],
        )
        other_ids = {b["budget"]["id"] for b in other_response.json()["items"]}
        assert created_budget["id"] not in other_ids

    async def test_get_budgets_filtered_by_currency(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
        created_category: CategoryData,
    ):
        headers = authenticated_user["headers"]

        first = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=headers,
        )
        second = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=second_currency["code"],
                category_id=created_category["id"],
            ),
            headers=headers,
        )
        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_201_CREATED

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                "currency_code": second_currency["code"],
            },
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        assert {b["budget"]["id"] for b in response.json()["items"]} == {second.json()["id"]}

    async def test_get_budgets_filtered_by_category(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        headers = authenticated_user["headers"]
        other_category = await create_category(
            client, category_payload(name="Other budget category"), headers
        )

        first = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=headers,
        )
        second = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=other_category["id"],
            ),
            headers=headers,
        )
        assert first.status_code == status.HTTP_201_CREATED
        assert second.status_code == status.HTTP_201_CREATED

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                "category_id": other_category["id"],
            },
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        assert {b["budget"]["id"] for b in response.json()["items"]} == {second.json()["id"]}

    async def test_get_budgets_filtered_by_category_returns_both_include_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        budget_without_subcategories: BudgetData,
        created_category: CategoryData,
    ):
        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": created_budget["start_date"],
                "end_date": created_budget["end_date"],
                "category_id": created_category["id"],
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert {b["budget"]["id"] for b in response.json()["items"]} == {
            created_budget["id"],
            budget_without_subcategories["id"],
        }

    async def test_get_budgets_returns_spent_for_each_budget(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        headers = authenticated_user["headers"]

        other_category = await create_category(client, category_payload(name="Household"), headers)

        exceeded = await client.post(
            API_BUDGETS,
            json=budget_payload(
                amount="100.00",
                currency_code=active_currency["code"],
                category_id=other_category["id"],
            ),
            headers=headers,
        )
        assert exceeded.status_code == status.HTTP_201_CREATED

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="2000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            headers,
        )
        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-11",
                amount="150.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=other_category["id"],
                account_id=created_account["id"],
            ),
            headers,
        )

        response = await client.get(
            API_BUDGETS,
            params={"start_date": "2026-07-01", "end_date": "2026-07-31"},
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        body = {item["budget"]["id"]: item for item in response.json()["items"]}

        assert len(body) == 2

        assert body[created_budget["id"]]["spent"] == "2000.00"
        assert body[created_budget["id"]]["remaining"] == "3000.00"
        assert body[created_budget["id"]]["is_exceeded"] is False

        assert body[exceeded.json()["id"]]["spent"] == "150.00"
        assert body[exceeded.json()["id"]]["remaining"] == "-50.00"
        assert body[exceeded.json()["id"]]["is_exceeded"] is True

    async def test_get_budgets_counts_split_parts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """One receipt split between two categories feeds both budgets at once."""
        headers = authenticated_user["headers"]

        household = await create_category(client, category_payload(name="Household"), headers)

        household_budget = await client.post(
            API_BUDGETS,
            json=budget_payload(
                amount="1000.00",
                currency_code=active_currency["code"],
                category_id=household["id"],
            ),
            headers=headers,
        )
        assert household_budget.status_code == status.HTTP_201_CREATED

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="2500.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(created_category["id"], "2000.00"),
                    split_payload(household["id"], "500.00"),
                ],
            ),
            headers,
        )

        response = await client.get(
            API_BUDGETS,
            params={"start_date": "2026-07-01", "end_date": "2026-07-31"},
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        body = {item["budget"]["id"]: item for item in response.json()["items"]}

        assert body[created_budget["id"]]["spent"] == "2000.00"
        assert body[household_budget.json()["id"]]["spent"] == "500.00"

    async def test_get_budgets_spent_includes_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Parts on the budget's category and its subcategory count; the Household part not."""
        headers = authenticated_user["headers"]

        subcategory = await create_category(
            client, category_payload(SUBCATEGORY_NAME, parent_id=created_category["id"]), headers
        )
        household = await create_category(client, category_payload(name=HOUSEHOLD_NAME), headers)

        await create_transaction(
            client,
            transaction_payload(
                date=created_budget["start_date"],
                amount=str(
                    Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART) + Decimal(HOUSEHOLD_PART)
                ),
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

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": created_budget["start_date"],
                "end_date": created_budget["end_date"],
            },
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        body = {item["budget"]["id"]: item for item in response.json()["items"]}

        assert Decimal(body[created_budget["id"]]["spent"]) == Decimal(PARENT_PART) + Decimal(
            SUBCATEGORY_PART
        )

    async def test_get_budgets_spent_without_subcategories_counts_only_own_part(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        budget_without_subcategories: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Only the part on the budget's own category counts; subcategory and Household not."""
        headers = authenticated_user["headers"]

        subcategory = await create_category(
            client, category_payload(SUBCATEGORY_NAME, parent_id=created_category["id"]), headers
        )
        household = await create_category(client, category_payload(name=HOUSEHOLD_NAME), headers)

        await create_transaction(
            client,
            transaction_payload(
                date=budget_without_subcategories["start_date"],
                amount=str(
                    Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART) + Decimal(HOUSEHOLD_PART)
                ),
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

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": budget_without_subcategories["start_date"],
                "end_date": budget_without_subcategories["end_date"],
            },
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        body = {item["budget"]["id"]: item for item in response.json()["items"]}

        assert Decimal(body[budget_without_subcategories["id"]]["spent"]) == Decimal(PARENT_PART)

    async def test_get_budgets_pagination_envelope(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]

        other_category = await create_category(
            client, category_payload(name="Other budget category"), headers
        )

        second = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=other_category["id"],
            ),
            headers=headers,
        )
        assert second.status_code == status.HTTP_201_CREATED

        limit = 1
        offset = 0

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                "limit": limit,
                "offset": offset,
            },
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert set(body) == {"items", "limit", "offset", "has_more"}
        assert body["limit"] == limit
        assert body["offset"] == offset
        assert body["has_more"] is True
        assert len(body["items"]) == limit

    async def test_get_budgets_offset_beyond_range_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        offset = 100

        response = await client.get(
            API_BUDGETS,
            params={
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                "offset": offset,
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["items"] == []
        assert body["has_more"] is False

    async def test_get_budgets_max_offset_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            API_BUDGETS,
            params={"offset": MAX_PAGE_OFFSET},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["items"] == []
        assert body["offset"] == MAX_PAGE_OFFSET
        assert body["has_more"] is False

    @pytest.mark.parametrize(
        "offset, code",
        [
            pytest.param(-1, FieldErrorCode.GREATER_THAN_EQUAL, id="negative_offset"),
            pytest.param(MAX_PAGE_OFFSET + 1, FieldErrorCode.LESS_THAN_EQUAL, id="offset_over_max"),
        ],
    )
    async def test_get_budgets_invalid_offset_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        offset: int,
        code: FieldErrorCode,
    ):
        response = await client.get(
            API_BUDGETS,
            params={"offset": offset},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "offset"], code)

    async def test_get_budgets_single_date_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_BUDGETS,
            params={"start_date": "2026-07-01"},
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query"], FieldErrorCode.INCOMPLETE_RANGE)

    async def test_get_budgets_invalid_currency_code_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        invalid_currency_code = f"{active_currency['code']}D"
        response = await client.get(
            API_BUDGETS,
            params={"currency_code": invalid_currency_code},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "currency_code"], FieldErrorCode.INVALID_FORMAT)

    async def test_get_budgets_start_date_after_end_date_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        start_date = "2026-03-01"
        end_date = "2026-01-01"
        response = await client.get(
            API_BUDGETS,
            params={"start_date": start_date, "end_date": end_date},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "end_date"], FieldErrorCode.END_BEFORE_START)

    async def test_get_budgets_range_over_one_year_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        start_date = "2024-01-01"
        end_date = "2025-01-01"
        response = await client.get(
            API_BUDGETS,
            params={"start_date": start_date, "end_date": end_date},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "end_date"], FieldErrorCode.RANGE_TOO_LONG)

    async def test_get_budgets_without_token(self, client: AsyncClient):
        response = await client.get(API_BUDGETS)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestGetBudgetById:
    async def test_get_budget_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}",
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["id"] == created_budget["id"]

    async def test_get_budget_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{UNKNOWN_ID}", headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_get_budget_id_over_max_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{OVER_MAX_ID}", headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["path", "budget_id"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_get_budget_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}",
            headers=other_authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_get_budget_of_other_user_answers_like_missing(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        headers = other_authenticated_user["headers"]

        foreign = await client.get(f"{API_BUDGETS}/{created_budget['id']}", headers=headers)
        missing = await client.get(f"{API_BUDGETS}/{UNKNOWN_ID}", headers=headers)

        assert foreign.status_code == status.HTTP_404_NOT_FOUND
        assert foreign.status_code == missing.status_code
        assert foreign.json() == missing.json()

    async def test_get_budget_without_token(
        self,
        client: AsyncClient,
        created_budget: BudgetData,
    ):
        response = await client.get(f"{API_BUDGETS}/{created_budget['id']}")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestGetBudgetStatus:
    async def test_budget_status_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert "spent" in body
        assert "remaining" in body
        assert "percent" in body
        assert "is_exceeded" in body
        assert "budget" in body
        assert body["is_exceeded"] is False

    async def test_budget_status_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{UNKNOWN_ID}/status", headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_budget_status_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=other_authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_budget_status_without_token(
        self,
        client: AsyncClient,
        created_budget: BudgetData,
    ):
        response = await client.get(f"{API_BUDGETS}/{created_budget['id']}/status")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestUpdateBudget:
    async def test_update_budget_keeps_incompatible_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_category: CategoryData,
        active_currency: CurrencyData,
        test_session: AsyncSession,
    ):
        headers = authenticated_user["headers"]
        # The category endpoint refuses this change while a budget uses the category, so the
        # state of a budget that outlived its category's type is written to the database directly
        await test_session.execute(
            update(Category)
            .where(Category.id == created_category["id"])
            .values(type=CategoryType.INCOME)
        )
        await test_session.commit()
        new_amount = "999.00"
        payload = budget_payload(
            amount=new_amount,
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == new_amount
        assert response.json()["category_id"] == created_category["id"]

    async def test_update_budget_attaching_income_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.INCOME), headers
        )
        payload = budget_payload(currency_code=active_currency["code"], category_id=category["id"])

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        unchanged = await client.get(f"{API_BUDGETS}/{created_budget['id']}", headers=headers)
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created_budget

    async def test_update_budget_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            amount="8000.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            name="Updated",
        )
        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["amount"] == "8000.00"
        assert body["name"] == "Updated"

    async def test_update_budget_include_subcategories_false_returns_false(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            include_subcategories=False,
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert created_budget["include_subcategories"] is True
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["include_subcategories"] is False

    async def test_update_budget_without_include_subcategories_sets_true(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        budget_without_subcategories: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{budget_without_subcategories['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["include_subcategories"] is True

    async def test_update_budget_without_include_subcategories_beside_included_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        budget_without_subcategories: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Leaving the field out asks for true, and `created_budget` already holds it."""
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{budget_without_subcategories['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body"])

    @pytest.mark.parametrize("include_subcategories", NOT_BOOL_VALUES)
    async def test_update_budget_not_bool_include_subcategories_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
        include_subcategories: object,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        payload["include_subcategories"] = include_subcategories

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["body", "include_subcategories"], FieldErrorCode.BOOL_TYPE
        )

    async def test_update_budget_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )
        response = await client.put(
            f"{API_BUDGETS}/{UNKNOWN_ID}", json=payload, headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_update_budget_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
    ):
        payload = budget_payload(currency_code=active_currency["code"], category_id=1)
        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=other_authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_update_budget_keeps_archived_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        await archive_category(
            client,
            created_category["id"],
            authenticated_user["headers"],
        )

        payload = budget_payload(
            amount="999.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == "999.00"

    async def test_update_budget_without_token(
        self,
        client: AsyncClient,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()

    async def test_update_budget_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        yen_currency: CurrencyData,
    ):
        payload = budget_payload(
            amount=FRACTIONAL_YEN,
            currency_code=yen_currency["code"],
            category_id=created_budget["category_id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_update_budget_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        yen_currency: CurrencyData,
    ):
        payload = budget_payload(
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
            category_id=created_budget["category_id"],
        )

        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == WHOLE_YEN


class TestDeleteBudget:
    async def test_delete_budget_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.delete(
            f"{API_BUDGETS}/{created_budget['id']}",
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""

        get_response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}",
            headers=authenticated_user["headers"],
        )
        assert get_response.status_code == status.HTTP_404_NOT_FOUND

    async def test_delete_budget_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_BUDGETS}/{UNKNOWN_ID}", headers=authenticated_user["headers"]
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_delete_budget_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
    ):
        response = await client.delete(
            f"{API_BUDGETS}/{created_budget['id']}",
            headers=other_authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    async def test_delete_budget_without_token(
        self,
        client: AsyncClient,
        created_budget: BudgetData,
    ):
        response = await client.delete(f"{API_BUDGETS}/{created_budget['id']}")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestBudgetEdgeCases:
    async def test_create_budget_name_too_long_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            name="x" * 101,
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "name"], FieldErrorCode.STRING_TOO_LONG)

    async def test_create_budget_name_at_max_length_passes(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            name="x" * 100,
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED

    async def test_create_single_day_budget_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            start_date="2026-07-15",
            end_date="2026-07-15",
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        body = response.json()
        assert body["start_date"] == body["end_date"]

    async def test_duplicate_with_different_name_still_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = budget_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            name="Completely different name",
        )

        response = await client.post(
            API_BUDGETS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_409_CONFLICT

    async def test_update_into_conflict_with_existing_budget(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        august = await client.post(
            API_BUDGETS,
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                start_date="2026-08-01",
                end_date="2026-08-31",
            ),
            headers=authenticated_user["headers"],
        )
        assert august.status_code == status.HTTP_201_CREATED
        august_id = august.json()["id"]

        response = await client.put(
            f"{API_BUDGETS}/{august_id}",
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                start_date="2026-07-01",
                end_date="2026-07-31",
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body"])

    async def test_update_same_budget_no_self_conflict(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_BUDGETS}/{created_budget['id']}",
            json=budget_payload(
                amount="9999.00",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == "9999.00"

    @pytest.mark.parametrize("path_suffix", ["", "/status"])
    async def test_invalid_budget_id_returns_422(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        path_suffix: str,
    ):
        response = await client.get(
            f"{API_BUDGETS}/abc{path_suffix}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    async def test_update_invalid_id_returns_422(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_BUDGETS}/abc",
            json=budget_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    async def test_delete_invalid_id_returns_422(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(f"{API_BUDGETS}/abc", headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


class TestBudgetStatusWithRealTransactions:
    async def test_status_counts_only_matching_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="2000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-12",
                amount="9999.00",
                transaction_type="INCOME",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-08-05",
                amount="888.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-15",
                amount="777.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        body = response.json()

        assert body["spent"] == "2000.00"
        assert body["remaining"] == "3000.00"
        assert body["percent"] == "40.00"
        assert body["is_exceeded"] is False

    async def test_status_exceeded_with_real_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="6000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )

        body = response.json()

        assert body["spent"] == "6000.00"
        assert body["remaining"] == "-1000.00"
        assert body["percent"] == "120.00"
        assert body["is_exceeded"] is True

    async def test_status_counts_split_part_only(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """A 2500.00 receipt with 2000.00 of groceries spends 2000.00 of the budget."""
        household = await create_category(
            client,
            category_payload(name="Household"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="2500.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(created_category["id"], "2000.00"),
                    split_payload(household["id"], "500.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        body = response.json()

        assert body["spent"] == "2000.00"
        assert body["remaining"] == "3000.00"
        assert body["percent"] == "40.00"
        assert body["is_exceeded"] is False

    async def test_status_sums_plain_and_split_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Both sources feed one budget, and neither is counted twice."""
        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="1000.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-12",
                amount="2500.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(created_category["id"], "2000.00"),
                    split_payload(None, "500.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )

        body = response.json()

        assert body["spent"] == "3000.00"
        assert body["remaining"] == "2000.00"
        assert body["is_exceeded"] is False

    async def test_status_ignores_splits_of_other_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_budget: BudgetData,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """A receipt split entirely into other categories leaves this budget untouched."""
        household = await create_category(
            client,
            category_payload(name="Household"),
            authenticated_user["headers"],
        )

        await create_transaction(
            client,
            transaction_payload(
                date="2026-07-10",
                amount="2500.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(household["id"], "2000.00"),
                    split_payload(None, "500.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_BUDGETS}/{created_budget['id']}/status",
            headers=authenticated_user["headers"],
        )

        body = response.json()

        assert body["spent"] == "0.00"
        assert body["is_exceeded"] is False
