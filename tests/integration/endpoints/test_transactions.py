from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import status
from httpx import AsyncClient

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import AccountType, CategoryType
from app.schemas.pagination import MAX_RECORD_PAGE_SIZE
from app.schemas.validators import MAX_DATE_RANGE_DAYS, MAX_SPLITS
from tests.integration.endpoints.helpers import (
    FRACTIONAL_WON,
    FRACTIONAL_YEN,
    FRACTIONAL_YEN_PARTS,
    HALF_YEN_SPLIT_DOLLAR_PARTS,
    HALF_YEN_SPLIT_DOLLARS,
    HALF_YEN_SPLIT_SETTLED_YEN,
    HALF_YEN_SPLIT_SETTLED_YEN_PARTS,
    MAX_AMOUNT_VALUE,
    OVER_MAX_AMOUNT_VALUE,
    OVER_MAX_ID,
    SPLIT_DOLLAR_PARTS,
    SPLIT_DOLLARS,
    SPLIT_SETTLED_YEN,
    SPLIT_SETTLED_YEN_PARTS,
    UNSCALED_WHOLE_YEN,
    UNSCALED_WHOLE_YEN_PARTS,
    WHOLE_WON,
    WHOLE_YEN,
    WHOLE_YEN_PARTS,
    account_payload,
    archive_category,
    assert_field_error,
    assert_no_field_errors,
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
    TransactionData,
    TransferData,
)
from tests.integration.helpers import UNKNOWN_ID

API_TRANSACTIONS = "/api/v1/transactions"

# Pydantic's own code for an unknown query parameter; it is not in FieldErrorCode
EXTRA_FORBIDDEN = "extra_forbidden"

# More pages than any test here creates rows for
MAX_WALKED_PAGES = 20

SUBCATEGORY_NAME = "Subcategory"
SUBCATEGORY_AMOUNT = "40.00"
CASH_EXPENSE = "100.00"
PARENT_PART = "30.00"
SUBCATEGORY_PART = "50.00"


async def get_page(client: AsyncClient, headers: dict[str, str], **params: object) -> dict:
    response = await client.get(API_TRANSACTIONS, params=params, headers=headers)

    assert response.status_code == status.HTTP_200_OK

    return response.json()


async def get_all_pages(client: AsyncClient, headers: dict[str, str], **params: object) -> list:
    pages = [await get_page(client, headers, **params)]

    # A cursor that does not move forward (the repository comparing with `<=`, say) hands out the
    # same row forever; the bound turns that into a failure instead of a hung test run
    while pages[-1]["next_cursor"] is not None:
        assert len(pages) < MAX_WALKED_PAGES, "the cursor never reached the last page"

        pages.append(await get_page(client, headers, **params, cursor=pages[-1]["next_cursor"]))

    return pages


async def delete_transaction(
    client: AsyncClient, transaction_id: int, headers: dict[str, str]
) -> None:
    response = await client.delete(f"{API_TRANSACTIONS}/{transaction_id}", headers=headers)

    assert response.status_code == status.HTTP_204_NO_CONTENT


async def create_transactions_on(
    client: AsyncClient,
    headers: dict[str, str],
    account_id: int,
    currency_code: str,
    dates: list[str],
) -> list[TransactionData]:
    return [
        await create_transaction(
            client,
            transaction_payload(date=day, currency_code=currency_code, account_id=account_id),
            headers,
        )
        for day in dates
    ]


def listing_order(transactions: list[TransactionData]) -> list[int]:
    # The order of the list: newest date first, the larger id first within a date
    ordered = sorted(transactions, key=lambda t: (t["date"], t["id"]), reverse=True)

    return [transaction["id"] for transaction in ordered]


@pytest.fixture
async def second_category(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
) -> CategoryData:
    return await create_category(
        client,
        category_payload(name="Household"),
        authenticated_user["headers"],
    )


@pytest.fixture
async def created_transaction(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    created_account: AccountData,
    active_currency: CurrencyData,
) -> TransactionData:
    payload = transaction_payload(
        currency_code=active_currency["code"], account_id=created_account["id"]
    )

    return await create_transaction(
        client,
        payload,
        authenticated_user["headers"],
    )


@pytest.fixture
async def created_split_transaction(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    created_account: AccountData,
    created_category: CategoryData,
    second_category: CategoryData,
    active_currency: CurrencyData,
) -> TransactionData:
    """A 1000.00 receipt split into 800.00 groceries and 200.00 household."""
    payload = transaction_payload(
        amount="1000.00",
        currency_code=active_currency["code"],
        category_id=None,
        description="ATB",
        account_id=created_account["id"],
        splits=[
            split_payload(created_category["id"], "800.00", "Groceries"),
            split_payload(second_category["id"], "200.00", "Household"),
        ],
    )

    return await create_transaction(client, payload, authenticated_user["headers"])


def sides_by_account(body: list[dict]) -> dict[int, dict]:
    """Index registry rows by account_id — a transfer has one row per account."""
    return {row["account_id"]: row for row in body}


class TestCreateTransaction:
    @pytest.mark.parametrize("transaction_type", ["EXPENSE", "INCOME"])
    async def test_create_transaction_matching_category_type_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        transaction_type: str,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType(transaction_type)), headers
        )
        amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            transaction_type=transaction_type,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=category["id"],
        )

        response = await client.post(API_TRANSACTIONS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_201_CREATED
        body = response.json()
        assert body["type"] == transaction_type
        assert body["category_id"] == category["id"]

    @pytest.mark.parametrize("transaction_type", ["EXPENSE", "INCOME"])
    async def test_create_transaction_splits_matching_category_type_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        transaction_type: str,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType(transaction_type)), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_payload(
            amount=amount,
            transaction_type=transaction_type,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )

        response = await client.post(API_TRANSACTIONS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_201_CREATED
        body = response.json()
        assert body["type"] == transaction_type
        assert body["category_id"] is None
        assert {split["category_id"] for split in body["splits"]} == {category["id"], None}

    async def test_create_transaction_opposite_category_type_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=category["id"],
        )
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.post(API_TRANSACTIONS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "category_id"])

    async def test_create_transaction_splits_opposite_category_type_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.post(API_TRANSACTIONS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "splits", 0, "category_id"])

    async def test_create_transaction_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            description="Lunch",
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["date"] == payload["date"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["kind"] == "REGULAR"
        assert body["currency_code"] == payload["currency_code"]
        assert body["category_id"] == payload["category_id"]
        assert body["description"] == payload["description"]
        assert body["account_id"] == created_account["id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_without_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["date"] == payload["date"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["category_id"] is None
        assert body["description"] == payload["description"]
        assert body["account_id"] == created_account["id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_zero_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="0.00", currency_code=active_currency["code"], account_id=created_account["id"]
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["amount"] == payload["amount"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_max_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount=MAX_AMOUNT_VALUE,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == payload["amount"]

    async def test_create_transaction_created_at_is_not_the_operation_date(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """created_at says when the record was entered, date says when it happened."""
        past_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()

        payload = transaction_payload(
            date=past_date,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["date"] == past_date
        assert body["date"] != body["created_at"][:10]

    async def test_create_transaction_description_at_max_length_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            description="x" * 1024,
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["description"] == payload["description"]
        assert body["account_id"] == created_account["id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_different_currency_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        uah_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="24.00",
            currency_code=active_currency["code"],
            settled_amount="1050.00",
            account_id=uah_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["description"] == payload["description"]
        assert body["account_id"] == uah_account["id"]

        assert body["amount"] == payload["amount"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["settled_amount"] == payload["settled_amount"]
        assert body["settled_currency_code"] == uah_account["currency_code"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_redundant_settled_amount_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        uah_account: AccountData,
    ):
        payload = transaction_payload(
            amount="24.00",
            currency_code=uah_account["currency_code"],
            settled_amount="1050.00",
            account_id=uah_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["detail"] == "Request validation failed"
        assert_field_error(
            response,
            ErrorCode.VALIDATION_FAILED,
            ["body", "settled_amount"],
            FieldErrorCode.NOT_ALLOWED,
            detail="Amount charged to the account is only needed when currencies differ",
        )

    async def test_create_transaction_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        other_category = await create_category(
            client,
            category_payload(
                name="Other user category",
            ),
            other_authenticated_user["headers"],
        )

        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=other_category["id"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_create_transaction_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=archived_category["id"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "category_id"])

    async def test_create_transaction_with_unknown_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=UNKNOWN_ID,
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "category_id"])

    async def test_create_transaction_with_inactive_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        inactive_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=inactive_currency["code"], account_id=created_account["id"]
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.INACTIVE, ["body", "currency_code"])

    async def test_create_transaction_with_unknown_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
    ):
        payload = transaction_payload(currency_code="XXX", account_id=created_account["id"])

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "currency_code"])

    async def test_create_transaction_currency_code_normalized(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"].lower(), account_id=created_account["id"]
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["currency_code"] == active_currency["code"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_with_other_user_account_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        other_account = await create_account(
            client,
            account_payload(currency_code=active_currency["code"]),
            other_authenticated_user["headers"],
        )

        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=other_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_create_transaction_with_unknown_account_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=UNKNOWN_ID,
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "account_id"])

    async def test_create_transaction_with_account_id_over_max_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=OVER_MAX_ID,
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "account_id"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_create_transaction_with_archived_account_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=archived_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "account_id"])

    async def test_create_transaction_different_currency_without_settled_amount(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        second_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=second_currency["code"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["detail"] == "Request validation failed"
        assert_field_error(
            response,
            ErrorCode.VALIDATION_FAILED,
            ["body", "settled_amount"],
            FieldErrorCode.MISSING,
            detail="Amount charged to the account is required, in the account currency",
        )

    @pytest.mark.parametrize(
        "payload_update, reason",
        [
            ({"date": "not-a-date"}, "invalid_date_format"),
            ({"date": None}, "date_null"),
            ({"amount": "-1.00"}, "negative_amount"),
            ({"amount": None}, "amount_null"),
            ({"type": None}, "type_null"),
            ({"type": "wrong"}, "invalid_type"),
            ({"currency_code": None}, "currency_code_null"),
            ({"currency_code": "US"}, "currency_code_too_short"),
            ({"currency_code": "USDD"}, "currency_code_too_long"),
            ({"description": "x" * 1025}, "description_too_long"),
            ({"account_id": None}, "account_id_null"),
            ({"account_id": "abc"}, "account_id_not_int"),
            ({"settled_amount": "-1.00"}, "negative_settled_amount"),
        ],
    )
    async def test_create_transaction_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        payload_update: dict[str, object],
        reason: str,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )

        payload.update(payload_update)

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    @pytest.mark.parametrize(
        "amount, code",
        [
            ("NaN", FieldErrorCode.FINITE_NUMBER),
            ("-1.00", FieldErrorCode.GREATER_THAN_EQUAL),
            (OVER_MAX_AMOUNT_VALUE, FieldErrorCode.LESS_THAN_EQUAL),
        ],
    )
    async def test_create_transaction_amount_error_codes(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        amount: str,
        code: FieldErrorCode,
    ):
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], code)

    @pytest.mark.parametrize(
        "missing_field",
        [
            "date",
            "amount",
            "type",
            "currency_code",
            "account_id",
        ],
    )
    async def test_create_transaction_required_fields_missing(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        missing_field: str,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )

        payload.pop(missing_field)

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, missing_field
        assert "detail" in response.json()

    async def test_create_transaction_with_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            description="ATB",
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00", "Groceries"),
                split_payload(second_category["id"], "200.00", "Household"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None
        assert body["amount"] == payload["amount"]
        assert body["category_id"] is None
        assert body["has_splits"] is True
        assert body["account_id"] == created_account["id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

        assert len(body["splits"]) == 2

        assert body["splits"][0]["id"] is not None
        assert body["splits"][0]["category_id"] == created_category["id"]
        assert body["splits"][0]["amount"] == "800.00"
        assert body["splits"][0]["settled_amount"] == "800.00"
        assert body["splits"][0]["description"] == "Groceries"

        assert body["splits"][1]["id"] is not None
        assert body["splits"][1]["category_id"] == second_category["id"]
        assert body["splits"][1]["amount"] == "200.00"
        assert body["splits"][1]["settled_amount"] == "200.00"
        assert body["splits"][1]["description"] == "Household"

    async def test_create_transaction_splits_without_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """A part of the receipt may stay uncategorized — that is the honest state."""
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(None, "200.00", "Not sorted yet"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["splits"][1]["category_id"] is None
        assert body["splits"][1]["amount"] == "200.00"
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_create_transaction_splits_same_category_twice_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """Two lines of one receipt may share a category: ice cream and pasta are both food."""
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "600.00", "Ice cream"),
                split_payload(created_category["id"], "400.00", "Pasta"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert len(body["splits"]) == 2
        assert body["splits"][0]["category_id"] == created_category["id"]
        assert body["splits"][1]["category_id"] == created_category["id"]
        assert body["splits"][0]["description"] == "Ice cream"
        assert body["splits"][1]["description"] == "Pasta"

    async def test_create_transaction_splits_different_currency_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        uah_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """Splits state the receipt; settled amounts follow the rate of the operation."""
        payload = transaction_payload(
            amount="24.00",
            currency_code=active_currency["code"],
            settled_amount="1000.00",
            account_id=uah_account["id"],
            splits=[
                split_payload(created_category["id"], "2.00"),
                split_payload(second_category["id"], "20.00"),
                split_payload(created_category["id"], "2.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["amount"] == payload["amount"]
        assert body["settled_amount"] == payload["settled_amount"]
        assert body["settled_currency_code"] == uah_account["currency_code"]

        assert [split["amount"] for split in body["splits"]] == ["2.00", "20.00", "2.00"]

        assert body["splits"][0]["settled_amount"] == "83.33"
        assert body["splits"][1]["settled_amount"] == "833.33"
        assert body["splits"][2]["settled_amount"] == "83.34"

    async def test_create_transaction_splits_with_own_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(second_category["id"], "199.99"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body"], FieldErrorCode.NOT_ALLOWED)

    async def test_create_transaction_splits_sum_mismatch_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(second_category["id"], "199.99"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "splits"], FieldErrorCode.MUST_MATCH)

    async def test_create_transaction_invalid_amount_with_splits_has_one_error(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="-1.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(amount="1.00"),
                split_payload(amount="2.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.GREATER_THAN_EQUAL)

    async def test_create_transaction_single_split_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[split_payload(created_category["id"], "1000.00")],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_create_transaction_max_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        split_amount = Decimal("10.00")
        payload = transaction_payload(
            amount=str(split_amount * MAX_SPLITS),
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[split_payload(created_category["id"], str(split_amount))] * MAX_SPLITS,
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert len(response.json()["splits"]) == MAX_SPLITS

    async def test_create_transaction_too_many_splits_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        split_amount = Decimal("10.00")
        split_count = MAX_SPLITS + 1
        payload = transaction_payload(
            amount=str(split_amount * split_count),
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[split_payload(created_category["id"], str(split_amount))] * split_count,
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        errors = response.json()["errors"]

        assert any(error["code"] == "too_long" for error in errors)

    async def test_create_transaction_zero_amount_with_splits_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """A zero-amount transaction is allowed on its own, but there is nothing to split."""
        payload = transaction_payload(
            amount="0.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "1.00"),
                split_payload(second_category["id"], "0.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body"], FieldErrorCode.NOT_ALLOWED)

    async def test_create_transaction_splits_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        other_category = await create_category(
            client,
            category_payload(name="Other user category"),
            other_authenticated_user["headers"],
        )

        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(other_category["id"], "200.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "splits", 1, "category_id"])

    async def test_create_transaction_splits_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(archived_category["id"], "200.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "splits", 1, "category_id"])

    async def test_create_transaction_splits_two_archived_categories_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        archived_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        await archive_category(client, second_category["id"], headers)
        amount = "300.00"
        split_amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], split_amount),
                split_payload(archived_category["id"], split_amount),
                split_payload(second_category["id"], split_amount),
            ],
        )

        response = await client.post(API_TRANSACTIONS, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        body = response.json()
        assert body["code"] == ErrorCode.ARCHIVED
        assert body["detail"] == "Archived category is not allowed to use"
        assert body["errors"] == [
            {
                "loc": ["body", "splits", 1, "category_id"],
                "code": ErrorCode.ARCHIVED,
                "detail": body["detail"],
            },
            {
                "loc": ["body", "splits", 2, "category_id"],
                "code": ErrorCode.ARCHIVED,
                "detail": body["detail"],
            },
        ]

    async def test_create_transaction_splits_with_unknown_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(UNKNOWN_ID, "200.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "splits", 1, "category_id"])

    async def test_create_transaction_without_token(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=payload,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()

    async def test_create_transaction_takes_cash_account_below_zero(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        """No account type blocks a balance below zero, cash included."""
        headers = authenticated_user["headers"]
        cash = await create_account(
            client,
            account_payload(
                name="Cash", currency_code=active_currency["code"], account_type=AccountType.CASH
            ),
            headers,
        )

        response = await client.post(
            API_TRANSACTIONS,
            json=transaction_payload(
                amount=CASH_EXPENSE,
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=cash["id"],
            ),
            headers=headers,
        )

        assert response.status_code == status.HTTP_201_CREATED

        account = (await client.get(f"/api/v1/accounts/{cash['id']}", headers=headers)).json()
        assert account["balance"] == f"-{CASH_EXPENSE}"

    async def test_create_transaction_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        payload = transaction_payload(
            amount=FRACTIONAL_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_create_transaction_fractional_split_amounts_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
            category_id=None,
            splits=[split_payload(amount=part) for part in FRACTIONAL_YEN_PARTS],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "splits", index, "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)
            for index in range(len(FRACTIONAL_YEN_PARTS))
        ]

    async def test_create_transaction_fractional_settled_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            settled_amount=FRACTIONAL_YEN,
            account_id=yen_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["body", "settled_amount"], FieldErrorCode.DECIMAL_MAX_PLACES
        )

    async def test_create_transaction_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN
        assert response.json()["settled_amount"] == WHOLE_YEN

    async def test_create_transaction_whole_settled_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            settled_amount=WHOLE_YEN,
            account_id=yen_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["settled_amount"] == WHOLE_YEN

    async def test_create_transaction_unscaled_whole_amount_returned_at_storage_scale(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        payload = transaction_payload(
            amount=UNSCALED_WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN
        assert response.json()["settled_amount"] == WHOLE_YEN

    async def test_create_transaction_unscaled_whole_split_amounts_returned_at_storage_scale(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        created_category: CategoryData,
    ):
        payload = transaction_payload(
            amount=UNSCALED_WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
            splits=[
                split_payload(created_category["id"], part) for part in UNSCALED_WHOLE_YEN_PARTS
            ],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert [split["amount"] for split in response.json()["splits"]] == WHOLE_YEN_PARTS

    async def test_create_transaction_splits_settled_in_whole_currency_are_whole(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Settled parts round to the step of the account currency, not the receipt one."""
        payload = transaction_payload(
            amount=SPLIT_DOLLARS,
            currency_code=active_currency["code"],
            settled_amount=SPLIT_SETTLED_YEN,
            account_id=yen_account["id"],
            splits=[split_payload(created_category["id"], part) for part in SPLIT_DOLLAR_PARTS],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert [
            split["settled_amount"] for split in response.json()["splits"]
        ] == SPLIT_SETTLED_YEN_PARTS

    async def test_create_transaction_splits_below_settled_step_settle_as_zero(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Parts worth less than a yen each still settle within the charged amount: the whole
        yen go to some parts and the rest settle as zero, none goes below zero."""
        payload = transaction_payload(
            amount=HALF_YEN_SPLIT_DOLLARS,
            currency_code=active_currency["code"],
            settled_amount=HALF_YEN_SPLIT_SETTLED_YEN,
            account_id=yen_account["id"],
            splits=[
                split_payload(created_category["id"], part) for part in HALF_YEN_SPLIT_DOLLAR_PARTS
            ],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert [
            split["settled_amount"] for split in response.json()["splits"]
        ] == HALF_YEN_SPLIT_SETTLED_YEN_PARTS

    async def test_create_transaction_fractional_amounts_in_two_currencies_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        won_account: AccountData,
    ):
        payload = transaction_payload(
            amount=FRACTIONAL_YEN,
            currency_code=yen_currency["code"],
            settled_amount=FRACTIONAL_WON,
            account_id=won_account["id"],
        )

        response = await client.post(
            API_TRANSACTIONS, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES),
            (["body", "settled_amount"], FieldErrorCode.DECIMAL_MAX_PLACES),
        ]


class TestGetTransactions:
    async def test_get_transactions_empty(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["items"] == []

    async def test_get_transactions_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        items = body["items"]

        assert body["limit"] == 20
        assert len(items) == 1
        assert items[0]["id"] == created_transaction["id"]
        assert items[0]["date"] == created_transaction["date"]
        assert items[0]["amount"] == created_transaction["amount"]
        assert items[0]["type"] == created_transaction["type"]
        assert items[0]["currency_code"] == created_transaction["currency_code"]
        assert items[0]["category_id"] == created_transaction["category_id"]
        assert items[0]["description"] == created_transaction["description"]
        assert items[0]["user_id"] == authenticated_user["user"]["id"]
        assert items[0]["created_at"] is not None
        assert "updated_at" in items[0]

    async def test_get_transactions_returns_only_own_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        other_account = await create_account(
            client,
            account_payload(currency_code=active_currency["code"]),
            other_authenticated_user["headers"],
        )

        other_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="999.00",
                currency_code=active_currency["code"],
                account_id=other_account["id"],
            ),
            other_authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 1

        ids = {transaction["id"] for transaction in items}

        assert created_transaction["id"] in ids
        assert other_transaction["id"] not in ids

    async def test_get_transactions_pagination_limit(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        first_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="200.00",
                currency_code=active_currency["code"],
                description="Second transaction",
                account_id=created_transaction["account_id"],
            ),
            authenticated_user["headers"],
        )

        second_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="300.00",
                currency_code=active_currency["code"],
                description="Third transaction",
                account_id=created_transaction["account_id"],
            ),
            authenticated_user["headers"],
        )

        limit = 2

        response = await client.get(
            API_TRANSACTIONS,
            params={"limit": limit},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == limit

        all_ids = {
            created_transaction["id"],
            first_transaction["id"],
            second_transaction["id"],
        }
        returned_ids = {transaction["id"] for transaction in items}

        assert len(returned_ids) == limit
        assert returned_ids.issubset(all_ids)

    async def test_get_transactions_pagination_cursor_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        for description in ("Second transaction", "Third transaction"):
            await create_transaction(
                client,
                transaction_payload(
                    currency_code=active_currency["code"],
                    description=description,
                    account_id=created_transaction["account_id"],
                ),
                authenticated_user["headers"],
            )

        all_body = await get_page(client, authenticated_user["headers"])

        assert len(all_body["items"]) == 3

        limit = 1
        first_body = await get_page(client, authenticated_user["headers"], limit=limit)

        second_body = await get_page(
            client,
            authenticated_user["headers"],
            limit=limit,
            cursor=first_body["next_cursor"],
        )

        assert [item["id"] for item in first_body["items"]] == [all_body["items"][0]["id"]]
        assert [item["id"] for item in second_body["items"]] == [all_body["items"][1]["id"]]
        assert second_body["next_cursor"] is not None

    async def test_get_transactions_pagination_envelope(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                amount="200.00",
                currency_code=active_currency["code"],
                description="Second transaction",
                account_id=created_transaction["account_id"],
            ),
            authenticated_user["headers"],
        )

        limit = 1
        response = await client.get(
            API_TRANSACTIONS,
            params={"limit": limit},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert set(body) == {"items", "limit", "next_cursor"}
        assert body["limit"] == limit
        assert body["next_cursor"] is not None
        assert len(body["items"]) == limit

    async def test_get_transactions_cursor_after_last_row_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        await create_transaction(
            client,
            transaction_payload(
                currency_code=active_currency["code"],
                account_id=created_transaction["account_id"],
            ),
            authenticated_user["headers"],
        )

        # Same date, so the newer id comes first and the fixture transaction is the last row
        first_body = await get_page(client, authenticated_user["headers"], limit=1)

        assert first_body["items"][0]["id"] != created_transaction["id"]

        await delete_transaction(client, created_transaction["id"], authenticated_user["headers"])

        body = await get_page(
            client,
            authenticated_user["headers"],
            limit=1,
            cursor=first_body["next_cursor"],
        )

        assert body["items"] == []
        assert body["next_cursor"] is None

    async def test_get_transactions_transfer_sides_with_counterpart(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        uah_account: AccountData,
        created_transfer: TransferData,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 2

        sides = sides_by_account(items)

        from_side = sides[created_account["id"]]
        to_side = sides[uah_account["id"]]

        assert from_side["type"] == "EXPENSE"
        assert from_side["kind"] == "TRANSFER"
        assert from_side["amount"] == created_transfer["from_amount"]
        assert from_side["currency_code"] == created_account["currency_code"]
        assert from_side["category_id"] is None
        assert from_side["transfer_group_id"] == created_transfer["transfer_group_id"]
        assert from_side["counterpart_account_id"] == uah_account["id"]

        assert to_side["type"] == "INCOME"
        assert to_side["kind"] == "TRANSFER"
        assert to_side["amount"] == created_transfer["to_amount"]
        assert to_side["currency_code"] == uah_account["currency_code"]
        assert to_side["transfer_group_id"] == created_transfer["transfer_group_id"]
        assert to_side["counterpart_account_id"] == created_account["id"]

    async def test_get_transactions_filter_by_account_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        uah_account: AccountData,
        created_transfer: TransferData,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params={"account_id": uah_account["id"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 1
        assert items[0]["account_id"] == uah_account["id"]
        assert items[0]["type"] == "INCOME"

    async def test_get_transactions_filter_by_account_id_excludes_others(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        another_account = await create_account(
            client,
            account_payload(name="Savings", currency_code=active_currency["code"]),
            authenticated_user["headers"],
        )

        target_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        other_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="200.00",
                currency_code=active_currency["code"],
                account_id=another_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"account_id": created_account["id"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert target_transaction["id"] in ids
        assert other_transaction["id"] not in ids

    async def test_get_transactions_flags_splits_without_details(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        created_split_transaction: TransactionData,
    ):
        """The list carries the flag only: the full breakdown is one request away."""
        response = await client.get(
            API_TRANSACTIONS,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        rows = {row["id"]: row for row in response.json()["items"]}

        assert rows[created_split_transaction["id"]]["has_splits"] is True
        assert "splits" not in rows[created_split_transaction["id"]]

        assert rows[created_transaction["id"]]["has_splits"] is False
        assert "splits" not in rows[created_transaction["id"]]

    async def test_get_transactions_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(
            API_TRANSACTIONS,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestGetTransactionsFilters:
    async def test_get_transactions_filter_by_type(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        expense_transaction = await create_transaction(
            client,
            transaction_payload(
                transaction_type="EXPENSE",
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        income_transaction = await create_transaction(
            client,
            transaction_payload(
                transaction_type="INCOME",
                amount="500.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"type": "INCOME"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert income_transaction["id"] in ids
        assert expense_transaction["id"] not in ids
        assert all(transaction["type"] == "INCOME" for transaction in items)

    async def test_get_transactions_filter_by_currency_code(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        usd_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"currency_code": active_currency["code"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert usd_transaction["id"] in ids
        assert all(transaction["currency_code"] == active_currency["code"] for transaction in items)

    async def test_get_transactions_filter_currency_code_normalized(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        created_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"currency_code": active_currency["code"].lower()},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert created_transaction["id"] in ids
        assert all(transaction["currency_code"] == active_currency["code"] for transaction in items)

    async def test_get_transactions_filter_by_category_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        categorized_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="100.00",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        uncategorized_transaction = await create_transaction(
            client,
            transaction_payload(
                amount="200.00",
                currency_code=active_currency["code"],
                category_id=None,
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"category_id": created_category["id"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert categorized_transaction["id"] in ids
        assert uncategorized_transaction["id"] not in ids
        assert all(transaction["category_id"] == created_category["id"] for transaction in items)

    async def test_get_transactions_filter_by_category_reports_no_more_for_filtered_set(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        for index in range(2):
            await create_transaction(
                client,
                transaction_payload(
                    amount=f"{(index + 1) * 100}.00",
                    currency_code=active_currency["code"],
                    category_id=created_category["id"],
                    account_id=created_account["id"],
                ),
                authenticated_user["headers"],
            )

        for index in range(2):
            await create_transaction(
                client,
                transaction_payload(
                    amount=f"{(index + 3) * 100}.00",
                    currency_code=active_currency["code"],
                    category_id=None,
                    account_id=created_account["id"],
                ),
                authenticated_user["headers"],
            )

        limit = 2
        response = await client.get(
            API_TRANSACTIONS,
            params={"category_id": created_category["id"], "limit": limit},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert len(body["items"]) == limit
        assert body["next_cursor"] is None

    async def test_get_transactions_filter_by_start_date(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        old_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-01-01",
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        new_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-01",
                amount="200.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"start_date": "2026-02-01"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert new_transaction["id"] in ids
        assert old_transaction["id"] not in ids
        assert all(transaction["date"] >= "2026-02-01" for transaction in items)

    async def test_get_transactions_filter_by_end_date(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        old_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-01-01",
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        new_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-01",
                amount="200.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"end_date": "2026-01-31"},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert old_transaction["id"] in ids
        assert new_transaction["id"] not in ids
        assert all(transaction["date"] <= "2026-01-31" for transaction in items)

    async def test_get_transactions_filter_by_date_range(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        before_range_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-01-01",
                amount="100.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        in_range_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="200.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        after_range_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-03-10",
                amount="300.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={
                "start_date": "2026-02-01",
                "end_date": "2026-02-28",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert in_range_transaction["id"] in ids
        assert before_range_transaction["id"] not in ids
        assert after_range_transaction["id"] not in ids
        assert all("2026-02-01" <= transaction["date"] <= "2026-02-28" for transaction in items)

    async def test_get_transactions_combined_filters(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        matching_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="100.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        wrong_type_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="200.00",
                transaction_type="INCOME",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        wrong_category_transaction = await create_transaction(
            client,
            transaction_payload(
                date="2026-02-15",
                amount="300.00",
                transaction_type="EXPENSE",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={
                "type": "EXPENSE",
                "currency_code": active_currency["code"],
                "category_id": created_category["id"],
                "start_date": "2026-02-01",
                "end_date": "2026-02-28",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]
        ids = {transaction["id"] for transaction in items}

        assert matching_transaction["id"] in ids
        assert wrong_type_transaction["id"] not in ids
        assert wrong_category_transaction["id"] not in ids

    async def test_get_transactions_date_range_over_one_year_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        start_date = date(2026, 1, 1)
        end_date = start_date + timedelta(days=MAX_DATE_RANGE_DAYS + 1)
        response = await client.get(
            API_TRANSACTIONS,
            params={"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["items"] == []

    async def test_get_transactions_invalid_date_range_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params={
                "start_date": "2026-03-01",
                "end_date": "2026-02-01",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query", "end_date"]

    @pytest.mark.parametrize(
        "params, reason",
        [
            ({"type": "wrong"}, "invalid_type"),
            ({"currency_code": "US"}, "currency_code_too_short"),
            ({"currency_code": "USDD"}, "currency_code_too_long"),
            ({"start_date": "not-a-date"}, "invalid_start_date"),
            ({"end_date": "not-a-date"}, "invalid_end_date"),
            ({"category_id": "abc"}, "invalid_category_id"),
        ],
    )
    async def test_get_transactions_invalid_filters_fail(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        params: dict[str, object],
        reason: str,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params=params,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        field_name = next(iter(params))
        assert response.json()["errors"][0]["loc"] == ["query", field_name]

    async def test_get_transactions_account_id_over_max_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params={"account_id": OVER_MAX_ID},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "account_id"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_get_transactions_filter_by_category_includes_subcategories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """A subcategory's transaction is listed under the category; a receipt split across
        the category and its subcategory is listed once."""
        headers = authenticated_user["headers"]

        subcategory = await create_category(
            client, category_payload(SUBCATEGORY_NAME, parent_id=created_category["id"]), headers
        )

        subcategory_transaction = await create_transaction(
            client,
            transaction_payload(
                amount=SUBCATEGORY_AMOUNT,
                currency_code=active_currency["code"],
                category_id=subcategory["id"],
                account_id=created_account["id"],
            ),
            headers,
        )

        split_transaction = await create_transaction(
            client,
            transaction_payload(
                amount=str(Decimal(PARENT_PART) + Decimal(SUBCATEGORY_PART)),
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(created_category["id"], PARENT_PART),
                    split_payload(subcategory["id"], SUBCATEGORY_PART),
                ],
            ),
            headers,
        )

        response = await client.get(
            API_TRANSACTIONS, params={"category_id": created_category["id"]}, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert sorted(transaction["id"] for transaction in response.json()["items"]) == sorted(
            [subcategory_transaction["id"], split_transaction["id"]]
        )


class TestPaginationBoundaries:
    async def test_get_transactions_limit_above_max_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        invalid_limit = MAX_RECORD_PAGE_SIZE + 1
        response = await client.get(
            API_TRANSACTIONS,
            params={"limit": invalid_limit},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["errors"][0]["loc"] == ["query", "limit"]

    @pytest.mark.parametrize(
        "offset",
        [
            pytest.param(0, id="offset_zero"),
            pytest.param(20, id="offset_positive"),
            pytest.param(-1, id="offset_negative"),
        ],
    )
    async def test_get_transactions_offset_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        offset: int,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params={"offset": offset},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        body = response.json()

        assert len(body["errors"]) == 1
        assert body["errors"][0]["loc"] == ["query", "offset"]
        assert body["errors"][0]["code"] == EXTRA_FORBIDDEN

    @pytest.mark.parametrize(
        "params, reason",
        [
            ({"limit": 0}, "limit_zero"),
            ({"limit": -1}, "limit_negative"),
        ],
    )
    async def test_get_transactions_invalid_pagination_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        params: dict[str, object],
        reason: str,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params=params,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert response.json()["errors"][0]["loc"] == ["query", "limit"]

    async def test_get_transactions_limit_at_max_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTIONS,
            params={"limit": MAX_RECORD_PAGE_SIZE},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK


class TestGetTransactionsCursor:
    async def test_get_transactions_all_pages_return_each_transaction_once_in_order(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        dates = ["2026-03-05", "2026-03-01", "2026-03-09", "2026-03-03", "2026-03-07"]
        created = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            dates,
        )
        limit = 2

        pages = await get_all_pages(client, authenticated_user["headers"], limit=limit)

        returned_ids = [item["id"] for page in pages for item in page["items"]]
        full_pages, last_page_size = divmod(len(dates), limit)

        assert returned_ids == listing_order(created)
        assert [len(page["items"]) for page in pages] == [limit] * full_pages + [last_page_size]
        assert all(page["limit"] == limit for page in pages)

    async def test_get_transactions_same_date_across_page_boundary_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        same_day = "2026-03-05"
        created = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            [same_day] * 5,
        )

        pages = await get_all_pages(client, authenticated_user["headers"], limit=2)

        returned_ids = [item["id"] for page in pages for item in page["items"]]

        assert returned_ids == listing_order(created)

    async def test_get_transactions_new_transaction_between_pages_no_duplicate(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        created = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-03-02", "2026-03-03"],
        )
        expected_ids = listing_order(created)

        first_body = await get_page(client, authenticated_user["headers"], limit=2)

        await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-20"],
        )

        second_body = await get_page(
            client, authenticated_user["headers"], limit=2, cursor=first_body["next_cursor"]
        )

        assert [item["id"] for item in first_body["items"]] == expected_ids[:2]
        assert [item["id"] for item in second_body["items"]] == expected_ids[2:]

    async def test_get_transactions_deleted_last_row_of_page_no_gap(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        created = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-03-02", "2026-03-03", "2026-03-04"],
        )
        expected_ids = listing_order(created)

        first_body = await get_page(client, authenticated_user["headers"], limit=2)

        last_of_first_page = first_body["items"][-1]["id"]

        assert last_of_first_page == expected_ids[1]

        await delete_transaction(client, last_of_first_page, authenticated_user["headers"])

        second_body = await get_page(
            client, authenticated_user["headers"], limit=2, cursor=first_body["next_cursor"]
        )

        assert [item["id"] for item in second_body["items"]] == expected_ids[2:]

    async def test_get_transactions_count_multiple_of_limit_last_page_has_no_cursor(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        limit = 2
        await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-03-02", "2026-03-03", "2026-03-04"],
        )

        pages = await get_all_pages(client, authenticated_user["headers"], limit=limit)

        assert [len(page["items"]) for page in pages] == [limit, limit]
        assert pages[0]["next_cursor"] is not None
        assert pages[-1]["next_cursor"] is None

    async def test_get_transactions_cursor_with_filters_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        created = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-03-02", "2026-03-03"],
        )

        pages = await get_all_pages(
            client,
            authenticated_user["headers"],
            limit=1,
            account_id=created_account["id"],
            currency_code=active_currency["code"].lower(),
        )

        returned_ids = [item["id"] for page in pages for item in page["items"]]

        assert returned_ids == listing_order(created)

    async def test_get_transactions_malformed_cursor_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        malformed_cursor = "not-a-cursor!"
        response = await client.get(
            API_TRANSACTIONS,
            params={"cursor": malformed_cursor},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "cursor"], FieldErrorCode.INVALID_FORMAT)

    async def test_get_transactions_empty_cursor_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}?cursor=",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "cursor"], FieldErrorCode.INVALID_FORMAT)

    async def test_get_transactions_cursor_of_other_filters_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-03-02"],
        )

        first_body = await get_page(
            client, authenticated_user["headers"], limit=1, account_id=created_account["id"]
        )

        response = await client.get(
            API_TRANSACTIONS,
            params={"limit": 1, "cursor": first_body["next_cursor"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "cursor"], FieldErrorCode.CURSOR_MISMATCH)

    async def test_get_transactions_cursor_of_other_user_shows_only_own_transactions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        other_account = await create_account(
            client,
            account_payload(currency_code=active_currency["code"]),
            other_authenticated_user["headers"],
        )
        own = await create_transactions_on(
            client,
            authenticated_user["headers"],
            created_account["id"],
            active_currency["code"],
            ["2026-03-02", "2026-03-01"],
        )
        others = await create_transactions_on(
            client,
            other_authenticated_user["headers"],
            other_account["id"],
            active_currency["code"],
            ["2026-03-01", "2026-02-01"],
        )

        own_first_page = await get_page(client, authenticated_user["headers"], limit=1)

        body = await get_page(
            client,
            other_authenticated_user["headers"],
            cursor=own_first_page["next_cursor"],
        )

        returned_ids = {item["id"] for item in body["items"]}

        assert returned_ids == {transaction["id"] for transaction in others}
        assert returned_ids.isdisjoint(transaction["id"] for transaction in own)
        assert all(
            item["user_id"] == other_authenticated_user["user"]["id"] for item in body["items"]
        )


class TestGetTransactionById:
    async def test_get_transaction_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction["id"]
        assert body["date"] == created_transaction["date"]
        assert body["amount"] == created_transaction["amount"]
        assert body["type"] == created_transaction["type"]
        assert body["currency_code"] == created_transaction["currency_code"]
        assert body["category_id"] == created_transaction["category_id"]
        assert body["description"] == created_transaction["description"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_get_transaction_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{UNKNOWN_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_get_transaction_id_over_max_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{OVER_MAX_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["path", "transaction_id"], FieldErrorCode.LESS_THAN_EQUAL
        )

    async def test_get_transaction_regular_without_counterpart(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        """Mirror of the test above: a normal transaction must not gain transfer fields."""
        created = await create_transaction(
            client,
            transaction_payload(
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_TRANSACTIONS}/{created['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["kind"] == "REGULAR"
        assert body["transfer_group_id"] is None
        assert body["counterpart_account_id"] is None

    async def test_get_transaction_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_get_transaction_of_other_user_answers_like_missing(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        headers = other_authenticated_user["headers"]

        foreign = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}", headers=headers
        )
        missing = await client.get(f"{API_TRANSACTIONS}/{UNKNOWN_ID}", headers=headers)

        assert foreign.status_code == status.HTTP_404_NOT_FOUND
        assert foreign.status_code == missing.status_code
        assert foreign.json() == missing.json()

    async def test_get_transaction_invalid_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/abc",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_get_transaction_with_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
        created_category: CategoryData,
        second_category: CategoryData,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_split_transaction["id"]
        assert body["category_id"] is None
        assert body["has_splits"] is True

        assert len(body["splits"]) == 2

        assert body["splits"][0]["category_id"] == created_category["id"]
        assert body["splits"][0]["amount"] == "800.00"
        assert body["splits"][0]["description"] == "Groceries"

        assert body["splits"][1]["category_id"] == second_category["id"]
        assert body["splits"][1]["amount"] == "200.00"
        assert body["splits"][1]["description"] == "Household"

    async def test_get_transaction_without_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        """Mirror of the test above: a plain transaction must not gain split fields."""
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["has_splits"] is False
        assert body["splits"] is None

    async def test_get_transaction_with_splits_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
    ):
        """Splits carry no owner of their own: they are reachable only through the transaction."""
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_get_transaction_without_token(
        self,
        client: AsyncClient,
        created_transaction: TransactionData,
    ):
        response = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestUpdateTransaction:
    async def test_update_transaction_keeps_incompatible_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=category["id"],
        )
        created = await create_transaction(client, payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK
        new_description = "Corrected description"
        payload["description"] = new_description

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["description"] == new_description
        assert response.json()["type"] == created["type"]

    async def test_update_transaction_splits_keeps_incompatible_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        created = await create_transaction(client, payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK
        new_description = "Corrected description"
        payload["description"] = new_description

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["description"] == new_description
        assert response.json()["type"] == created["type"]

    async def test_update_transaction_changing_type_with_opposite_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=category["id"],
        )
        created = await create_transaction(client, payload, headers)
        payload["type"] = "INCOME"

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        unchanged = await client.get(f"{API_TRANSACTIONS}/{created['id']}", headers=headers)
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_transaction_splits_changing_type_with_opposite_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        second_category = await create_category(
            client,
            category_payload(name="Second expense category", category_type=CategoryType.EXPENSE),
            headers,
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=None,
            splits=[
                split_payload(category["id"], split_amount),
                split_payload(second_category["id"], split_amount),
            ],
        )
        created = await create_transaction(client, payload, headers)
        payload["type"] = "INCOME"

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        body = response.json()
        assert body["code"] == ErrorCode.TYPE_MISMATCH
        assert body["errors"] == [
            {
                "loc": ["body", "splits", 0, "category_id"],
                "code": ErrorCode.TYPE_MISMATCH,
                "detail": body["detail"],
            },
            {
                "loc": ["body", "splits", 1, "category_id"],
                "code": ErrorCode.TYPE_MISMATCH,
                "detail": body["detail"],
            },
        ]

        unchanged = await client.get(f"{API_TRANSACTIONS}/{created['id']}", headers=headers)
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_transaction_attaching_opposite_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=category["id"],
        )
        original_payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )
        created = await create_transaction(client, original_payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        unchanged = await client.get(f"{API_TRANSACTIONS}/{created['id']}", headers=headers)
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_transaction_splits_attaching_opposite_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_payload(
            amount=amount,
            currency_code=active_currency["code"],
            account_id=created_account["id"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        original_payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )
        created = await create_transaction(client, original_payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "splits", 0, "category_id"])

        unchanged = await client.get(f"{API_TRANSACTIONS}/{created['id']}", headers=headers)
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_transaction_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            date="2026-05-10",
            amount="250.00",
            transaction_type="INCOME",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            description="Updated transaction",
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction["id"]
        assert body["date"] == payload["date"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["category_id"] == payload["category_id"]
        assert body["description"] == payload["description"]
        assert body["account_id"] == created_transaction["account_id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_update_transaction_without_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            date="2026-05-10",
            amount="250.00",
            transaction_type="INCOME",
            currency_code=active_currency["code"],
            category_id=None,
            description="Updated without category",
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction["id"]
        assert body["category_id"] is None
        assert body["description"] == payload["description"]
        assert body["account_id"] == created_transaction["account_id"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_update_transaction_zero_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="0.00",
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction["id"]
        assert body["amount"] == "0.00"

    async def test_update_transaction_different_currency_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        uah_account: AccountData,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="24.00",
            currency_code=active_currency["code"],
            settled_amount="1050.00",
            account_id=uah_account["id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction["id"]
        assert body["account_id"] == uah_account["id"]

        assert body["amount"] == payload["amount"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["settled_amount"] == payload["settled_amount"]
        assert body["settled_currency_code"] == uah_account["currency_code"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_update_transaction_redundant_settled_amount_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="24.00",
            currency_code=active_currency["code"],
            settled_amount="1050.00",
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_update_transaction_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"], account_id=created_account["id"]
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{UNKNOWN_ID}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_update_transaction_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_update_transaction_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        other_category = await create_category(
            client,
            category_payload(
                name="Other user category for update",
            ),
            other_authenticated_user["headers"],
        )

        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=other_category["id"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_update_transaction_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=archived_category["id"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "detail" in response.json()

    async def test_update_transaction_with_unknown_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            category_id=UNKNOWN_ID,
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_update_transaction_with_inactive_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        inactive_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=inactive_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "detail" in response.json()

    async def test_update_transaction_with_unknown_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        payload = transaction_payload(
            currency_code="XXX",
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_update_transaction_currency_code_normalized(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"].lower(),
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["currency_code"] == active_currency["code"]

    @pytest.mark.parametrize(
        "payload_update, reason",
        [
            ({"date": "not-a-date"}, "invalid_date_format"),
            ({"date": None}, "date_null"),
            ({"amount": "-1.00"}, "negative_amount"),
            ({"amount": None}, "amount_null"),
            ({"type": None}, "type_null"),
            ({"type": "wrong"}, "invalid_type"),
            ({"currency_code": None}, "currency_code_null"),
            ({"currency_code": "US"}, "currency_code_too_short"),
            ({"currency_code": "USDD"}, "currency_code_too_long"),
            ({"description": "x" * 1025}, "description_too_long"),
            ({"account_id": None}, "account_id_null"),
            ({"account_id": "abc"}, "account_id_not_int"),
        ],
    )
    async def test_update_transaction_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
        payload_update: dict[str, object],
        reason: str,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        payload.update(payload_update)

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    @pytest.mark.parametrize(
        "missing_field",
        [
            "date",
            "amount",
            "type",
            "currency_code",
            "account_id",
        ],
    )
    async def test_update_transaction_required_fields_missing(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
        missing_field: str,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        payload.pop(missing_field)

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, missing_field
        assert "detail" in response.json()

    async def test_update_transaction_invalid_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=created_account["id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/abc",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_update_transaction_change_account_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        another_account = await create_account(
            client,
            account_payload(name="Cash", currency_code=active_currency["code"]),
            authenticated_user["headers"],
        )

        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=another_account["id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["account_id"] == another_account["id"]

    async def test_update_transaction_to_archived_account_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        archived_account: AccountData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=archived_account["id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "detail" in response.json()

    async def test_update_transaction_on_archived_account_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        archive_response = await client.delete(
            f"/api/v1/accounts/{created_transaction['account_id']}",
            headers=authenticated_user["headers"],
        )

        assert archive_response.status_code == status.HTTP_204_NO_CONTENT

        payload = transaction_payload(
            amount="777.00",
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == "777.00"

    async def test_update_transaction_different_currency_without_settled_amount(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        second_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=second_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_update_transaction_keeps_archived_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        created_transaction = await create_transaction(
            client,
            transaction_payload(
                category_id=created_category["id"],
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            authenticated_user["headers"],
        )

        await archive_category(
            client,
            created_category["id"],
            authenticated_user["headers"],
        )

        payload = transaction_payload(
            amount="777.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["amount"] == "777.00"
        assert body["category_id"] == created_category["id"]

    async def test_update_transaction_transfer_side_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_transfer: TransferData,
    ):
        """One side cannot be edited alone: the pair would go out of balance."""
        headers = authenticated_user["headers"]

        registry = await client.get(API_TRANSACTIONS, headers=headers)
        side = sides_by_account(registry.json()["items"])[created_account["id"]]

        payload = transaction_payload(
            amount="9999.00",
            currency_code=side["currency_code"],
            account_id=side["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{side['id']}",
            json=payload,
            headers=headers,
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_no_field_errors(response, ErrorCode.PARTIAL_UPDATE_NOT_ALLOWED)

    async def test_update_transaction_replaces_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            description="ATB, corrected",
            account_id=created_split_transaction["account_id"],
            splits=[
                split_payload(created_category["id"], "700.00", "Groceries"),
                split_payload(second_category["id"], "300.00", "Household"),
            ],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_split_transaction["id"]
        assert body["description"] == payload["description"]
        assert body["has_splits"] is True

        assert len(body["splits"]) == 2
        assert body["splits"][0]["amount"] == "700.00"
        assert body["splits"][1]["amount"] == "300.00"

        get_response = await client.get(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert [split["amount"] for split in get_response.json()["splits"]] == ["700.00", "300.00"]

    async def test_update_transaction_without_splits_drops_them(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """PUT replaces the resource: a breakdown left out of the request is gone."""
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            account_id=created_split_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["category_id"] == created_category["id"]
        assert body["has_splits"] is False
        assert body["splits"] is None

        get_response = await client.get(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert get_response.json()["has_splits"] is False
        assert get_response.json()["splits"] is None

    async def test_update_transaction_adds_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
            splits=[
                split_payload(created_category["id"], "600.00"),
                split_payload(second_category["id"], "400.00"),
            ],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["category_id"] is None
        assert body["has_splits"] is True
        assert len(body["splits"]) == 2

    async def test_update_transaction_keeps_archived_split_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """A category archived after the fact must not make its transaction uneditable."""
        created = await create_transaction(
            client,
            transaction_payload(
                amount="1000.00",
                currency_code=active_currency["code"],
                account_id=created_account["id"],
                splits=[
                    split_payload(created_category["id"], "800.00"),
                    split_payload(second_category["id"], "200.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        await archive_category(client, second_category["id"], authenticated_user["headers"])

        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            description="Edited after archiving",
            account_id=created_account["id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(second_category["id"], "200.00"),
            ],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["description"] == payload["description"]
        assert body["splits"][1]["category_id"] == second_category["id"]

    async def test_update_transaction_new_archived_split_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
        created_category: CategoryData,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """Mirror of the test above: attaching an archived category anew is still refused."""
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(archived_category["id"], "200.00"),
            ],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "splits", 1, "category_id"])

    async def test_update_transaction_splits_sum_mismatch_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
        created_category: CategoryData,
        second_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            amount="1000.00",
            currency_code=active_currency["code"],
            account_id=created_split_transaction["account_id"],
            splits=[
                split_payload(created_category["id"], "800.00"),
                split_payload(second_category["id"], "300.00"),
            ],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_update_transaction_without_token(
        self,
        client: AsyncClient,
        created_transaction: TransactionData,
        active_currency: CurrencyData,
    ):
        payload = transaction_payload(
            currency_code=active_currency["code"],
            account_id=created_transaction["account_id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            json=payload,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()

    async def test_update_transaction_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
        )
        created = await create_transaction(client, payload, headers)
        payload["amount"] = FRACTIONAL_YEN

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_update_transaction_fractional_split_amounts_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
    ):
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
            category_id=None,
        )
        created = await create_transaction(client, payload, headers)
        payload["splits"] = [split_payload(amount=part) for part in FRACTIONAL_YEN_PARTS]

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "splits", index, "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)
            for index in range(len(FRACTIONAL_YEN_PARTS))
        ]

    async def test_update_transaction_fractional_settled_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            currency_code=active_currency["code"],
            settled_amount=WHOLE_YEN,
            account_id=yen_account["id"],
        )
        created = await create_transaction(client, payload, headers)
        payload["settled_amount"] = FRACTIONAL_YEN

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["body", "settled_amount"], FieldErrorCode.DECIMAL_MAX_PLACES
        )

    async def test_update_transaction_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            currency_code=active_currency["code"],
            settled_amount=WHOLE_YEN,
            account_id=yen_account["id"],
        )
        created = await create_transaction(client, payload, headers)
        update_payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_account["currency_code"],
            account_id=yen_account["id"],
        )

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=update_payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == WHOLE_YEN
        assert response.json()["currency_code"] == yen_account["currency_code"]

    async def test_update_transaction_splits_settled_in_whole_currency_are_whole(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_account: AccountData,
        active_currency: CurrencyData,
        created_category: CategoryData,
    ):
        """Settled parts round to the step of the account currency, not the receipt one."""
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            amount=SPLIT_DOLLARS,
            currency_code=active_currency["code"],
            settled_amount=SPLIT_SETTLED_YEN,
            account_id=yen_account["id"],
            category_id=created_category["id"],
        )
        created = await create_transaction(client, payload, headers)
        payload["category_id"] = None
        payload["splits"] = [
            split_payload(created_category["id"], part) for part in SPLIT_DOLLAR_PARTS
        ]

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert [
            split["settled_amount"] for split in response.json()["splits"]
        ] == SPLIT_SETTLED_YEN_PARTS

    async def test_update_transaction_fractional_amounts_in_two_currencies_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        won_account: AccountData,
    ):
        headers = authenticated_user["headers"]
        payload = transaction_payload(
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
            settled_amount=WHOLE_WON,
            account_id=won_account["id"],
        )
        created = await create_transaction(client, payload, headers)
        payload["amount"] = FRACTIONAL_YEN
        payload["settled_amount"] = FRACTIONAL_WON

        response = await client.put(
            f"{API_TRANSACTIONS}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES),
            (["body", "settled_amount"], FieldErrorCode.DECIMAL_MAX_PLACES),
        ]


class TestDeleteTransaction:
    async def test_delete_transaction_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        response = await client.delete(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""

    async def test_delete_transaction_hard_delete_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        delete_response = await client.delete(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert delete_response.status_code == status.HTTP_204_NO_CONTENT

        get_response = await client.get(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert get_response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in get_response.json()

    async def test_delete_transaction_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_TRANSACTIONS}/{UNKNOWN_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_delete_transaction_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction: TransactionData,
    ):
        response = await client.delete(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert "detail" in response.json()

    async def test_delete_transaction_invalid_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_TRANSACTIONS}/abc",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_delete_transaction_transfer_side_removes_group(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        created_transfer: TransferData,
    ):
        headers = authenticated_user["headers"]

        registry = await client.get(API_TRANSACTIONS, headers=headers)
        side = sides_by_account(registry.json()["items"])[created_account["id"]]

        response = await client.delete(
            f"{API_TRANSACTIONS}/{side['id']}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        registry = await client.get(API_TRANSACTIONS, headers=headers)

        assert registry.json()["items"] == []

    async def test_delete_transaction_regular_removes_only_itself(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_account: AccountData,
        active_currency: CurrencyData,
        created_transfer: TransferData,
    ):
        """Mirror of the test above: the transfer branch must not fire for REGULAR."""
        headers = authenticated_user["headers"]

        regular = await create_transaction(
            client,
            transaction_payload(
                currency_code=active_currency["code"],
                account_id=created_account["id"],
            ),
            headers,
        )

        response = await client.delete(
            f"{API_TRANSACTIONS}/{regular['id']}",
            headers=headers,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        registry = await client.get(API_TRANSACTIONS, headers=headers)

        assert len(registry.json()["items"]) == 2

    async def test_delete_transaction_with_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_split_transaction: TransactionData,
    ):
        """Splits go with the transaction they explain — the database cascades them."""
        response = await client.delete(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        get_response = await client.get(
            f"{API_TRANSACTIONS}/{created_split_transaction['id']}",
            headers=authenticated_user["headers"],
        )

        assert get_response.status_code == status.HTTP_404_NOT_FOUND

    async def test_delete_transaction_without_token(
        self,
        client: AsyncClient,
        created_transaction: TransactionData,
    ):
        response = await client.delete(
            f"{API_TRANSACTIONS}/{created_transaction['id']}",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()
