from decimal import Decimal

import pytest
from fastapi import status
from httpx import AsyncClient

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import CategoryType
from app.schemas.pagination import MAX_PAGE_OFFSET
from app.schemas.validators import MAX_SPLITS
from tests.integration.endpoints.helpers import (
    FRACTIONAL_YEN,
    FRACTIONAL_YEN_PARTS,
    MAX_AMOUNT_VALUE,
    OVER_MAX_AMOUNT_VALUE,
    OVER_MAX_ID,
    UNSCALED_WHOLE_YEN,
    UNSCALED_WHOLE_YEN_PARTS,
    WHOLE_YEN,
    WHOLE_YEN_PARTS,
    archive_category,
    assert_field_error,
    assert_validation_error,
    category_payload,
    create_category,
    create_transaction_template,
    split_payload,
    transaction_template_payload,
)
from tests.integration.endpoints.types import (
    AuthenticatedUser,
    CategoryData,
    CurrencyData,
    TransactionTemplateData,
)
from tests.integration.helpers import UNKNOWN_ID

API_TRANSACTION_TEMPLATES = "/api/v1/transactions/templates"


@pytest.fixture
async def created_transaction_template(
    client: AsyncClient,
    authenticated_user: AuthenticatedUser,
    active_currency: CurrencyData,
):
    payload = transaction_template_payload(
        currency_code=active_currency["code"],
    )

    return await create_transaction_template(client, payload, authenticated_user["headers"])


class TestCreateTransactionTemplate:
    async def test_create_template_opposite_category_type_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_template_payload(
            amount=amount,
            currency_code=active_currency["code"],
            category_id=category["id"],
        )
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.post(API_TRANSACTION_TEMPLATES, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

    async def test_create_template_splits_opposite_category_type_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_template_payload(
            amount=amount,
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK

        response = await client.post(API_TRANSACTION_TEMPLATES, json=payload, headers=headers)

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "splits", 0, "category_id"])

    async def test_create_template_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            description="Daily lunch",
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None

        assert body["name"] == payload["name"]

        assert body["amount"] == payload["amount"]

        assert body["type"] == payload["type"]

        assert body["currency_code"] == payload["currency_code"]

        assert body["category_id"] == payload["category_id"]

        assert body["description"] == payload["description"]

        assert body["user_id"] == authenticated_user["user"]["id"]

        assert body["created_at"] is not None

        assert "updated_at" in body

    async def test_create_template_without_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None

        assert body["name"] == payload["name"]

        assert body["amount"] == payload["amount"]

        assert body["type"] == payload["type"]

        assert body["currency_code"] == payload["currency_code"]

        assert body["category_id"] is None

        assert body["description"] == payload["description"]

        assert body["user_id"] == authenticated_user["user"]["id"]

        assert body["created_at"] is not None

    async def test_create_template_zero_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount="0.00",
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None

        assert body["amount"] == payload["amount"]

        assert body["user_id"] == authenticated_user["user"]["id"]

        assert body["created_at"] is not None

    async def test_create_template_max_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount=MAX_AMOUNT_VALUE,
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == payload["amount"]

    async def test_create_template_amount_over_max_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount=OVER_MAX_AMOUNT_VALUE,
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_create_template_duplicate_name(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["id"] is not None

        assert body["user_id"] == authenticated_user["user"]["id"]

        assert body["created_at"] is not None

        duplicate_response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert duplicate_response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(duplicate_response, ErrorCode.ALREADY_EXISTS, ["body", "name"])

    async def test_create_template_same_name_for_different_users_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        assert response.json()["user_id"] == authenticated_user["user"]["id"]

        other_user_response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert other_user_response.status_code == status.HTTP_201_CREATED

        assert other_user_response.json()["user_id"] == other_authenticated_user["user"]["id"]

    async def test_create_template_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_create_template_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
            category_id=archived_category["id"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_create_template_with_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        household = await create_category(
            client, category_payload(name="Household"), authenticated_user["headers"]
        )

        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[
                split_payload(created_category["id"], "100.00", "Groceries"),
                split_payload(household["id"], "50.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["category_id"] is None

        assert body["has_splits"] is True

        assert len(body["splits"]) == 2

        assert all(split["id"] is not None for split in body["splits"])

        assert body["splits"][0]["category_id"] == created_category["id"]
        assert body["splits"][0]["amount"] == "100.00"
        assert body["splits"][0]["description"] == "Groceries"

        assert body["splits"][1]["category_id"] == household["id"]
        assert body["splits"][1]["amount"] == "50.00"
        assert body["splits"][1]["description"] is None

    async def test_create_template_splits_sum_mismatch_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[
                split_payload(created_category["id"], "100.00"),
                split_payload(None, "30.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "splits"], FieldErrorCode.MUST_MATCH)
        assert (
            response.json()["errors"][0]["detail"]
            == "Split amounts must add up to 150.00, got 130.00"
        )

    async def test_create_template_splits_with_own_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """A template is categorized either as a whole or per split, never both."""
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            splits=[
                split_payload(created_category["id"], "100.00"),
                split_payload(None, "49.99"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body"], FieldErrorCode.NOT_ALLOWED)

    async def test_create_template_single_split_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """One split is not a split: min_length rejects it before any custom rule."""
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(created_category["id"], "150.00")],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        errors = response.json()["errors"]

        assert any(error["code"] == "too_short" for error in errors)

    async def test_create_template_max_splits_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        split_amount = Decimal("10.00")
        payload = transaction_template_payload(
            amount=str(split_amount * MAX_SPLITS),
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(created_category["id"], str(split_amount))] * MAX_SPLITS,
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert len(response.json()["splits"]) == MAX_SPLITS

    async def test_create_template_too_many_splits_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        split_amount = Decimal("10.00")
        split_count = MAX_SPLITS + 1
        payload = transaction_template_payload(
            amount=str(split_amount * split_count),
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(created_category["id"], str(split_amount))] * split_count,
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        errors = response.json()["errors"]

        assert any(error["code"] == "too_long" for error in errors)

    async def test_create_template_split_amount_too_many_decimals_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """Precision is checked per split, before the parts are summed: 50.005 + 99.995 adds up."""
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[
                split_payload(created_category["id"], "50.005"),
                split_payload(None, "99.995"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        errors = response.json()["errors"]
        assert [error["code"] for error in errors] == [
            FieldErrorCode.DECIMAL_MAX_PLACES,
            FieldErrorCode.DECIMAL_MAX_PLACES,
        ]
        assert [error["loc"] for error in errors] == [
            ["body", "splits", 0, "amount"],
            ["body", "splits", 1, "amount"],
        ]

    async def test_create_template_split_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """Ownership is enforced on split categories, not just the template's own."""
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[
                split_payload(created_category["id"], "100.00"),
                split_payload(None, "50.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "splits", 0, "category_id"])

    async def test_create_template_split_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount="150.00",
            currency_code=active_currency["code"],
            category_id=None,
            splits=[
                split_payload(archived_category["id"], "100.00"),
                split_payload(None, "50.00"),
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "splits", 0, "category_id"])

    async def test_create_template_with_unknown_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
            category_id=UNKNOWN_ID,
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_create_template_with_inactive_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        inactive_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=inactive_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_create_template_with_unknown_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        payload = transaction_template_payload(
            currency_code="XXX",
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_create_template_currency_code_normalized(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"].lower(),
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        assert response.json()["currency_code"] == active_currency["code"]

    @pytest.mark.parametrize(
        "payload_update, reason",
        [
            ({"name": ""}, "empty_name"),
            ({"name": "   "}, "blank_name"),
            ({"name": "a" * 101}, "name_too_long"),
            ({"name": None}, "name_null"),
            ({"amount": "-1.00"}, "negative_amount"),
            ({"amount": None}, "amount_null"),
            ({"type": None}, "type_null"),
            ({"type": "wrong"}, "invalid_type"),
            ({"currency_code": None}, "currency_code_null"),
            ({"currency_code": "US"}, "currency_code_too_short"),
            ({"currency_code": "USDD"}, "currency_code_too_long"),
            ({"description": "x" * 1025}, "description_too_long"),
        ],
    )
    async def test_create_template_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        payload_update: dict[str, object],
        reason: str,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        payload.update(payload_update)

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    @pytest.mark.parametrize(
        "missing_field",
        [
            "name",
            "amount",
            "type",
            "currency_code",
        ],
    )
    async def test_create_template_required_fields_missing(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        missing_field: str,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        payload.pop(missing_field)

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, missing_field
        assert "detail" in response.json()

    async def test_create_template_without_token(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES,
            json=payload,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_create_template_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount=FRACTIONAL_YEN, currency_code=yen_currency["code"]
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_create_template_fractional_split_amounts_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
            splits=[split_payload(amount=part) for part in FRACTIONAL_YEN_PARTS],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "splits", index, "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)
            for index in range(len(FRACTIONAL_YEN_PARTS))
        ]

    async def test_create_template_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(amount=WHOLE_YEN, currency_code=yen_currency["code"])

        response = await client.post(
            API_TRANSACTION_TEMPLATES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN

    async def test_create_template_unscaled_whole_amount_returned_at_storage_scale(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            amount=UNSCALED_WHOLE_YEN, currency_code=yen_currency["code"]
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["amount"] == WHOLE_YEN

    async def test_create_template_unscaled_whole_split_amounts_returned_at_storage_scale(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        yen_currency: CurrencyData,
        created_category: CategoryData,
    ):
        payload = transaction_template_payload(
            amount=UNSCALED_WHOLE_YEN,
            currency_code=yen_currency["code"],
            splits=[
                split_payload(created_category["id"], part) for part in UNSCALED_WHOLE_YEN_PARTS
            ],
        )

        response = await client.post(
            API_TRANSACTION_TEMPLATES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert [split["amount"] for split in response.json()["splits"]] == WHOLE_YEN_PARTS


class TestGetTransactionTemplates:
    async def test_get_templates_empty(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        assert response.json()["items"] == []

    async def test_get_templates_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 1

        assert items[0]["id"] == created_transaction_template["id"]

        assert items[0]["name"] == created_transaction_template["name"]

        assert items[0]["user_id"] == authenticated_user["user"]["id"]

    async def test_get_templates_marks_splits_without_returning_them(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """The list stays light: it says a template is split, it does not carry the splits."""
        split_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name="Split template",
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        plain_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name="Plain template",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 2

        by_id = {template["id"]: template for template in items}

        assert by_id[split_template["id"]]["has_splits"] is True
        assert by_id[plain_template["id"]]["has_splits"] is False

        assert "splits" not in items[0]
        assert "splits" not in items[1]

    async def test_get_templates_returns_only_own_templates(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        other_user_transaction_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name=created_transaction_template["name"],
                currency_code=created_transaction_template["currency_code"],
            ),
            other_authenticated_user["headers"],
        )

        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert len(items) == 1

        assert items[0]["id"] == created_transaction_template["id"]
        assert items[0]["name"] == created_transaction_template["name"]
        assert items[0]["user_id"] == authenticated_user["user"]["id"]

        ids = {template["id"] for template in items}

        assert other_user_transaction_template["id"] not in ids

    async def test_get_templates_pagination_limit(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        first_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name="Salary",
                amount="800.00",
                currency_code=created_transaction_template["currency_code"],
            ),
            authenticated_user["headers"],
        )

        second_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name="Travel",
                amount="255.00",
                currency_code=created_transaction_template["currency_code"],
            ),
            authenticated_user["headers"],
        )

        limit = 2

        limited_response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
            params={"limit": limit},
        )

        assert limited_response.status_code == status.HTTP_200_OK

        limited_templates = limited_response.json()["items"]

        assert len(limited_templates) == limit

        all_ids = {
            item["id"]
            for item in [
                created_transaction_template,
                first_template,
                second_template,
            ]
        }

        limited_ids = {item["id"] for item in limited_templates}

        assert len(limited_ids) == limit
        assert limited_ids.issubset(all_ids)

    async def test_get_templates_pagination_offset(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        await create_transaction_template(
            client,
            transaction_template_payload(
                name="Salary",
                amount="800.00",
                currency_code=created_transaction_template["currency_code"],
            ),
            authenticated_user["headers"],
        )

        await create_transaction_template(
            client,
            transaction_template_payload(
                name="Travel",
                amount="255.00",
                currency_code=created_transaction_template["currency_code"],
            ),
            authenticated_user["headers"],
        )

        all_response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
        )

        assert all_response.status_code == status.HTTP_200_OK

        all_templates = all_response.json()["items"]

        assert len(all_templates) == 3

        offset = 1

        offset_response = await client.get(
            API_TRANSACTION_TEMPLATES,
            headers=authenticated_user["headers"],
            params={"offset": offset},
        )

        assert offset_response.status_code == status.HTTP_200_OK

        offset_templates = offset_response.json()["items"]

        assert len(offset_templates) == len(all_templates) - offset

        all_ids = {item["id"] for item in all_templates}
        offset_ids = {item["id"] for item in offset_templates}

        assert len(offset_ids) == 2

        assert offset_ids.issubset(all_ids)

    async def test_get_templates_pagination_envelope(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        await create_transaction_template(
            client,
            transaction_template_payload(
                name="Salary",
                amount="800.00",
                currency_code=created_transaction_template["currency_code"],
            ),
            authenticated_user["headers"],
        )

        limit = 1
        offset = 0
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            params={"limit": limit, "offset": offset},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert set(body) == {"items", "limit", "offset", "has_more"}
        assert body["limit"] == limit
        assert body["offset"] == offset
        assert body["has_more"] is True
        assert len(body["items"]) == limit

    async def test_get_templates_offset_beyond_range_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            params={"offset": 100},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["items"] == []
        assert body["has_more"] is False

    async def test_get_templates_max_offset_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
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
    async def test_get_templates_invalid_offset_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        offset: int,
        code: FieldErrorCode,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            params={"offset": offset},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "offset"], code)

    async def test_get_templates_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestTemplatePaginationBoundaries:
    async def test_get_templates_limit_above_max_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_TRANSACTION_TEMPLATES,
            params={"limit": 101},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()


class TestGetTransactionTemplateById:
    async def test_get_template_by_id_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction_template["id"]
        assert body["name"] == created_transaction_template["name"]
        assert body["amount"] == created_transaction_template["amount"]
        assert body["currency_code"] == created_transaction_template["currency_code"]
        assert body["category_id"] == created_transaction_template["category_id"]
        assert body["description"] == created_transaction_template["description"]
        assert body["type"] == created_transaction_template["type"]
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert body["created_at"] is not None

    async def test_get_template_by_id_returns_splits(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        household = await create_category(
            client, category_payload(name="Household"), authenticated_user["headers"]
        )

        created = await create_transaction_template(
            client,
            transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00", "Groceries"),
                    split_payload(household["id"], "50.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["has_splits"] is True

        assert len(body["splits"]) == 2

        assert [split["id"] for split in body["splits"]] == sorted(
            split["id"] for split in body["splits"]
        )

        assert body["splits"][0]["category_id"] == created_category["id"]
        assert body["splits"][0]["amount"] == "100.00"
        assert body["splits"][0]["description"] == "Groceries"

        assert body["splits"][1]["category_id"] == household["id"]
        assert body["splits"][1]["amount"] == "50.00"

        assert sum(Decimal(split["amount"]) for split in body["splits"]) == Decimal(body["amount"])

    async def test_get_template_by_id_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{UNKNOWN_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_get_template_by_id_over_max_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{OVER_MAX_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(
            response, ["path", "transaction_template_id"], FieldErrorCode.LESS_THAN_EQUAL
        )

    async def test_get_template_by_id_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_get_template_of_other_user_answers_like_missing(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        headers = other_authenticated_user["headers"]

        foreign = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}", headers=headers
        )
        missing = await client.get(f"{API_TRANSACTION_TEMPLATES}/{UNKNOWN_ID}", headers=headers)

        assert foreign.status_code == status.HTTP_404_NOT_FOUND
        assert foreign.status_code == missing.status_code
        assert foreign.json() == missing.json()

    async def test_get_template_by_id_without_token(
        self,
        client: AsyncClient,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}"
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_get_template_by_id_invalid_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/abc",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert "detail" in response.json()


class TestUpdateTransactionTemplate:
    async def test_update_template_compatible_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_template_payload(
            amount=amount,
            template_type=category["type"],
            currency_code=active_currency["code"],
            category_id=category["id"],
        )
        created = await create_transaction_template(client, payload, headers)
        new_name = "Renamed template"
        payload["name"] = new_name

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["name"] == new_name
        assert response.json()["type"] == created["type"]

    async def test_update_template_splits_compatible_category_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_template_payload(
            amount=amount,
            template_type=category["type"],
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        created = await create_transaction_template(client, payload, headers)
        new_name = "Renamed template"
        payload["name"] = new_name

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["name"] == new_name
        assert response.json()["type"] == created["type"]

    async def test_update_template_keeps_incompatible_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        payload = transaction_template_payload(
            amount=amount,
            currency_code=active_currency["code"],
            category_id=category["id"],
        )
        created = await create_transaction_template(client, payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK
        payload["name"] = "Renamed template"

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"

        unchanged = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", headers=headers
        )
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_template_splits_keeps_incompatible_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        headers = authenticated_user["headers"]
        category = await create_category(
            client, category_payload(category_type=CategoryType.EXPENSE), headers
        )
        amount = "100.00"
        split_amount = "50.00"
        payload = transaction_template_payload(
            amount=amount,
            currency_code=active_currency["code"],
            category_id=None,
            splits=[split_payload(category["id"], split_amount), split_payload(None, split_amount)],
        )
        created = await create_transaction_template(client, payload, headers)
        category_response = await client.put(
            f"/api/v1/categories/{category['id']}",
            json=category_payload(category["name"], category_type=CategoryType.INCOME),
            headers=headers,
        )
        assert category_response.status_code == status.HTTP_200_OK
        payload["name"] = "Renamed template"

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", json=payload, headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == "Category type is not compatible with this operation"
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "splits", 0, "category_id"])

        unchanged = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}", headers=headers
        )
        assert unchanged.status_code == status.HTTP_200_OK
        assert unchanged.json() == created

    async def test_update_template_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            amount="250.00",
            template_type="EXPENSE",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
            description="Updated description",
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction_template["id"]
        assert body["name"] == payload["name"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["category_id"] == payload["category_id"]
        assert body["description"] == payload["description"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert body["created_at"] is not None

    async def test_update_template_without_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            amount="250.00",
            template_type="EXPENSE",
            currency_code=active_currency["code"],
            description="Updated description",
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["id"] == created_transaction_template["id"]
        assert body["name"] == payload["name"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["category_id"] is None
        assert body["description"] == payload["description"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert body["created_at"] is not None

    async def test_update_template_zero_amount_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            amount="0.00",
            currency_code=active_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["id"] == created_transaction_template["id"]
        assert body["amount"] == payload["amount"]
        assert body["type"] == payload["type"]
        assert body["category_id"] is None
        assert body["description"] == payload["description"]
        assert body["currency_code"] == payload["currency_code"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    async def test_update_template_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            amount="250.00",
            currency_code=active_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{UNKNOWN_ID}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_template_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            amount="250.00",
            currency_code=active_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_template_duplicate_name_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Salary",
            currency_code=active_currency["code"],
        )

        other_template = await create_transaction_template(
            client,
            payload,
            authenticated_user["headers"],
        )

        payload = transaction_template_payload(
            name=created_transaction_template["name"],
            currency_code=active_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{other_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body", "name"])

    async def test_update_template_same_name_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name=created_transaction_template["name"],
            currency_code=active_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["id"] == created_transaction_template["id"]
        assert body["name"] == payload["name"]
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert body["created_at"] is not None

    async def test_update_template_with_other_user_category_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        other_template = await create_transaction_template(
            client,
            transaction_template_payload(
                name="Updated template",
                amount="250.00",
                currency_code=active_currency["code"],
            ),
            other_authenticated_user["headers"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{other_template['id']}",
            json=transaction_template_payload(
                name="Updated template",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_template_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        archived_category: CategoryData,
        active_currency: CurrencyData,
    ):
        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=transaction_template_payload(
                name="Updated template",
                currency_code=active_currency["code"],
                category_id=archived_category["id"],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_update_template_with_unknown_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=transaction_template_payload(
                name="Updated template",
                currency_code=active_currency["code"],
                category_id=UNKNOWN_ID,
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_template_with_inactive_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        inactive_currency: CurrencyData,
    ):
        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=transaction_template_payload(
                name="Updated template", currency_code=inactive_currency["code"]
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_update_template_with_unknown_currency_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=transaction_template_payload(name="Updated template", currency_code="XXX"),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_template_currency_code_normalized(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name="Updated template",
            currency_code=active_currency["code"].lower(),
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == created_transaction_template["id"]
        assert body["currency_code"] == active_currency["code"]
        assert body["user_id"] == authenticated_user["user"]["id"]

    @pytest.mark.parametrize(
        "payload_update, reason",
        [
            ({"name": ""}, "empty_name"),
            ({"name": "   "}, "blank_name"),
            ({"name": "a" * 101}, "name_too_long"),
            ({"name": None}, "name_null"),
            ({"amount": "-1.00"}, "negative_amount"),
            ({"amount": None}, "amount_null"),
            ({"type": None}, "type_null"),
            ({"type": "wrong"}, "invalid_type"),
            ({"currency_code": None}, "currency_code_null"),
            ({"currency_code": "US"}, "currency_code_too_short"),
            ({"currency_code": "USDD"}, "currency_code_too_long"),
            ({"description": "x" * 1025}, "description_too_long"),
        ],
    )
    async def test_update_template_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
        payload_update: dict[str, object],
        reason: str,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        payload.update(payload_update)

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    @pytest.mark.parametrize(
        "missing_field",
        [
            "name",
            "amount",
            "type",
            "currency_code",
        ],
    )
    async def test_update_template_required_fields_missing(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
        missing_field: str,
    ):
        payload = transaction_template_payload(
            currency_code=active_currency["code"],
        )

        payload.pop(missing_field)

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()

    async def test_update_template_rejects_archived_category(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """A template describes the future, so keeping an already attached category is no excuse.

        Unlike a transaction, which records something that already happened, a
        template with an archived category would only produce transactions that
        cannot be created.
        """
        created_transaction_template = await create_transaction_template(
            client,
            transaction_template_payload(
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            authenticated_user["headers"],
        )
        await archive_category(
            client,
            created_category["id"],
            authenticated_user["headers"],
        )

        payload = transaction_template_payload(
            name="Renamed template",
            currency_code=active_currency["code"],
            category_id=created_category["id"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_update_template_replaces_splits(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """The old rows are gone from the database, not merely absent from the PUT response."""
        created = await create_transaction_template(
            client,
            transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        old_split_ids = {split["id"] for split in created["splits"]}

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            json=transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "70.00"),
                    split_payload(None, "50.00"),
                    split_payload(None, "30.00", "Tip"),
                ],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        get_response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            headers=authenticated_user["headers"],
        )

        body = get_response.json()

        assert body["has_splits"] is True

        assert len(body["splits"]) == 3

        assert [split["amount"] for split in body["splits"]] == ["70.00", "50.00", "30.00"]

        assert not old_split_ids & {split["id"] for split in body["splits"]}

    async def test_update_template_removes_splits(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        created = await create_transaction_template(
            client,
            transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            json=transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        get_response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            headers=authenticated_user["headers"],
        )

        body = get_response.json()

        assert body["has_splits"] is False

        assert not body["splits"]

        assert body["category_id"] == created_category["id"]

    async def test_update_template_adds_splits_to_plain_template(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """The other direction: a plain template becomes a split one."""
        created = await create_transaction_template(
            client,
            transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=created_category["id"],
            ),
            authenticated_user["headers"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            json=transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        get_response = await client.get(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            headers=authenticated_user["headers"],
        )

        body = get_response.json()

        assert body["has_splits"] is True

        assert len(body["splits"]) == 2

        assert body["category_id"] is None

    async def test_update_template_split_with_archived_category_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        active_currency: CurrencyData,
    ):
        """The strict rule reaches split rows too: an archived category blocks the update."""
        created = await create_transaction_template(
            client,
            transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            authenticated_user["headers"],
        )

        await archive_category(
            client,
            created_category["id"],
            authenticated_user["headers"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created['id']}",
            json=transaction_template_payload(
                amount="150.00",
                currency_code=active_currency["code"],
                category_id=None,
                splits=[
                    split_payload(created_category["id"], "100.00"),
                    split_payload(None, "50.00"),
                ],
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "splits", 0, "category_id"])

    async def test_update_template_without_token(
        self,
        client: AsyncClient,
        created_transaction_template: TransactionTemplateData,
        active_currency: CurrencyData,
    ):
        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=transaction_template_payload(
                currency_code=active_currency["code"],
            ),
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_update_template_fractional_amount_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name=created_transaction_template["name"],
            amount=FRACTIONAL_YEN,
            currency_code=yen_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)

    async def test_update_template_fractional_split_amounts_in_whole_currency_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name=created_transaction_template["name"],
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
            splits=[split_payload(amount=part) for part in FRACTIONAL_YEN_PARTS],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert [(error["loc"], error["code"]) for error in response.json()["errors"]] == [
            (["body", "splits", index, "amount"], FieldErrorCode.DECIMAL_MAX_PLACES)
            for index in range(len(FRACTIONAL_YEN_PARTS))
        ]

    async def test_update_template_whole_amount_in_whole_currency_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
        yen_currency: CurrencyData,
    ):
        payload = transaction_template_payload(
            name=created_transaction_template["name"],
            amount=WHOLE_YEN,
            currency_code=yen_currency["code"],
        )

        response = await client.put(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["amount"] == WHOLE_YEN


class TestDeleteTransactionTemplate:
    async def test_delete_template_hard_delete_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        assert response.content == b""

        not_found_response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            headers=authenticated_user["headers"],
        )

        assert not_found_response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in not_found_response.json()

    async def test_delete_template_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/{UNKNOWN_ID}",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_delete_template_other_user_not_found(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_delete_template_without_token(
        self,
        client: AsyncClient,
        created_transaction_template: TransactionTemplateData,
    ):
        response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/{created_transaction_template['id']}",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_delete_template_invalid_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_TRANSACTION_TEMPLATES}/abc",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert "detail" in response.json()
