import pytest
from fastapi import status
from httpx import AsyncClient

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import CategoryType
from app.schemas.pagination import MAX_PAGE_OFFSET
from app.schemas.validators import MAX_NAME_LENGTH
from app.services.default_categories import DEFAULT_CATEGORIES
from tests.integration.endpoints.helpers import (
    archive_category,
    assert_field_error,
    assert_validation_error,
    category_payload,
    create_category,
)
from tests.integration.endpoints.types import AuthenticatedUser, CategoryData

API_CATEGORIES = "/api/v1/categories"
API_AUTH_REGISTER = "/api/v1/auth/register"
API_AUTH_LOGIN = "/api/v1/auth/login"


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
            API_CATEGORIES, headers=authenticated_user["headers"], params={"category_status": "all"}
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
        missing = await client.put(f"{API_CATEGORIES}/999", json=payload, headers=headers)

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
            f"{API_CATEGORIES}/999", json=payload, headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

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
            f"{API_CATEGORIES}/999", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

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
            f"{API_CATEGORIES}/999/restore", headers=authenticated_user["headers"]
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
