import pytest
from fastapi import status
from httpx import AsyncClient
from pytest_mock import MockerFixture
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import CategoryType
from app.repositories import CategoryRepository
from app.schemas.pagination import MAX_PAGE_OFFSET
from app.schemas.validators import MAX_NAME_LENGTH
from app.services.category_service import CATEGORY_OWN_PARENT_MESSAGE
from app.services.default_categories import DEFAULT_CATEGORIES
from tests.integration.endpoints.helpers import (
    OVER_MAX_ID,
    FirstCallGate,
    archive_category,
    assert_field_error,
    assert_no_field_errors,
    assert_validation_error,
    category_payload,
    create_category,
    restore_category,
    run_second_behind_first,
)
from tests.integration.endpoints.types import AuthenticatedUser, CategoryData, CurrencyData
from tests.integration.helpers import UNKNOWN_ID

API_CATEGORIES = "/api/v1/categories"
API_AUTH_REGISTER = "/api/v1/auth/register"
API_AUTH_LOGIN = "/api/v1/auth/login"
API_BUDGETS = "/api/v1/budgets"

PARENT_NAME = "Parent"
SUBCATEGORY_NAME = "Subcategory"
OTHER_PARENT_NAME = "Other parent"
THIRD_LEVEL_NAME = "Third level"
ARCHIVED_SUBCATEGORY_NAME = "Archived subcategory"
RENAMED_NAME = "Renamed"
RACE_CATEGORY_NAMES = ("X", "Y", "Z")
BUDGET_AMOUNT = "5000.00"
BUDGET_START_DATE = "2026-07-01"
BUDGET_END_DATE = "2026-07-31"
STATUS_ALL = "all"


@pytest.fixture
async def created_parent(
    client: AsyncClient, authenticated_user: AuthenticatedUser
) -> CategoryData:
    return await create_category(
        client, category_payload(PARENT_NAME), authenticated_user["headers"]
    )


@pytest.fixture
async def created_subcategory(
    client: AsyncClient, authenticated_user: AuthenticatedUser, created_parent: CategoryData
) -> CategoryData:
    return await create_category(
        client,
        category_payload(SUBCATEGORY_NAME, parent_id=created_parent["id"]),
        authenticated_user["headers"],
    )


async def create_budget_on(
    client: AsyncClient,
    headers: dict[str, str],
    category: CategoryData,
    currency: CurrencyData,
) -> None:
    response = await client.post(
        API_BUDGETS,
        json={
            "amount": BUDGET_AMOUNT,
            "currency_code": currency["code"],
            "category_id": category["id"],
            "start_date": BUDGET_START_DATE,
            "end_date": BUDGET_END_DATE,
        },
        headers=headers,
    )

    assert response.status_code == status.HTTP_201_CREATED


async def get_all_categories_by_id(
    client: AsyncClient, headers: dict[str, str]
) -> dict[int, CategoryData]:
    response = await client.get(
        API_CATEGORIES, params={"category_status": STATUS_ALL}, headers=headers
    )

    assert response.status_code == status.HTTP_200_OK

    return {item["id"]: item for item in response.json()["items"]}


@pytest.fixture
async def archived_subcategory(
    client: AsyncClient, authenticated_user: AuthenticatedUser, created_parent: CategoryData
) -> CategoryData:
    """A subcategory archived on its own, before anything happens to its parent."""
    headers = authenticated_user["headers"]
    subcategory = await create_category(
        client,
        category_payload(ARCHIVED_SUBCATEGORY_NAME, parent_id=created_parent["id"]),
        headers,
    )
    await archive_category(client, subcategory["id"], headers)

    return subcategory


class TestCreateCategory:
    @pytest.mark.parametrize("category_type", list(CategoryType))
    async def test_create_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        category_type: CategoryType,
    ):
        payload = category_payload(category_type=category_type)

        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED

        body = response.json()

        assert body["name"] == payload["name"]
        assert body["type"] == payload["type"]
        assert body["archived_at"] is None
        assert body["created_at"] is not None
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert "id" in body

    @pytest.mark.parametrize(
        "name, reason",
        [
            ("a", "min_length_allowed"),
            ("a" * 100, "max_length_allowed"),
            ("Food & Drinks", "special_chars_allowed"),
            ("Home Bills", "spaces_allowed"),
        ],
    )
    async def test_create_category_valid_names(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        name: str,
        reason: str,
    ):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(name),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_201_CREATED, reason
        assert response.json()["name"] == name

    async def test_create_category_duplicate_name(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        payload = category_payload()

        create_response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert create_response.status_code == status.HTTP_201_CREATED

        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body", "name"])

    async def test_create_category_with_archived_name_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
    ):
        payload = category_payload(archived_category["name"])

        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert "detail" in response.json()

    async def test_create_category_same_name_allowed_for_other_user(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
    ):
        payload = category_payload()

        first_response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )
        assert first_response.status_code == status.HTTP_201_CREATED

        assert first_response.json()["user_id"] == authenticated_user["user"]["id"]

        second_response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=other_authenticated_user["headers"],
        )
        assert second_response.status_code == status.HTTP_201_CREATED

        assert second_response.json()["user_id"] == other_authenticated_user["user"]["id"]

    @pytest.mark.parametrize(
        "payload, reason",
        [
            (category_payload(""), "empty_name"),
            (category_payload(" "), "blank_after_trim"),
            (category_payload("a" * 101), "too_long"),
            ({"type": CategoryType.ANY.value}, "missing_name"),
            ({"name": "Food"}, "missing_type"),
            ({**category_payload(), "type": None}, "null_type"),
            ({**category_payload(), "type": "UNKNOWN"}, "invalid_type"),
        ],
    )
    async def test_create_category_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        payload: dict[str, object],
        reason: str,
    ):
        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    async def test_create_category_blank_name_formats_error_detail(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        blank_name = "   "
        payload = category_payload(name=blank_name)

        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "name"], FieldErrorCode.STRING_TOO_SHORT)
        detail = response.json()["errors"][0]["detail"]
        assert detail == "Category name must be at least 1 character"

    async def test_create_category_long_name_formats_error_detail(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        long_name = "a" * (MAX_NAME_LENGTH + 1)
        payload = category_payload(name=long_name)

        response = await client.post(
            API_CATEGORIES,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "name"], FieldErrorCode.STRING_TOO_LONG)
        detail = response.json()["errors"][0]["detail"]
        assert detail == "Category name must be less than 100 characters"

    @pytest.mark.parametrize("category_type", list(CategoryType))
    async def test_create_category_with_parent_returns_parent_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        category_type: CategoryType,
    ):
        headers = authenticated_user["headers"]
        parent = await create_category(
            client, category_payload(PARENT_NAME, category_type), headers
        )

        response = await client.post(
            API_CATEGORIES,
            json=category_payload(SUBCATEGORY_NAME, category_type, parent_id=parent["id"]),
            headers=headers,
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["parent_id"] == parent["id"]

    async def test_create_category_without_parent_returns_null_parent_id(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.post(
            API_CATEGORIES, json=category_payload(), headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["parent_id"] is None

    async def test_create_category_unknown_parent_not_found(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(parent_id=UNKNOWN_ID),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "parent_id"])

    async def test_create_category_parent_of_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
    ):
        other_parent = await create_category(
            client, category_payload(OTHER_PARENT_NAME), other_authenticated_user["headers"]
        )

        response = await client.post(
            API_CATEGORIES,
            json=category_payload(parent_id=other_parent["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "parent_id"])

    async def test_create_category_archived_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
    ):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(parent_id=archived_category["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "parent_id"])

    async def test_create_category_subcategory_as_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_subcategory: CategoryData,
    ):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(THIRD_LEVEL_NAME, parent_id=created_subcategory["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.NESTING_TOO_DEEP, ["body", "parent_id"])

    @pytest.mark.parametrize(
        "parent_type, subcategory_type",
        [
            pytest.param(
                CategoryType.EXPENSE, CategoryType.INCOME, id="expense_parent_income_subcategory"
            ),
            pytest.param(
                CategoryType.INCOME, CategoryType.EXPENSE, id="income_parent_expense_subcategory"
            ),
            pytest.param(
                CategoryType.ANY, CategoryType.EXPENSE, id="any_parent_expense_subcategory"
            ),
            pytest.param(
                CategoryType.EXPENSE, CategoryType.ANY, id="expense_parent_any_subcategory"
            ),
        ],
    )
    async def test_create_category_type_other_than_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        parent_type: CategoryType,
        subcategory_type: CategoryType,
    ):
        headers = authenticated_user["headers"]
        parent = await create_category(client, category_payload(PARENT_NAME, parent_type), headers)

        response = await client.post(
            API_CATEGORIES,
            json=category_payload(SUBCATEGORY_NAME, subcategory_type, parent_id=parent["id"]),
            headers=headers,
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "parent_id"])

    @pytest.mark.parametrize(
        "parent_id",
        [
            pytest.param("parent", id="string"),
            pytest.param(1.5, id="fraction"),
            pytest.param([1], id="list"),
        ],
    )
    async def test_create_category_invalid_parent_id_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        parent_id: object,
    ):
        payload = {**category_payload(), "parent_id": parent_id}

        response = await client.post(
            API_CATEGORIES, json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    async def test_create_category_parent_id_over_max_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(parent_id=OVER_MAX_ID),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "parent_id"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_create_category_without_token(self, client: AsyncClient):
        response = await client.post(
            API_CATEGORIES,
            json=category_payload(),
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert "detail" in response.json()


class TestGetCategories:
    async def test_get_categories_returns_default_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(API_CATEGORIES, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_200_OK

        categories = response.json()["items"]

        assert len(categories) == len(DEFAULT_CATEGORIES)
        assert all(
            category["user_id"] == authenticated_user["user"]["id"] for category in categories
        )
        assert all(category["archived_at"] is None for category in categories)

    async def test_get_categories_default_returns_active_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        first_payload = category_payload("First additional category")

        second_payload = category_payload("Second additional category")

        await create_category(client, first_payload, authenticated_user["headers"])

        await create_category(client, second_payload, authenticated_user["headers"])

        response = await client.get(API_CATEGORIES, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        user_categories = body["items"]

        category_names = {cat["name"] for cat in user_categories}

        assert body["limit"] == 200
        assert len(category_names) == len(DEFAULT_CATEGORIES) + 2

        assert first_payload["name"] in category_names
        assert second_payload["name"] in category_names

        assert all(cat["archived_at"] is None for cat in user_categories)

    async def test_get_categories_returns_only_own_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
    ):
        payload = category_payload()

        await create_category(client, payload, other_authenticated_user["headers"])
        await create_category(client, payload, authenticated_user["headers"])

        response = await client.get(API_CATEGORIES, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_200_OK

        user_categories = response.json()["items"]

        assert len(user_categories) == len(DEFAULT_CATEGORIES) + 1

        assert any(category["name"] == payload["name"] for category in user_categories)
        assert all(
            category["user_id"] == authenticated_user["user"]["id"] for category in user_categories
        )

    async def test_get_categories_category_status_archived_returns_archived_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        payload = category_payload()

        category = await create_category(client, payload, authenticated_user["headers"])

        await archive_category(client, category["id"], authenticated_user["headers"])

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"category_status": "archived"},
        )

        assert response.status_code == status.HTTP_200_OK

        user_categories = response.json()["items"]

        assert len(user_categories) == 1
        assert user_categories[0]["name"] == payload["name"]
        assert user_categories[0]["user_id"] == authenticated_user["user"]["id"]
        assert user_categories[0]["archived_at"] is not None

    async def test_get_categories_category_status_all_returns_active_and_archived_categories(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        active_category_payload = category_payload()

        await create_category(client, active_category_payload, authenticated_user["headers"])

        archived_category_payload = category_payload("Archived additional category")

        category = await create_category(
            client, archived_category_payload, authenticated_user["headers"]
        )

        await archive_category(client, category["id"], authenticated_user["headers"])

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"category_status": STATUS_ALL},
        )

        assert response.status_code == status.HTTP_200_OK

        user_categories = response.json()["items"]

        user_categories_names = {cat["name"] for cat in user_categories}

        assert len(user_categories_names) == len(DEFAULT_CATEGORIES) + 2

        assert active_category_payload["name"] in user_categories_names
        assert archived_category_payload["name"] in user_categories_names

        assert any(cat["archived_at"] is None for cat in user_categories)
        assert any(cat["archived_at"] is not None for cat in user_categories)

    @pytest.mark.parametrize(
        "usable_for, excluded_type",
        [
            ("EXPENSE", CategoryType.INCOME),
            ("INCOME", CategoryType.EXPENSE),
        ],
    )
    async def test_get_categories_usable_for_keeps_any_and_drops_the_opposite(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        usable_for: str,
        excluded_type: CategoryType,
    ):
        expected_names = {
            name for name, category_type in DEFAULT_CATEGORIES if category_type is not excluded_type
        }

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"usable_for": usable_for},
        )

        assert response.status_code == status.HTTP_200_OK

        categories = response.json()["items"]

        assert {category["name"] for category in categories} == expected_names
        assert all(category["type"] != excluded_type.value for category in categories)

    async def test_get_categories_usable_for_applies_before_the_page_is_cut(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        usable_names = {
            name
            for name, category_type in DEFAULT_CATEGORIES
            if category_type is not CategoryType.EXPENSE
        }
        limit = len(usable_names) + 1

        # The whole set must not fit into the page: only the filter can make it fit.
        assert limit < len(DEFAULT_CATEGORIES)

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"usable_for": "INCOME", "limit": limit},
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert {category["name"] for category in body["items"]} == usable_names
        assert body["has_more"] is False

    @pytest.mark.parametrize("usable_for", ["ANY", "wrong_type"])
    async def test_get_categories_invalid_usable_for(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        usable_for: str,
    ):
        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"usable_for": usable_for},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert "detail" in response.json()

    async def test_get_categories_pagination_envelope(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        await create_category(
            client, category_payload("First pagination category"), authenticated_user["headers"]
        )

        await create_category(
            client, category_payload("Second pagination category"), authenticated_user["headers"]
        )

        limit = 1
        offset = 0

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"limit": limit, "offset": offset},
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert set(body) == {"items", "limit", "offset", "has_more"}
        assert body["limit"] == limit
        assert body["offset"] == offset
        assert body["has_more"] is True
        assert len(body["items"]) == limit

    async def test_get_categories_offset_beyond_range_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        offset = 100

        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"offset": offset},
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["items"] == []
        assert body["has_more"] is False

    async def test_get_categories_max_offset_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"offset": MAX_PAGE_OFFSET},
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
    async def test_get_categories_invalid_offset_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        offset: int,
        code: FieldErrorCode,
    ):
        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"offset": offset},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "offset"], code)

    async def test_get_categories_invalid_category_status(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"category_status": "wrong_status"},
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert "detail" in response.json()

    async def test_get_categories_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(API_CATEGORIES)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_get_categories_returns_parent_id(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        response = await client.get(API_CATEGORIES, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_200_OK
        parent_ids = {item["id"]: item["parent_id"] for item in response.json()["items"]}
        assert parent_ids[created_parent["id"]] is None
        assert parent_ids[created_subcategory["id"]] == created_parent["id"]


class TestUpdateCategory:
    @pytest.mark.parametrize("category_type", list(CategoryType))
    async def test_update_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        category_type: CategoryType,
    ):
        payload = category_payload("Updated category", category_type=category_type)

        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["id"] == created_category["id"]
        assert body["name"] == payload["name"]
        assert body["type"] == payload["type"]
        assert body["user_id"] == authenticated_user["user"]["id"]
        assert body["archived_at"] is None

        categories_response = await client.get(
            API_CATEGORIES, headers=authenticated_user["headers"]
        )
        assert categories_response.status_code == status.HTTP_200_OK
        persisted_category = next(
            category
            for category in categories_response.json()["items"]
            if category["id"] == created_category["id"]
        )
        assert persisted_category["type"] == payload["type"]

    @pytest.mark.parametrize(
        "name, reason",
        [
            ("a", "min_length_allowed"),
            ("a" * 100, "max_length_allowed"),
            ("Food & Drinks", "special_chars_allowed"),
            ("Home Bills", "spaces_allowed"),
        ],
    )
    async def test_update_category_valid_names(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        name: str,
        reason: str,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(name),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK, reason
        assert response.json()["name"] == name

    async def test_update_category_moves_updated_at_only(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        new_name = "Renamed category"

        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(new_name),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["created_at"] == created_category["created_at"]
        assert body["updated_at"] > created_category["updated_at"]

    async def test_update_category_same_name_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        assert response.json()["name"] == created_category["name"]

    @pytest.mark.parametrize(
        "payload, reason",
        [
            (category_payload(""), "empty_name"),
            (category_payload(" "), "blank_after_trim"),
            (category_payload("a" * 101), "too_long"),
            ({"type": CategoryType.ANY.value}, "missing_name"),
            ({"name": "Food"}, "missing_type"),
            ({**category_payload(), "type": None}, "null_type"),
            ({**category_payload(), "type": "UNKNOWN"}, "invalid_type"),
        ],
    )
    async def test_update_category_validation_fails(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        payload: dict[str, object],
        reason: str,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, reason
        assert "detail" in response.json()

    async def test_update_category_duplicate_name(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        payload = category_payload("Duplicate category")

        await create_category(client, payload, authenticated_user["headers"])

        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body", "name"])

    async def test_update_category_of_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        payload = category_payload("Salary")

        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=payload,
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_category_of_other_user_answers_like_missing(
        self,
        client: AsyncClient,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        payload = category_payload("Salary")
        headers = other_authenticated_user["headers"]

        foreign = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}", json=payload, headers=headers
        )
        missing = await client.put(f"{API_CATEGORIES}/{UNKNOWN_ID}", json=payload, headers=headers)

        assert foreign.status_code == status.HTTP_404_NOT_FOUND
        assert foreign.status_code == missing.status_code
        assert foreign.json() == missing.json()

    async def test_update_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        payload = category_payload("Salary")

        response = await client.put(
            f"{API_CATEGORIES}/{UNKNOWN_ID}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_update_category_moves_under_parent_succeeds(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=created_parent["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["parent_id"] == created_parent["id"]

    async def test_update_category_moves_to_other_parent_succeeds(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        other_parent = await create_category(client, category_payload(OTHER_PARENT_NAME), headers)

        response = await client.put(
            f"{API_CATEGORIES}/{created_subcategory['id']}",
            json=category_payload(created_subcategory["name"], parent_id=other_parent["id"]),
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["parent_id"] == other_parent["id"]

    async def test_update_category_null_parent_id_detaches_from_parent(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_subcategory: CategoryData,
    ):
        payload = {**category_payload(created_subcategory["name"]), "parent_id": None}

        response = await client.put(
            f"{API_CATEGORIES}/{created_subcategory['id']}",
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["parent_id"] is None

    async def test_update_category_without_parent_id_detaches_from_parent(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_subcategory: CategoryData,
    ):
        """PUT replaces the whole category, as everywhere else: an absent parent_id is no parent."""
        response = await client.put(
            f"{API_CATEGORIES}/{created_subcategory['id']}",
            json=category_payload(created_subcategory["name"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["parent_id"] is None

    async def test_update_category_own_parent_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=created_category["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_field_error(
            response,
            ErrorCode.VALIDATION_FAILED,
            ["body", "parent_id"],
            FieldErrorCode.MUST_DIFFER,
            detail=CATEGORY_OWN_PARENT_MESSAGE,
        )

    async def test_update_category_unknown_parent_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=UNKNOWN_ID),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "parent_id"])

    async def test_update_category_parent_of_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        other_parent = await create_category(
            client, category_payload(OTHER_PARENT_NAME), other_authenticated_user["headers"]
        )

        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=other_parent["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert_field_error(response, ErrorCode.NOT_FOUND, ["body", "parent_id"])

    async def test_update_category_archived_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
        archived_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=archived_category["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ARCHIVED, ["body", "parent_id"])

    async def test_update_category_unchanged_archived_parent_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await archive_category(client, created_parent["id"], headers)

        response = await client.put(
            f"{API_CATEGORIES}/{created_subcategory['id']}",
            json=category_payload(RENAMED_NAME, parent_id=created_parent["id"]),
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["parent_id"] == created_parent["id"]

    async def test_update_category_subcategory_as_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_subcategory: CategoryData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], parent_id=created_subcategory["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.NESTING_TOO_DEEP, ["body", "parent_id"])

    async def test_update_category_with_subcategories_as_subcategory_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_parent['id']}",
            json=category_payload(created_parent["name"], parent_id=created_category["id"]),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.NESTING_TOO_DEEP, ["body", "parent_id"])

    async def test_update_category_type_other_than_new_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(
                created_category["name"], CategoryType.EXPENSE, parent_id=created_parent["id"]
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "parent_id"])

    async def test_update_category_subcategory_type_other_than_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_subcategory['id']}",
            json=category_payload(
                created_subcategory["name"], CategoryType.INCOME, parent_id=created_parent["id"]
            ),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "parent_id"])

    async def test_update_category_type_change_updates_subcategories_including_archived(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        archived_subcategory = await create_category(
            client,
            category_payload(ARCHIVED_SUBCATEGORY_NAME, parent_id=created_parent["id"]),
            headers,
        )
        await archive_category(client, archived_subcategory["id"], headers)

        response = await client.put(
            f"{API_CATEGORIES}/{created_parent['id']}",
            json=category_payload(created_parent["name"], CategoryType.INCOME),
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        categories_response = await client.get(
            API_CATEGORIES, params={"category_status": STATUS_ALL}, headers=headers
        )
        updated_ids = {created_parent["id"], created_subcategory["id"], archived_subcategory["id"]}
        updated_types = [
            item["type"]
            for item in categories_response.json()["items"]
            if item["id"] in updated_ids
        ]
        assert updated_types == [CategoryType.INCOME] * len(updated_ids)

    async def test_update_category_unchanged_type_leaves_subcategories_unchanged(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]

        response = await client.put(
            f"{API_CATEGORIES}/{created_parent['id']}",
            json=category_payload(RENAMED_NAME),
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK
        categories_response = await client.get(API_CATEGORIES, headers=headers)
        types_by_id = {item["id"]: item["type"] for item in categories_response.json()["items"]}
        assert types_by_id[created_subcategory["id"]] == created_subcategory["type"]

    @pytest.mark.parametrize(
        "budget_on",
        [
            pytest.param("category", id="budget_on_category"),
            pytest.param("subcategory", id="budget_on_subcategory"),
        ],
    )
    async def test_update_category_type_change_to_income_with_budget_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
        budget_on: str,
    ):
        headers = authenticated_user["headers"]
        budget_category = created_parent if budget_on == "category" else created_subcategory
        await create_budget_on(client, headers, budget_category, active_currency)

        response = await client.put(
            f"{API_CATEGORIES}/{created_parent['id']}",
            json=category_payload(created_parent["name"], CategoryType.INCOME),
            headers=headers,
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.TYPE_MISMATCH, ["body", "type"])

    @pytest.mark.parametrize(
        "new_type",
        [
            pytest.param(CategoryType.EXPENSE, id="expense"),
            pytest.param(CategoryType.ANY, id="any"),
        ],
    )
    async def test_update_category_type_change_fit_for_expenses_with_budget_allowed(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        active_currency: CurrencyData,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
        new_type: CategoryType,
    ):
        headers = authenticated_user["headers"]
        await create_budget_on(client, headers, created_subcategory, active_currency)

        response = await client.put(
            f"{API_CATEGORIES}/{created_parent['id']}",
            json=category_payload(created_parent["name"], new_type),
            headers=headers,
        )

        assert response.status_code == status.HTTP_200_OK

    async def test_update_category_type_change_to_income_without_budget_succeeds(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}",
            json=category_payload(created_category["name"], CategoryType.INCOME),
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

    async def test_update_category_without_token(
        self,
        client: AsyncClient,
        created_category: CategoryData,
    ):
        response = await client.put(
            f"{API_CATEGORIES}/{created_category['id']}", json=category_payload()
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestArchiveCategory:
    async def test_archive_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{created_category['id']}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        assert response.content == b""

        user_categories_response = await client.get(
            API_CATEGORIES, headers=authenticated_user["headers"]
        )

        assert user_categories_response.status_code == status.HTTP_200_OK

        active_categories = user_categories_response.json()["items"]

        assert len(active_categories) == len(DEFAULT_CATEGORIES)
        assert all(category["id"] != created_category["id"] for category in active_categories)
        assert all(category["archived_at"] is None for category in active_categories)

        archived_response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"category_status": "archived"},
        )

        assert archived_response.status_code == status.HTTP_200_OK

        archived_categories = archived_response.json()["items"]

        assert len(archived_categories) == 1
        assert archived_categories[0]["id"] == created_category["id"]
        assert archived_categories[0]["archived_at"] is not None

    async def test_archive_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{UNKNOWN_ID}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_archive_category_id_over_max_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{OVER_MAX_ID}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["path", "category_id"], FieldErrorCode.LESS_THAN_EQUAL)

    async def test_archive_category_of_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{created_category['id']}",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_archive_category_already_archived(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{created_category['id']}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        response = await client.delete(
            f"{API_CATEGORIES}/{created_category['id']}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_archive_category_archives_active_subcategories_with_same_time(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]

        await archive_category(client, created_parent["id"], headers)

        categories = await get_all_categories_by_id(client, headers)
        parent_archived_at = categories[created_parent["id"]]["archived_at"]
        assert parent_archived_at is not None
        assert categories[created_subcategory["id"]]["archived_at"] == parent_archived_at

    async def test_archive_category_keeps_time_of_archived_subcategory(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        archived_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        subcategory_archived_at = (await get_all_categories_by_id(client, headers))[
            archived_subcategory["id"]
        ]["archived_at"]

        await archive_category(client, created_parent["id"], headers)

        categories = await get_all_categories_by_id(client, headers)
        assert categories[archived_subcategory["id"]]["archived_at"] == subcategory_archived_at
        assert categories[created_parent["id"]]["archived_at"] != subcategory_archived_at

    async def test_archive_category_without_token(
        self,
        client: AsyncClient,
        created_category: CategoryData,
    ):
        response = await client.delete(
            f"{API_CATEGORIES}/{created_category['id']}",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestRestoreCategory:
    async def test_restore_category_success(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{archived_category['id']}/restore",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["id"] == archived_category["id"]
        assert body["name"] == archived_category["name"]
        assert body["user_id"] == archived_category["user_id"]
        assert body["archived_at"] is None

        archived_response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
            params={"category_status": "archived"},
        )

        assert archived_response.status_code == status.HTTP_200_OK

        assert archived_response.json()["items"] == []

        user_categories_response = await client.get(
            API_CATEGORIES,
            headers=authenticated_user["headers"],
        )

        assert user_categories_response.status_code == status.HTTP_200_OK

        active_categories = user_categories_response.json()["items"]

        assert len(active_categories) == len(DEFAULT_CATEGORIES) + 1

        restored_category = next(
            category for category in active_categories if category["id"] == archived_category["id"]
        )
        assert restored_category["name"] == archived_category["name"]
        assert restored_category["archived_at"] is None

    async def test_restore_category_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{UNKNOWN_ID}/restore", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_restore_category_of_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
        archived_category: CategoryData,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{archived_category['id']}/restore",
            headers=other_authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_restore_category_not_archived(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_category: CategoryData,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{created_category['id']}/restore",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert "detail" in response.json()

    async def test_restore_category_restores_subcategories_archived_with_it(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        created_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await archive_category(client, created_parent["id"], headers)

        await restore_category(client, created_parent["id"], headers)

        categories = await get_all_categories_by_id(client, headers)
        assert categories[created_parent["id"]]["archived_at"] is None
        assert categories[created_subcategory["id"]]["archived_at"] is None

    async def test_restore_category_keeps_subcategory_archived_before_parent(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        archived_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        subcategory_archived_at = (await get_all_categories_by_id(client, headers))[
            archived_subcategory["id"]
        ]["archived_at"]
        await archive_category(client, created_parent["id"], headers)

        await restore_category(client, created_parent["id"], headers)

        categories = await get_all_categories_by_id(client, headers)
        assert categories[created_parent["id"]]["archived_at"] is None
        assert categories[archived_subcategory["id"]]["archived_at"] == subcategory_archived_at

    async def test_restore_category_subcategory_under_archived_parent_conflicts(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        created_parent: CategoryData,
        archived_subcategory: CategoryData,
    ):
        headers = authenticated_user["headers"]
        await archive_category(client, created_parent["id"], headers)

        response = await client.post(
            f"{API_CATEGORIES}/{archived_subcategory['id']}/restore", headers=headers
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_no_field_errors(response, ErrorCode.ARCHIVED)

    async def test_restore_category_subcategory_under_active_parent_succeeds(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        archived_subcategory: CategoryData,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{archived_subcategory['id']}/restore",
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["archived_at"] is None

    async def test_restore_category_without_token(
        self,
        client: AsyncClient,
        archived_category: CategoryData,
    ):
        response = await client.post(
            f"{API_CATEGORIES}/{archived_category['id']}/restore",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestUpdateCategoryConcurrency:
    @pytest.fixture
    def headers(self, independent_login_tokens: dict[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {independent_login_tokens['access_token']}"}

    async def test_update_category_concurrent_moves_sharing_category_conflicts(
        self,
        independent_client: AsyncClient,
        independent_session_factory: async_sessionmaker[AsyncSession],
        headers: dict[str, str],
        mocker: MockerFixture,
    ):
        """X goes under Y while Y goes under Z: both pass the checks alone, together they give
        three levels. Y is the shared category, so the second request waits for the first."""
        x_category, y_category, z_category = [
            await create_category(independent_client, category_payload(name), headers)
            for name in RACE_CATEGORY_NAMES
        ]
        gate = FirstCallGate()
        mocker.patch.object(
            CategoryRepository,
            "has_subcategories",
            autospec=True,
            side_effect=gate.wrap(CategoryRepository.has_subcategories),
        )

        first_response, second_response = await run_second_behind_first(
            independent_client.put(
                f"{API_CATEGORIES}/{x_category['id']}",
                json=category_payload(x_category["name"], parent_id=y_category["id"]),
                headers=headers,
            ),
            independent_client.put(
                f"{API_CATEGORIES}/{y_category['id']}",
                json=category_payload(y_category["name"], parent_id=z_category["id"]),
                headers=headers,
            ),
            gate=gate,
            session_factory=independent_session_factory,
        )

        assert first_response.status_code == status.HTTP_200_OK
        assert second_response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(second_response, ErrorCode.NESTING_TOO_DEEP, ["body", "parent_id"])


class TestArchiveCategoryConcurrency:
    @pytest.fixture
    def headers(self, independent_login_tokens: dict[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {independent_login_tokens['access_token']}"}

    async def test_archive_category_subcategory_created_meanwhile_is_archived_with_parent(
        self,
        independent_client: AsyncClient,
        independent_session_factory: async_sessionmaker[AsyncSession],
        headers: dict[str, str],
        mocker: MockerFixture,
    ):
        """The subcategory is being added under the locked parent while the parent is archived. The
        archive waits for the lock and must still catch the subcategory that has just committed."""
        parent = await create_category(independent_client, category_payload(PARENT_NAME), headers)
        gate = FirstCallGate()
        mocker.patch.object(
            CategoryRepository,
            "add",
            autospec=True,
            side_effect=gate.wrap(CategoryRepository.add),
        )

        create_response, archive_response = await run_second_behind_first(
            independent_client.post(
                API_CATEGORIES,
                json=category_payload(SUBCATEGORY_NAME, parent_id=parent["id"]),
                headers=headers,
            ),
            independent_client.delete(f"{API_CATEGORIES}/{parent['id']}", headers=headers),
            gate=gate,
            session_factory=independent_session_factory,
        )

        assert create_response.status_code == status.HTTP_201_CREATED
        assert archive_response.status_code == status.HTTP_204_NO_CONTENT
        categories = await get_all_categories_by_id(independent_client, headers)
        parent_archived_at = categories[parent["id"]]["archived_at"]
        assert parent_archived_at is not None
        assert categories[create_response.json()["id"]]["archived_at"] == parent_archived_at
