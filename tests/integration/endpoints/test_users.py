import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi import status
from httpx import AsyncClient
from pytest_mock import MockerFixture
from sessionwarden import MAX_SESSION_PAGE_LIMIT, MAX_SESSION_PAGE_OFFSET, SessionRevocationReason
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from structlog.testing import capture_logs

from app.core import utc_now
from app.core.error_codes import ErrorCode, FieldErrorCode
from app.models import User, UserSession
from app.services.user_service import PASSWORD_INVALID_CHARACTERS_MESSAGE
from app.services.user_session_service import SESSION_NOT_FOUND_MESSAGE
from tests.auth_defaults import INITIAL_PASSWORD_VERSION
from tests.integration.endpoints.helpers import (
    CONCURRENCY_TIMEOUT_SECONDS,
    INVALID_CHARACTERS_PASSWORD,
    OVER_MAX_PASSWORD,
    FirstCallGate,
    assert_field_error,
    assert_no_field_errors,
    assert_validation_error,
    count_checked_out_connections_while_held,
    hold_argon2,
    run_concurrently,
    run_second_behind_first,
    session_id_from_headers,
    store_outdated_password_hash,
)
from tests.integration.endpoints.types import AuthenticatedUser, UserData

API_USERS_ME = "/api/v1/users/me"
API_USERS_ME_UPDATE_USERNAME = "/api/v1/users/me/username"
API_USERS_ME_UPDATE_PASSWORD = "/api/v1/users/me/password"
API_USERS_ME_SESSIONS = "/api/v1/users/me/sessions"
API_AUTH_LOGIN = "/api/v1/auth/login"
API_AUTH_REFRESH = "/api/v1/auth/refresh"

SECOND_DEVICE_USER_AGENT = "Second device browser"
SESSION_TIME_OFFSET = timedelta(days=1)


@pytest.fixture
async def second_device_tokens(
    client: AsyncClient, authenticated_user: AuthenticatedUser
) -> dict[str, str]:
    response = await client.post(
        API_AUTH_LOGIN,
        json={
            "email": authenticated_user["user"]["email"],
            "password": authenticated_user["user"]["password"],
        },
        headers={"User-Agent": SECOND_DEVICE_USER_AGENT},
    )
    assert response.status_code == status.HTTP_200_OK
    return response.json()


@pytest.fixture
def second_device_headers(second_device_tokens: dict[str, str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {second_device_tokens['access_token']}"}


class TestGetMe:
    async def test_get_me_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.get(
            API_USERS_ME,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["email"] == authenticated_user["user"]["email"]
        assert body["username"] == authenticated_user["user"]["username"]
        assert "id" in body
        assert "hashed_password" not in body
        assert "password" not in body

    async def test_get_me_without_token_unauthorized(self, client: AsyncClient):
        response = await client.get(
            API_USERS_ME,
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestGetSessions:
    async def test_get_sessions_returns_own_sessions_with_current_flag(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        second_device_headers: dict[str, str],
        other_authenticated_user: AuthenticatedUser,
    ):
        current_session_id = str(session_id_from_headers(authenticated_user["headers"]))
        second_session_id = str(session_id_from_headers(second_device_headers))
        other_session_id = str(session_id_from_headers(other_authenticated_user["headers"]))
        expected_session_ids = {current_session_id, second_session_id}
        expected_fields = {"id", "user_agent", "created_at", "last_used_at", "is_current"}
        default_limit = 200
        default_offset = 0

        for headers in (authenticated_user["headers"], second_device_headers):
            response = await client.get(API_USERS_ME_SESSIONS, headers=headers)

            assert response.status_code == status.HTTP_200_OK
            body = response.json()
            assert body["limit"] == default_limit
            assert body["offset"] == default_offset
            assert body["has_more"] is False
            assert {item["id"] for item in body["items"]} == expected_session_ids
            assert other_session_id not in {item["id"] for item in body["items"]}
            requesting_session_id = str(session_id_from_headers(headers))
            for item in body["items"]:
                assert set(item) == expected_fields
                assert item["is_current"] is (item["id"] == requesting_session_id)
                assert datetime.fromisoformat(item["created_at"]).tzinfo is not None
                assert datetime.fromisoformat(item["last_used_at"]).tzinfo is not None
                if item["id"] == second_session_id:
                    assert item["user_agent"] == SECOND_DEVICE_USER_AGENT

    async def test_get_sessions_pages_return_no_duplicates(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        second_device_headers: dict[str, str],
    ):
        page_size = 1
        expected_session_ids = [
            str(session_id_from_headers(second_device_headers)),
            str(session_id_from_headers(authenticated_user["headers"])),
        ]
        for offset, expected_session_id in enumerate(expected_session_ids):
            response = await client.get(
                API_USERS_ME_SESSIONS,
                params={"limit": page_size, "offset": offset},
                headers=authenticated_user["headers"],
            )

            assert response.status_code == status.HTTP_200_OK
            body = response.json()
            assert [item["id"] for item in body["items"]] == [expected_session_id]
            assert body["limit"] == page_size
            assert body["offset"] == offset
            assert body["has_more"] is (offset + page_size < len(expected_session_ids))

        response = await client.get(
            API_USERS_ME_SESSIONS,
            params={"limit": page_size, "offset": len(expected_session_ids)},
            headers=authenticated_user["headers"],
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["items"] == []
        assert response.json()["has_more"] is False

    async def test_get_sessions_max_offset_returns_empty_page(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        response = await client.get(
            API_USERS_ME_SESSIONS,
            params={"offset": MAX_SESSION_PAGE_OFFSET},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert body["items"] == []
        assert body["offset"] == MAX_SESSION_PAGE_OFFSET
        assert body["has_more"] is False

    async def test_get_sessions_expired_session_excluded(
        self,
        client: AsyncClient,
        test_session: AsyncSession,
        authenticated_user: AuthenticatedUser,
        second_device_headers: dict[str, str],
    ):
        expired_session_id = session_id_from_headers(second_device_headers)
        await test_session.execute(
            update(UserSession)
            .where(UserSession.id == expired_session_id)
            .values(expires_at=utc_now() - SESSION_TIME_OFFSET)
        )

        response = await client.get(API_USERS_ME_SESSIONS, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_200_OK
        expected_session_ids = [str(session_id_from_headers(authenticated_user["headers"]))]
        assert [item["id"] for item in response.json()["items"]] == expected_session_ids

    @pytest.mark.parametrize(
        "field, value, code",
        [
            pytest.param("limit", 0, FieldErrorCode.GREATER_THAN_EQUAL, id="zero_limit"),
            pytest.param(
                "limit",
                MAX_SESSION_PAGE_LIMIT + 1,
                FieldErrorCode.LESS_THAN_EQUAL,
                id="limit_over_max",
            ),
            pytest.param("offset", -1, FieldErrorCode.GREATER_THAN_EQUAL, id="negative_offset"),
            pytest.param(
                "offset",
                MAX_SESSION_PAGE_OFFSET + 1,
                FieldErrorCode.LESS_THAN_EQUAL,
                id="offset_over_max",
            ),
        ],
    )
    async def test_get_sessions_invalid_pagination_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        field: str,
        value: int,
        code: FieldErrorCode,
    ):
        response = await client.get(
            API_USERS_ME_SESSIONS,
            params={field: value},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", field], code)

    async def test_get_sessions_without_token_unauthorized(self, client: AsyncClient):
        response = await client.get(API_USERS_ME_SESSIONS)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestRevokeSession:
    async def test_revoke_session_other_device_session_succeeds(
        self,
        client: AsyncClient,
        test_session: AsyncSession,
        authenticated_user: AuthenticatedUser,
        second_device_tokens: dict[str, str],
        second_device_headers: dict[str, str],
    ):
        second_session_id = session_id_from_headers(second_device_headers)

        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{second_session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""
        revoked_reason = await test_session.scalar(
            select(UserSession.revoked_reason).where(UserSession.id == second_session_id)
        )
        assert revoked_reason == SessionRevocationReason.REVOKED_BY_USER
        other_response = await client.get(API_USERS_ME, headers=second_device_headers)
        assert other_response.status_code == status.HTTP_401_UNAUTHORIZED
        refresh_response = await client.post(
            API_AUTH_REFRESH, json={"refresh_token": second_device_tokens["refresh_token"]}
        )
        assert refresh_response.status_code == status.HTTP_401_UNAUTHORIZED
        current_response = await client.get(API_USERS_ME, headers=authenticated_user["headers"])
        assert current_response.status_code == status.HTTP_200_OK
        sessions_response = await client.get(
            API_USERS_ME_SESSIONS, headers=authenticated_user["headers"]
        )
        assert sessions_response.status_code == status.HTTP_200_OK
        expected_session_ids = [str(session_id_from_headers(authenticated_user["headers"]))]
        assert [item["id"] for item in sessions_response.json()["items"]] == expected_session_ids

    async def test_revoke_session_other_user_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        other_authenticated_user: AuthenticatedUser,
    ):
        foreign_session_id = session_id_from_headers(other_authenticated_user["headers"])

        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{foreign_session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == SESSION_NOT_FOUND_MESSAGE
        assert_no_field_errors(response, ErrorCode.NOT_FOUND)
        other_response = await client.get(API_USERS_ME, headers=other_authenticated_user["headers"])
        assert other_response.status_code == status.HTTP_200_OK

    async def test_revoke_session_unknown_id_not_found(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
    ):
        session_id = uuid.uuid4()

        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == SESSION_NOT_FOUND_MESSAGE
        assert_no_field_errors(response, ErrorCode.NOT_FOUND)

    async def test_revoke_session_revoked_session_not_found(
        self,
        client: AsyncClient,
        test_session: AsyncSession,
        authenticated_user: AuthenticatedUser,
        second_device_headers: dict[str, str],
    ):
        session_id = session_id_from_headers(second_device_headers)
        revoke_response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{session_id}", headers=authenticated_user["headers"]
        )
        assert revoke_response.status_code == status.HTTP_204_NO_CONTENT

        state_query = select(UserSession.revoked_at, UserSession.revoked_reason).where(
            UserSession.id == session_id
        )
        original_state = (await test_session.execute(state_query)).one()

        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == SESSION_NOT_FOUND_MESSAGE
        assert_no_field_errors(response, ErrorCode.NOT_FOUND)
        assert (await test_session.execute(state_query)).one() == original_state

    async def test_revoke_session_expired_session_not_found(
        self,
        client: AsyncClient,
        test_session: AsyncSession,
        authenticated_user: AuthenticatedUser,
        second_device_headers: dict[str, str],
    ):
        session_id = session_id_from_headers(second_device_headers)
        now = utc_now()
        await test_session.execute(
            update(UserSession)
            .where(UserSession.id == session_id)
            .values(expires_at=now - SESSION_TIME_OFFSET)
        )
        state_query = select(UserSession.revoked_at, UserSession.revoked_reason).where(
            UserSession.id == session_id
        )
        original_state = (await test_session.execute(state_query)).one_or_none()

        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["detail"] == SESSION_NOT_FOUND_MESSAGE
        assert_no_field_errors(response, ErrorCode.NOT_FOUND)
        assert (await test_session.execute(state_query)).one_or_none() == original_state

    async def test_revoke_session_invalid_id_rejected(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        invalid_session_id = "not-a-uuid"
        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{invalid_session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.json()["code"] == ErrorCode.VALIDATION_FAILED
        assert response.json()["errors"][0]["loc"] == ["path", "session_id"]

    async def test_revoke_session_current_session_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        session_id = session_id_from_headers(authenticated_user["headers"])
        response = await client.delete(
            f"{API_USERS_ME_SESSIONS}/{session_id}", headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""
        me_response = await client.get(API_USERS_ME, headers=authenticated_user["headers"])
        assert me_response.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_revoke_session_without_token_unauthorized(self, client: AsyncClient):
        session_id = uuid.uuid4()
        response = await client.delete(f"{API_USERS_ME_SESSIONS}/{session_id}")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestRevokeOtherSessions:
    async def test_revoke_other_sessions_keeps_current_and_other_users_sessions(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        second_device_tokens: dict[str, str],
        second_device_headers: dict[str, str],
        other_authenticated_user: AuthenticatedUser,
    ):
        response = await client.delete(API_USERS_ME_SESSIONS, headers=authenticated_user["headers"])

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""
        current_response = await client.get(API_USERS_ME, headers=authenticated_user["headers"])
        assert current_response.status_code == status.HTTP_200_OK
        second_response = await client.get(API_USERS_ME, headers=second_device_headers)
        assert second_response.status_code == status.HTTP_401_UNAUTHORIZED
        refresh_response = await client.post(
            API_AUTH_REFRESH, json={"refresh_token": second_device_tokens["refresh_token"]}
        )
        assert refresh_response.status_code == status.HTTP_401_UNAUTHORIZED
        foreign_response = await client.get(
            API_USERS_ME, headers=other_authenticated_user["headers"]
        )
        assert foreign_response.status_code == status.HTTP_200_OK
        sessions_response = await client.get(
            API_USERS_ME_SESSIONS, headers=authenticated_user["headers"]
        )
        assert sessions_response.status_code == status.HTTP_200_OK
        expected_session_ids = [str(session_id_from_headers(authenticated_user["headers"]))]
        assert [item["id"] for item in sessions_response.json()["items"]] == expected_session_ids

        repeated_response = await client.delete(
            API_USERS_ME_SESSIONS, headers=authenticated_user["headers"]
        )
        assert repeated_response.status_code == status.HTTP_204_NO_CONTENT
        assert repeated_response.content == b""

    async def test_revoke_other_sessions_without_token_unauthorized(self, client: AsyncClient):
        response = await client.delete(API_USERS_ME_SESSIONS)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED


class TestUpdateUsername:
    async def test_update_username_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        payload = {"new_username": "newusername"}

        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        assert body["username"] == payload["new_username"]
        assert body["email"] == authenticated_user["user"]["email"]
        assert "hashed_password" not in body
        assert "password" not in body

        me_response = await client.get(
            API_USERS_ME,
            headers=authenticated_user["headers"],
        )

        assert me_response.status_code == status.HTTP_200_OK

        assert me_response.json()["username"] == payload["new_username"]

    async def test_update_username_taken_username_conflicts(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        payload = {
            "new_username": "takenusername",
        }
        register_response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "other@test.com",
                "username": payload["new_username"],
                "password": authenticated_user["user"]["password"],
            },
        )

        assert register_response.status_code == status.HTTP_201_CREATED

        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT

        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body", "new_username"])

    async def test_update_username_other_user_username_other_case_conflicts(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        taken_username = "takenusername"
        register_response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "other@test.com",
                "username": taken_username,
                "password": authenticated_user["user"]["password"],
            },
        )
        assert register_response.status_code == status.HTTP_201_CREATED

        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json={"new_username": taken_username.upper()},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_409_CONFLICT
        assert_field_error(response, ErrorCode.ALREADY_EXISTS, ["body", "new_username"])

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param({"new_username": "ab"}, id="too_short"),
            pytest.param({"new_username": "a" * 55}, id="too_long"),
            pytest.param({"new_username": "user name"}, id="contains_space"),
            pytest.param({"new_username": "user@name"}, id="special_chars"),
            pytest.param({}, id="missing_new_username"),
        ],
    )
    async def test_update_username_invalid_payload_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        payload: dict[str, str],
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert "detail" in response.json()

    async def test_update_username_without_token_unauthorized(
        self,
        client: AsyncClient,
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME, json={"new_username": "newusername"}
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()

    async def test_update_username_own_username_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json={"new_username": authenticated_user["user"]["username"]},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["username"] == authenticated_user["user"]["username"]
        assert body["email"] == authenticated_user["user"]["email"]
        assert "password" not in body
        assert "hashed_password" not in body

    async def test_update_username_own_username_other_case_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        new_username = authenticated_user["user"]["username"].upper()

        response = await client.put(
            API_USERS_ME_UPDATE_USERNAME,
            json={"new_username": new_username},
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["username"] == new_username

        me_response = await client.get(API_USERS_ME, headers=authenticated_user["headers"])

        assert me_response.status_code == status.HTTP_200_OK
        assert me_response.json()["username"] == new_username


class TestUpdatePassword:
    async def test_update_password_succeeds(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        payload = {
            "current_password": authenticated_user["user"]["password"],
            "new_password": "New" + authenticated_user["user"]["password"],
        }

        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert response.content == b""

        login_response = await client.post(
            "/api/v1/auth/login",
            json={
                "email": authenticated_user["user"]["email"],
                "password": payload["new_password"],
            },
        )
        assert login_response.status_code == status.HTTP_200_OK
        assert "access_token" in login_response.json()

        old_login = await client.post(
            "/api/v1/auth/login",
            json={
                "email": authenticated_user["user"]["email"],
                "password": authenticated_user["user"]["password"],
            },
        )

        assert old_login.status_code == status.HTTP_401_UNAUTHORIZED

    async def test_update_password_revokes_all_sessions_including_current(
        self,
        client: AsyncClient,
        test_session: AsyncSession,
        authenticated_user: AuthenticatedUser,
        second_device_tokens: dict[str, str],
        second_device_headers: dict[str, str],
    ):
        payload = {
            "current_password": authenticated_user["user"]["password"],
            "new_password": "New" + authenticated_user["user"]["password"],
        }

        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json=payload,
            headers=second_device_headers,
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

        current_response = await client.get(API_USERS_ME, headers=second_device_headers)
        assert current_response.status_code == status.HTTP_401_UNAUTHORIZED

        refresh_response = await client.post(
            API_AUTH_REFRESH, json={"refresh_token": second_device_tokens["refresh_token"]}
        )
        assert refresh_response.status_code == status.HTTP_401_UNAUTHORIZED

        other_response = await client.get(API_USERS_ME, headers=authenticated_user["headers"])
        assert other_response.status_code == status.HTTP_401_UNAUTHORIZED

        session_ids = [
            session_id_from_headers(second_device_headers),
            session_id_from_headers(authenticated_user["headers"]),
        ]
        revoked_reasons = (
            await test_session.scalars(
                select(UserSession.revoked_reason).where(UserSession.id.in_(session_ids))
            )
        ).all()
        assert revoked_reasons == [SessionRevocationReason.PASSWORD_CHANGED] * len(session_ids)

    async def test_update_password_wrong_current_password_unauthorized(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json={
                "current_password": "WrongPassword123",
                "new_password": "NewPassword1234",
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert_field_error(response, ErrorCode.INVALID_CREDENTIALS, ["body", "current_password"])

    async def test_update_password_same_as_current_rejected(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json={
                "current_password": authenticated_user["user"]["password"],
                "new_password": authenticated_user["user"]["password"],
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", "new_password"], FieldErrorCode.SAME_AS_CURRENT)

    async def test_update_password_new_password_with_invalid_characters_rejected(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json={
                "current_password": authenticated_user["user"]["password"],
                "new_password": INVALID_CHARACTERS_PASSWORD,
            },
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_field_error(
            response,
            ErrorCode.VALIDATION_FAILED,
            ["body", "new_password"],
            detail=PASSWORD_INVALID_CHARACTERS_MESSAGE,
        )

    @pytest.mark.parametrize(
        "field",
        [
            pytest.param("current_password", id="current_password"),
            pytest.param("new_password", id="new_password"),
        ],
    )
    async def test_update_password_too_long_password_rejected(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser, field: str
    ):
        payload = {
            "current_password": authenticated_user["user"]["password"],
            "new_password": "NewPassword1234",
        }
        payload[field] = OVER_MAX_PASSWORD

        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["body", field], FieldErrorCode.STRING_TOO_LONG)

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param(
                {
                    "current_password": "Password123",
                    "new_password": "short",
                },
                id="new_password_too_short",
            ),
            pytest.param(
                {
                    "new_password": "NewPassword12345",
                },
                id="missing_current_password",
            ),
            pytest.param(
                {
                    "current_password": "Password123",
                },
                id="missing_new_password",
            ),
        ],
    )
    async def test_update_password_invalid_payload_rejected(
        self,
        client: AsyncClient,
        authenticated_user: AuthenticatedUser,
        payload: dict[str, str],
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json=payload,
            headers=authenticated_user["headers"],
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert "detail" in response.json()

    async def test_update_password_without_token_unauthorized(
        self,
        client: AsyncClient,
    ):
        response = await client.put(
            API_USERS_ME_UPDATE_PASSWORD,
            json={"current_password": "Password123", "new_password": "NewPassword12345"},
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

        assert "detail" in response.json()


class TestUpdatePasswordConcurrency:
    @pytest.fixture
    def headers(self, independent_login_tokens: dict[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {independent_login_tokens['access_token']}"}

    @pytest.fixture
    def new_password(self, independent_registered_user: UserData) -> str:
        return "New" + independent_registered_user["password"]

    def password_payload(self, user: UserData, new_password: str) -> dict[str, str]:
        return {"current_password": user["password"], "new_password": new_password}

    async def test_update_password_concurrent_rehash_succeeds(
        self,
        independent_client: AsyncClient,
        independent_session_factory: async_sessionmaker[AsyncSession],
        independent_registered_user: UserData,
        headers: dict[str, str],
        new_password: str,
        held_user_update: FirstCallGate,
    ):
        await store_outdated_password_hash(independent_session_factory, independent_registered_user)
        login_payload = {
            "email": independent_registered_user["email"],
            "password": independent_registered_user["password"],
        }

        login_response, update_response = await run_second_behind_first(
            independent_client.post(API_AUTH_LOGIN, json=login_payload),
            independent_client.put(
                API_USERS_ME_UPDATE_PASSWORD,
                json=self.password_payload(independent_registered_user, new_password),
                headers=headers,
            ),
            gate=held_user_update,
            session_factory=independent_session_factory,
        )

        assert login_response.status_code == status.HTTP_200_OK
        assert update_response.status_code == status.HTTP_204_NO_CONTENT
        new_login = await independent_client.post(
            API_AUTH_LOGIN, json={**login_payload, "password": new_password}
        )
        assert new_login.status_code == status.HTTP_200_OK

    async def test_update_password_concurrent_second_unauthorized(
        self,
        independent_client: AsyncClient,
        independent_session_factory: async_sessionmaker[AsyncSession],
        independent_registered_user: UserData,
        headers: dict[str, str],
        held_user_update: FirstCallGate,
    ):
        first_new_password = "First" + independent_registered_user["password"]
        second_new_password = "Second" + independent_registered_user["password"]

        with capture_logs() as logs:
            first_response, second_response = await run_second_behind_first(
                independent_client.put(
                    API_USERS_ME_UPDATE_PASSWORD,
                    json=self.password_payload(independent_registered_user, first_new_password),
                    headers=headers,
                ),
                independent_client.put(
                    API_USERS_ME_UPDATE_PASSWORD,
                    json=self.password_payload(independent_registered_user, second_new_password),
                    headers=headers,
                ),
                gate=held_user_update,
                session_factory=independent_session_factory,
            )

        assert first_response.status_code == status.HTTP_204_NO_CONTENT
        assert second_response.status_code == status.HTTP_401_UNAUTHORIZED
        assert_field_error(
            second_response, ErrorCode.INVALID_CREDENTIALS, ["body", "current_password"]
        )
        events = [log["event"] for log in logs]
        assert events.count("password_update_success") == 1
        assert events.count("password_update_rejected_password_changed") == 1

        async with independent_session_factory() as session:
            stored_password_version = await session.scalar(
                select(User.password_version).where(User.id == independent_registered_user["id"])
            )
        assert stored_password_version == INITIAL_PASSWORD_VERSION + 1

        first_login = await independent_client.post(
            API_AUTH_LOGIN,
            json={
                "email": independent_registered_user["email"],
                "password": first_new_password,
            },
        )
        second_login = await independent_client.post(
            API_AUTH_LOGIN,
            json={
                "email": independent_registered_user["email"],
                "password": second_new_password,
            },
        )
        assert first_login.status_code == status.HTTP_200_OK
        assert second_login.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize("operation", ["verify", "hash"])
    async def test_update_password_during_argon2_user_unlocked(
        self,
        mocker: MockerFixture,
        independent_client: AsyncClient,
        independent_session_factory: async_sessionmaker[AsyncSession],
        independent_registered_user: UserData,
        headers: dict[str, str],
        new_password: str,
        operation: str,
    ):
        gate = hold_argon2(mocker, operation)

        async def lock_user_row_without_waiting() -> None:
            await asyncio.wait_for(gate.entered.wait(), timeout=CONCURRENCY_TIMEOUT_SECONDS)

            try:
                # NOWAIT fails at once if the row is locked, so success proves it is free
                async with independent_session_factory() as session:
                    await session.execute(
                        text("SELECT id FROM users WHERE id = :user_id FOR UPDATE NOWAIT"),
                        {"user_id": independent_registered_user["id"]},
                    )
            finally:
                gate.release.set()

        response, _ = await run_concurrently(
            independent_client.put(
                API_USERS_ME_UPDATE_PASSWORD,
                json=self.password_payload(independent_registered_user, new_password),
                headers=headers,
            ),
            lock_user_row_without_waiting(),
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.parametrize("operation", ["verify", "hash"])
    async def test_update_password_during_argon2_connection_released(
        self,
        mocker: MockerFixture,
        test_engine: AsyncEngine,
        independent_client: AsyncClient,
        independent_registered_user: UserData,
        headers: dict[str, str],
        new_password: str,
        operation: str,
    ):
        expected_checked_out_connections = 0
        gate = hold_argon2(mocker, operation)

        response, checked_out_connections = await run_concurrently(
            independent_client.put(
                API_USERS_ME_UPDATE_PASSWORD,
                json=self.password_payload(independent_registered_user, new_password),
                headers=headers,
            ),
            count_checked_out_connections_while_held(gate, test_engine),
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert checked_out_connections == expected_checked_out_connections
