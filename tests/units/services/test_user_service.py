import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import status
from pytest_mock import MockerFixture
from sessionwarden import SessionRevocationReason
from sessionwarden.protocols import USER_AGENT_MAX_LENGTH
from sessionwarden.rules import INITIAL_REFRESH_GENERATION
from structlog.testing import capture_logs

from app.core import UnitOfWork, settings
from app.core.error_codes import ErrorCode
from app.core.exceptions import AuthenticationException, ValueExistsException
from app.core.security import (
    Argon2Hasher,
    PasswordHashQueueFullError,
    create_refresh_token,
    derive_refresh_secret,
    fingerprint_email,
    hash_refresh_secret,
    parse_refresh_token,
    verify_refresh_token_signature,
    verify_token,
)
from app.models import User, UserSession
from app.repositories import CategoryRepository, UserRepository, UserSessionRepository
from app.schemas import PasswordUpdate, UserCreate, UserLogin, UsernameUpdate, UserResponse
from app.services import UserService
from app.services.default_categories import DEFAULT_CATEGORIES
from app.services.user_service import (
    CURRENT_PASSWORD_INCORRECT_MESSAGE,
    INVALID_CREDENTIALS_MESSAGE,
)
from app.services.validators import USER_NO_LONGER_EXISTS_MESSAGE
from tests.units.services.helpers import (
    as_persisted,
    as_persisted_all,
    assert_model_fields,
    forge_refresh_token,
    make_user,
)

SESSION_TIME_OFFSET = timedelta(days=1)

# A current secret of the kind issued before secrets were derived from the generation
RANDOM_CURRENT_SECRET = "random-current-secret"

# Every session field a refresh could change
SESSION_FIELDS = (
    "refresh_token_hash",
    "previous_refresh_token_hash",
    "refresh_generation",
    "rotated_at",
    "last_used_at",
    "expires_at",
    "revoked_at",
    "revoked_reason",
)


def keep_unrotated(session: UserSession, now: datetime, secret: str) -> None:
    pass


def set_unrelated_previous(session: UserSession, now: datetime, secret: str) -> None:
    session.previous_refresh_token_hash = hash_refresh_secret("previous-secret")
    session.rotated_at = now


def expire_rotation_grace(session: UserSession, now: datetime, secret: str) -> None:
    grace_interval = timedelta(seconds=settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS)
    boundary_offset = timedelta(microseconds=1)
    session.previous_refresh_token_hash = hash_refresh_secret(secret)
    session.rotated_at = now - grace_interval - boundary_offset


def set_previous_without_rotated_at(session: UserSession, now: datetime, secret: str) -> None:
    session.previous_refresh_token_hash = hash_refresh_secret(secret)


class TestRegister:
    @pytest.fixture
    def data(
        self,
        existing_user: User,
        plain_existing_user_password: str,
    ):
        return UserCreate(
            email=existing_user.email,
            username=existing_user.username,
            password=plain_existing_user_password,
        )

    async def test_register_returns_created_user(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        hashed_password = "hashed"
        expected_commit_count = 2

        mock_hash = password_hasher_mock.hash
        password_hasher_mock.hash.return_value = hashed_password

        user_repo_mock.get_by_email.return_value = None
        user_repo_mock.get_by_username.return_value = None

        user_repo_mock.add.side_effect = as_persisted
        category_repo_mock.add_all.side_effect = as_persisted_all

        result = await user_service.register_user(data)

        created_user = user_repo_mock.add.call_args[0][0]
        created_categories = category_repo_mock.add_all.call_args[0][0]

        assert result == UserResponse.model_validate(created_user)

        assert_model_fields(
            created_user, email=data.email, username=data.username, hashed_password=hashed_password
        )

        assert [(category.name, category.type) for category in created_categories] == list(
            DEFAULT_CATEGORIES
        )
        assert all(category.user_id == created_user.id for category in created_categories)

        user_repo_mock.get_by_email.assert_called_once_with(data.email)

        user_repo_mock.get_by_username.assert_called_once_with(data.username)

        mock_hash.assert_awaited_once_with(data.password)

        user_repo_mock.add.assert_called_once()

        category_repo_mock.add_all.assert_awaited_once()

        assert unit_of_work_mock.commit.await_count == expected_commit_count

    async def test_register_commits_before_hashing_password(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        hashed_password = "hashed"
        expected_commit_count = 2
        user_repo_mock.get_by_email.return_value = None
        user_repo_mock.get_by_username.return_value = None
        user_repo_mock.add.side_effect = as_persisted
        category_repo_mock.add_all.side_effect = as_persisted_all

        async def hash_password(password: str) -> str:
            user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
            user_repo_mock.get_by_username.assert_awaited_once_with(data.username)
            unit_of_work_mock.commit.assert_awaited_once_with()
            user_repo_mock.add.assert_not_awaited()
            category_repo_mock.add_all.assert_not_awaited()
            return hashed_password

        password_hasher_mock.hash.side_effect = hash_password

        result = await user_service.register_user(data)

        created_user = user_repo_mock.add.call_args[0][0]
        assert result == UserResponse.model_validate(created_user)
        assert created_user.hashed_password == hashed_password
        password_hasher_mock.hash.assert_awaited_once_with(data.password)
        assert unit_of_work_mock.commit.await_count == expected_commit_count

    async def test_register_full_hash_queue_raises_queue_full(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        pending_count = 22
        error = PasswordHashQueueFullError(pending_count)
        password_hasher_mock.hash.side_effect = error
        user_repo_mock.get_by_email.return_value = None
        user_repo_mock.get_by_username.return_value = None

        with pytest.raises(PasswordHashQueueFullError) as exc_info:
            await user_service.register_user(data)

        assert exc_info.value is error
        password_hasher_mock.hash.assert_awaited_once_with(data.password)
        user_repo_mock.add.assert_not_awaited()
        category_repo_mock.add_all.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_register_existing_email_raises_already_exists(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserCreate,
    ):
        user_repo_mock.get_by_email.return_value = existing_user

        with pytest.raises(ValueExistsException, match="User with this email already exists"):
            await user_service.register_user(data)

        user_repo_mock.get_by_email.assert_called_once_with(data.email)

        password_hasher_mock.hash.assert_not_called()

        user_repo_mock.add.assert_not_called()

        category_repo_mock.add_all.assert_not_awaited()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_register_existing_username_raises_already_exists(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserCreate,
    ):
        user_repo_mock.get_by_email.return_value = None
        user_repo_mock.get_by_username.return_value = existing_user

        with pytest.raises(ValueExistsException, match="User with this username already exists"):
            await user_service.register_user(data)

        user_repo_mock.get_by_username.assert_called_once_with(data.username)

        password_hasher_mock.hash.assert_not_called()

        user_repo_mock.add.assert_not_called()

        category_repo_mock.add_all.assert_not_awaited()

        unit_of_work_mock.commit.assert_not_awaited()


class TestAuthenticate:
    @pytest.fixture
    def data(
        self,
        existing_user: User,
        plain_existing_user_password: str,
    ):
        return UserLogin(
            email=existing_user.email,
            password=plain_existing_user_password,
        )

    @pytest.mark.parametrize(
        "user_agent",
        [
            pytest.param("unit-test-agent", id="with_user_agent"),
            pytest.param(None, id="without_user_agent"),
        ],
    )
    async def test_authenticate_returns_token_pair(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
        user_agent: str | None,
    ):
        mocked_token = "mocked_token"
        session_id = uuid.uuid4()
        now = datetime.now(UTC)
        session_idle_days = 7
        refresh_secret = derive_refresh_secret(session_id, INITIAL_REFRESH_GENERATION)
        expected_commit_count = 2
        access_token_expire_minutes = 7
        access_lifetime = timedelta(minutes=access_token_expire_minutes)
        expected_expires_in = int(access_lifetime.total_seconds())

        mocker.patch("app.services.user_service.utc_now", return_value=now)
        mocker.patch("app.services.user_service.settings.SESSION_IDLE_DAYS", session_idle_days)
        mocker.patch(
            "app.services.user_service.settings.ACCESS_TOKEN_EXPIRE_MINUTES",
            access_token_expire_minutes,
        )
        mocker.patch("app.services.user_service.uuid4", return_value=session_id)

        def persist_user_session(user_session: UserSession) -> UserSession:
            assert user_session.refresh_token_hash == hash_refresh_secret(refresh_secret)
            return user_session

        mock_password = password_hasher_mock.verify
        password_hasher_mock.verify.return_value = True

        mock_token = mocker.patch(
            "app.services.user_service.create_access_token", return_value=mocked_token
        )

        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user
        user_session_repo_mock.add.side_effect = persist_user_session

        result = await user_service.authenticate(data, user_agent=user_agent)

        created_session = user_session_repo_mock.add.await_args.args[0]

        assert result.access_token == mocked_token
        assert result.expires_in == expected_expires_in
        parsed_token = parse_refresh_token(result.refresh_token)
        assert parsed_token is not None
        assert parsed_token.session_id == session_id
        assert parsed_token.secret == refresh_secret
        assert verify_refresh_token_signature(*parsed_token)
        assert created_session.refresh_token_hash != refresh_secret

        assert isinstance(created_session, UserSession)

        assert_model_fields(
            created_session,
            id=session_id,
            user_id=existing_user.id,
            user_agent=user_agent,
            created_at=now,
            last_used_at=now,
            expires_at=now + timedelta(days=session_idle_days),
            revoked_at=None,
            refresh_token_hash=hash_refresh_secret(refresh_secret),
            refresh_generation=INITIAL_REFRESH_GENERATION,
        )

        user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)

        mock_password.assert_awaited_once_with(data.password, existing_user.hashed_password)

        user_session_repo_mock.delete_expired_sessions.assert_awaited_once_with(
            existing_user.id, now
        )

        user_session_repo_mock.add.assert_awaited_once_with(created_session)

        assert unit_of_work_mock.commit.await_count == expected_commit_count

        mock_token.assert_called_once_with(
            {"sub": str(existing_user.id), "sid": str(session_id)},
            expires_delta=access_lifetime,
        )

    async def test_authenticate_outdated_hash_updates_hashed_password(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        existing_user: User,
        data: UserLogin,
    ):
        verified_hash = existing_user.hashed_password
        verified_password_version = existing_user.password_version
        verified_password_changed_at = existing_user.password_changed_at
        rehashed_password = "rehashed-password"

        password_hasher_mock.verify.return_value = True
        password_hasher_mock.needs_rehash.return_value = True
        password_hasher_mock.hash.return_value = rehashed_password
        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user

        with capture_logs() as logs:
            await user_service.authenticate(data, user_agent=None)

        created_session = user_session_repo_mock.add.await_args.args[0]

        password_hasher_mock.needs_rehash.assert_called_once_with(verified_hash)
        password_hasher_mock.hash.assert_awaited_once_with(data.password)
        user_repo_mock.update.assert_awaited_once_with(existing_user)
        assert existing_user.hashed_password == rehashed_password
        assert existing_user.password_version == verified_password_version
        assert existing_user.password_changed_at == verified_password_changed_at
        assert logs == [
            {
                "event": "password_rehashed",
                "user_id": existing_user.id,
                "log_level": "info",
            },
            {
                "event": "user_authenticate_success",
                "user_id": existing_user.id,
                "session_id": str(created_session.id),
                "log_level": "info",
            },
        ]

    async def test_authenticate_outdated_hash_rehashes_before_locking(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        existing_user: User,
        data: UserLogin,
    ):
        rehashed_password = "rehashed-password"
        password_hasher_mock.verify.return_value = True
        password_hasher_mock.needs_rehash.return_value = True
        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user

        async def hash_password(*args) -> str:
            user_repo_mock.get_by_id_for_update.assert_not_awaited()
            return rehashed_password

        password_hasher_mock.hash.side_effect = hash_password

        await user_service.authenticate(data, user_agent=None)

        password_hasher_mock.hash.assert_awaited_once_with(data.password)
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)

    async def test_authenticate_fresh_hash_skips_rehash(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        existing_user: User,
        data: UserLogin,
    ):
        verified_hash = existing_user.hashed_password
        password_hasher_mock.verify.return_value = True
        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user

        await user_service.authenticate(data, user_agent=None)

        password_hasher_mock.needs_rehash.assert_called_once_with(verified_hash)
        password_hasher_mock.hash.assert_not_awaited()
        user_repo_mock.update.assert_not_awaited()

    async def test_authenticate_full_queue_skips_rehash(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        existing_user: User,
        data: UserLogin,
    ):
        verified_hash = existing_user.hashed_password
        pending_count = 22
        error = PasswordHashQueueFullError(pending_count)
        password_hasher_mock.verify.return_value = True
        password_hasher_mock.needs_rehash.return_value = True
        password_hasher_mock.hash.side_effect = error
        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user

        with capture_logs() as logs:
            await user_service.authenticate(data, user_agent=None)

        created_session = user_session_repo_mock.add.await_args.args[0]

        password_hasher_mock.hash.assert_awaited_once_with(data.password)
        assert existing_user.hashed_password == verified_hash
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.add.assert_awaited_once()
        assert logs == [
            {
                "event": "password_rehash_skipped_queue_full",
                "user_id": existing_user.id,
                "pending_count": pending_count,
                "log_level": "warning",
            },
            {
                "event": "user_authenticate_success",
                "user_id": existing_user.id,
                "session_id": str(created_session.id),
                "log_level": "info",
            },
        ]

    async def test_authenticate_commits_before_verifying_password(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
    ):
        user_repo_mock.get_by_email.return_value = existing_user
        mock_password = password_hasher_mock.verify

        async def verify_password(*args) -> bool:
            user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
            unit_of_work_mock.commit.assert_awaited_once_with()
            user_repo_mock.get_by_id_for_update.assert_not_awaited()
            return False

        mock_password.side_effect = verify_password

        with pytest.raises(AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)):
            await user_service.authenticate(data, user_agent=None)

        mock_password.assert_awaited_once_with(data.password, existing_user.hashed_password)
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_authenticate_unknown_email_commits_before_dummy_verify(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserLogin,
    ):
        user_repo_mock.get_by_email.return_value = None
        mock_password = password_hasher_mock.verify_dummy

        async def verify_password(*args) -> bool:
            user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
            unit_of_work_mock.commit.assert_awaited_once_with()
            user_repo_mock.get_by_id_for_update.assert_not_awaited()
            return False

        mock_password.side_effect = verify_password

        with pytest.raises(AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)):
            await user_service.authenticate(data, user_agent=None)

        mock_password.assert_awaited_once_with(data.password)
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_authenticate_long_user_agent_sets_truncated_value(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        existing_user: User,
        data: UserLogin,
    ):
        mocked_token = "mocked_token"
        expected_user_agent = "a" * USER_AGENT_MAX_LENGTH
        user_agent = expected_user_agent + "b"

        password_hasher_mock.verify.return_value = True
        mocker.patch("app.services.user_service.create_access_token", return_value=mocked_token)

        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user

        await user_service.authenticate(data, user_agent=user_agent)

        created_session = user_session_repo_mock.add.await_args.args[0]

        assert created_session.user_agent == expected_user_agent

        assert len(created_session.user_agent) == USER_AGENT_MAX_LENGTH

        user_session_repo_mock.add.assert_awaited_once_with(created_session)

    async def test_authenticate_full_hash_queue_raises_queue_full(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
    ):
        pending_count = 22
        error = PasswordHashQueueFullError(pending_count)
        user_repo_mock.get_by_email.return_value = existing_user
        mock_password = password_hasher_mock.verify
        mock_password.side_effect = error

        with pytest.raises(PasswordHashQueueFullError) as exc_info:
            await user_service.authenticate(data, user_agent=None)

        assert exc_info.value is error
        mock_password.assert_awaited_once_with(data.password, existing_user.hashed_password)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.add.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_authenticate_unknown_email_full_hash_queue_raises_queue_full(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserLogin,
    ):
        pending_count = 22
        error = PasswordHashQueueFullError(pending_count)
        user_repo_mock.get_by_email.return_value = None
        mock_password = password_hasher_mock.verify_dummy
        mock_password.side_effect = error

        with pytest.raises(PasswordHashQueueFullError) as exc_info:
            await user_service.authenticate(data, user_agent=None)

        assert exc_info.value is error
        mock_password.assert_awaited_once_with(data.password)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.add.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    @pytest.mark.parametrize(
        "transform_email",
        [
            pytest.param(str.lower, id="lowercase"),
            pytest.param(str.title, id="mixed_case"),
        ],
    )
    async def test_authenticate_unknown_email_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserLogin,
        transform_email: Callable[[str], str],
    ):
        login_data = UserLogin(
            email=transform_email(data.email),
            password=data.password,
        )
        expected_fingerprint = fingerprint_email(data.email)
        mock_password = password_hasher_mock.verify_dummy
        mock_password.return_value = False

        user_repo_mock.get_by_email.return_value = None

        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)
            ):
                await user_service.authenticate(login_data, user_agent=None)

        assert logs == [
            {
                "event": "user_authenticate_failed",
                "email_fingerprint": expected_fingerprint,
                "log_level": "warning",
            }
        ]

        user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()

        mock_password.assert_awaited_once_with(data.password)
        password_hasher_mock.verify.assert_not_awaited()

        user_session_repo_mock.add.assert_not_awaited()

        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_authenticate_wrong_password_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
    ):
        mock_password = password_hasher_mock.verify
        password_hasher_mock.verify.return_value = False

        data.password = "wrong_password"

        user_repo_mock.get_by_email.return_value = existing_user

        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)
            ):
                await user_service.authenticate(data, user_agent=None)

        assert logs == [
            {
                "event": "user_authenticate_failed",
                "user_id": existing_user.id,
                "log_level": "warning",
            }
        ]

        user_repo_mock.get_by_email.assert_awaited_once_with(data.email)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()

        mock_password.assert_awaited_once_with(data.password, existing_user.hashed_password)

        user_session_repo_mock.add.assert_not_awaited()

        unit_of_work_mock.commit.assert_awaited_once_with()

    @pytest.mark.parametrize(
        "needs_rehash",
        [
            pytest.param(False, id="fresh_hash"),
            pytest.param(True, id="outdated_hash"),
        ],
    )
    async def test_authenticate_password_changed_after_verification_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
        needs_rehash: bool,
    ):
        verified_password_version = existing_user.password_version
        changed_hashed_password = "changed-hashed-password"
        rehashed_password = "rehashed-password"
        changed_password_version = verified_password_version + 1

        password_hasher_mock.verify.return_value = True
        password_hasher_mock.needs_rehash.return_value = needs_rehash
        password_hasher_mock.hash.return_value = rehashed_password

        def lock_user_with_changed_password(user_id: int) -> User:
            # Mimic populate_existing: the locked re-read overwrites the same object.
            existing_user.hashed_password = changed_hashed_password
            existing_user.password_version = changed_password_version
            return existing_user

        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.side_effect = lock_user_with_changed_password

        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)
            ) as exc_info:
                await user_service.authenticate(data, user_agent=None)

        assert exc_info.value.code == ErrorCode.INVALID_CREDENTIALS
        assert existing_user.password_version != verified_password_version
        assert logs == [
            {
                "event": "user_authenticate_rejected_password_changed",
                "user_id": existing_user.id,
                "log_level": "warning",
            }
        ]

        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.delete_expired_sessions.assert_not_awaited()
        user_session_repo_mock.add.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_authenticate_hash_changed_without_password_change_returns_token_pair(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        existing_user: User,
        data: UserLogin,
    ):
        mocked_token = "mocked_token"
        verified_hashed_password = existing_user.hashed_password
        verified_password_version = existing_user.password_version
        rehashed_password = "rehashed-hashed-password"

        mock_password = password_hasher_mock.verify
        password_hasher_mock.verify.return_value = True
        mocker.patch("app.services.user_service.create_access_token", return_value=mocked_token)

        def lock_user_with_rehashed_password(user_id: int) -> User:
            # Mimic populate_existing: the locked re-read overwrites the same object.
            # Only the hash changes, the password version stays the same.
            existing_user.hashed_password = rehashed_password
            return existing_user

        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.side_effect = lock_user_with_rehashed_password

        with capture_logs() as logs:
            result = await user_service.authenticate(data, user_agent=None)

        user_session_repo_mock.add.assert_awaited_once()
        created_session = user_session_repo_mock.add.await_args.args[0]

        assert result.access_token == mocked_token
        mock_password.assert_awaited_once_with(data.password, verified_hashed_password)
        assert existing_user.hashed_password == rehashed_password
        assert existing_user.hashed_password != verified_hashed_password
        assert existing_user.password_version == verified_password_version
        assert logs == [
            {
                "event": "user_authenticate_success",
                "user_id": existing_user.id,
                "session_id": str(created_session.id),
                "log_level": "info",
            }
        ]

    async def test_authenticate_user_deleted_after_verification_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserLogin,
    ):
        password_hasher_mock.verify.return_value = True

        user_repo_mock.get_by_email.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = None

        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match=re.escape(INVALID_CREDENTIALS_MESSAGE)
            ) as exc_info:
                await user_service.authenticate(data, user_agent=None)

        assert exc_info.value.code == ErrorCode.INVALID_CREDENTIALS
        assert logs == [
            {
                "event": "user_authenticate_rejected_user_deleted",
                "user_id": existing_user.id,
                "log_level": "warning",
            }
        ]

        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        user_session_repo_mock.add.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()


class TestRefreshSession:
    async def test_refresh_session_reads_clock_after_acquiring_session_lock(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
    ):
        events = []

        async def acquire_session_lock(session_id: uuid.UUID):
            events.append("lock")
            return active_user_session

        def read_clock():
            events.append("clock")
            return session_now

        user_session_repo_mock.get_by_id_for_update.side_effect = acquire_session_lock
        mocker.patch("app.services.user_service.utc_now", side_effect=read_clock)
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        await user_service.refresh_session(refresh_token)

        assert events == ["lock", "clock"]
        assert active_user_session.rotated_at == session_now
        assert active_user_session.last_used_at == session_now
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(active_user_session.id)

    @pytest.mark.parametrize(
        "session_age, expected_remaining_lifetime",
        [
            pytest.param(
                SESSION_TIME_OFFSET,
                timedelta(days=settings.SESSION_IDLE_DAYS),
                id="idle_window",
            ),
            pytest.param(
                timedelta(days=settings.SESSION_MAX_DAYS) - SESSION_TIME_OFFSET,
                SESSION_TIME_OFFSET,
                id="absolute_limit",
            ),
        ],
    )
    async def test_refresh_session_rotates_secret_and_sets_expiration(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
        session_age: timedelta,
        expected_remaining_lifetime: timedelta,
    ):
        access_token_expire_minutes = 11
        access_lifetime = timedelta(minutes=access_token_expire_minutes)
        expected_expires_in = int(access_lifetime.total_seconds())
        mocker.patch(
            "app.services.user_service.settings.ACCESS_TOKEN_EXPIRE_MINUTES",
            access_token_expire_minutes,
        )
        active_user_session.created_at = session_now - session_age
        original_hash = active_user_session.refresh_token_hash
        original_generation = active_user_session.refresh_generation
        original_created_at = active_user_session.created_at
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        expected_expiration = session_now + expected_remaining_lifetime

        result = await user_service.refresh_session(refresh_token)

        parsed_token = parse_refresh_token(result.refresh_token)
        assert parsed_token is not None
        session_id, new_secret, signature = parsed_token
        assert verify_refresh_token_signature(session_id, new_secret, signature)
        assert session_id == active_user_session.id
        assert new_secret != refresh_secret
        assert new_secret == derive_refresh_secret(session_id, original_generation + 1)
        assert active_user_session.refresh_token_hash != original_hash
        assert active_user_session.refresh_token_hash == hash_refresh_secret(new_secret)
        assert active_user_session.previous_refresh_token_hash == original_hash
        assert active_user_session.refresh_generation == original_generation + 1
        assert active_user_session.rotated_at == session_now
        assert active_user_session.last_used_at == session_now
        assert active_user_session.created_at == original_created_at
        assert active_user_session.expires_at == expected_expiration
        assert result.expires_in == expected_expires_in
        payload = verify_token(result.access_token)
        assert payload["sub"] == str(existing_user.id)
        assert payload["sid"] == str(session_id)
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(session_id)
        user_session_repo_mock.get_active_with_user.assert_not_awaited()
        user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
        unit_of_work_mock.commit.assert_awaited_once()

    # Sessions issued before secrets were derived hold a random one, and it must keep working
    async def test_refresh_session_random_secret_updates_to_derived_secret(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        active_user_session: UserSession,
        refresh_secret: str,
    ):
        original_generation = active_user_session.refresh_generation
        assert refresh_secret != derive_refresh_secret(active_user_session.id, original_generation)
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        result = await user_service.refresh_session(refresh_token)

        parsed_token = parse_refresh_token(result.refresh_token)
        assert parsed_token is not None
        expected_secret = derive_refresh_secret(active_user_session.id, original_generation + 1)
        assert parsed_token.secret == expected_secret
        assert active_user_session.refresh_token_hash == hash_refresh_secret(expected_secret)
        assert active_user_session.refresh_generation == original_generation + 1

    @pytest.mark.parametrize(
        "token",
        [
            pytest.param("", id="empty"),
            pytest.param("malformed-token", id="malformed"),
            pytest.param("invalid-uuid.secret.signature", id="invalid_uuid"),
        ],
    )
    async def test_refresh_session_malformed_token_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        token: str,
    ):
        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match="Invalid or expired token"
            ) as exc_info:
                await user_service.refresh_session(token)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        assert logs == [{"event": "refresh_token_rejected_malformed", "log_level": "warning"}]
        user_session_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "signature",
        [
            pytest.param("forged-signature", id="ascii"),
            pytest.param("підроблений-підпис", id="non_ascii"),
        ],
    )
    async def test_refresh_session_invalid_signature_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        signature: str,
    ):
        forged_token = forge_refresh_token(active_user_session.id, refresh_secret, signature)
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(forged_token)

        assert logs == [
            {
                "event": "refresh_token_rejected_invalid_signature",
                "session_id": str(active_user_session.id),
                "log_level": "warning",
            }
        ]
        assert active_user_session.revoked_at is None
        assert active_user_session.revoked_reason is None
        user_session_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_refresh_session_unknown_session_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
    ):
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)
        user_session_repo_mock.get_by_id_for_update.return_value = None

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(refresh_token)

        assert logs == [
            {
                "event": "refresh_token_rejected_session_not_found",
                "session_id": str(active_user_session.id),
                "log_level": "warning",
            }
        ]

        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(active_user_session.id)
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "revoked_reason",
        [pytest.param(reason, id=reason.value.lower()) for reason in SessionRevocationReason],
    )
    async def test_refresh_session_revoked_session_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
        revoked_reason: SessionRevocationReason,
    ):
        revoked_at = session_now - SESSION_TIME_OFFSET
        active_user_session.revoked_at = revoked_at
        active_user_session.revoked_reason = revoked_reason
        active_user_session.expires_at = session_now
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(refresh_token)

        assert logs == [
            {
                "event": "refresh_token_used_on_revoked_session",
                "session_id": str(active_user_session.id),
                "revoked_reason": revoked_reason.value,
                "log_level": "warning",
            }
        ]
        assert active_user_session.revoked_at == revoked_at
        assert active_user_session.revoked_reason == revoked_reason
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "elapsed_since_expiration",
        [
            pytest.param(SESSION_TIME_OFFSET, id="expired"),
            pytest.param(timedelta(0), id="expiring_now"),
        ],
    )
    async def test_refresh_session_expired_session_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
        elapsed_since_expiration: timedelta,
    ):
        active_user_session.expires_at = session_now - elapsed_since_expiration
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(refresh_token)

        assert logs == [
            {
                "event": "refresh_token_rejected_session_expired",
                "session_id": str(active_user_session.id),
                "log_level": "info",
            }
        ]
        assert active_user_session.revoked_at is None
        assert active_user_session.revoked_reason is None
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "rotation_age",
        [
            pytest.param(timedelta(seconds=1), id="within_grace"),
            pytest.param(
                timedelta(seconds=settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS),
                id="at_grace_boundary",
            ),
        ],
    )
    async def test_refresh_session_previous_token_in_grace_returns_current_successor(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
        rotation_age: timedelta,
    ):
        current_secret = derive_refresh_secret(
            active_user_session.id, active_user_session.refresh_generation
        )
        current_hash = hash_refresh_secret(current_secret)
        previous_hash = hash_refresh_secret(refresh_secret)
        rotated_at = session_now - rotation_age
        active_user_session.refresh_token_hash = current_hash
        active_user_session.previous_refresh_token_hash = previous_hash
        active_user_session.rotated_at = rotated_at
        original_generation = active_user_session.refresh_generation
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            result = await user_service.refresh_session(refresh_token)

        parsed_token = parse_refresh_token(result.refresh_token)
        assert parsed_token is not None
        session_id, replayed_secret, signature = parsed_token
        assert verify_refresh_token_signature(session_id, replayed_secret, signature)
        assert session_id == active_user_session.id
        assert replayed_secret == current_secret
        assert active_user_session.refresh_token_hash == current_hash
        assert active_user_session.previous_refresh_token_hash == previous_hash
        assert active_user_session.refresh_generation == original_generation
        assert active_user_session.rotated_at == rotated_at
        assert active_user_session.revoked_at is None
        assert active_user_session.revoked_reason is None
        assert active_user_session.last_used_at == session_now
        assert active_user_session.expires_at == session_now + timedelta(
            days=settings.SESSION_IDLE_DAYS
        )
        assert verify_token(result.access_token)["sid"] == str(session_id)
        assert logs == [
            {
                "event": "user_session_refresh_success",
                "session_id": str(session_id),
                "match": "previous_in_grace",
                "log_level": "info",
            }
        ]
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(session_id)
        user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
        unit_of_work_mock.commit.assert_awaited_once()

    async def test_refresh_session_previous_token_with_random_secret_raises_invalid_token(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
    ):
        active_user_session.refresh_token_hash = hash_refresh_secret(RANDOM_CURRENT_SECRET)
        active_user_session.previous_refresh_token_hash = hash_refresh_secret(refresh_secret)
        active_user_session.rotated_at = session_now
        untouched_fields = {name: getattr(active_user_session, name) for name in SESSION_FIELDS}
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(refresh_token)

        assert_model_fields(active_user_session, **untouched_fields)
        assert logs == [
            {
                "event": "refresh_replay_unavailable",
                "session_id": str(active_user_session.id),
                "log_level": "warning",
            }
        ]
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "make_rotation_state",
        [
            pytest.param(keep_unrotated, id="never_rotated"),
            pytest.param(set_unrelated_previous, id="unrelated_previous"),
            pytest.param(expire_rotation_grace, id="grace_expired"),
            pytest.param(set_previous_without_rotated_at, id="missing_rotated_at"),
        ],
    )
    async def test_refresh_session_reused_token_commits_revocation_before_raising(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        session_now: datetime,
        make_rotation_state: Callable[[UserSession, datetime, str], None],
    ):
        wrong_secret = "wrong-refresh-secret"
        refresh_token = create_refresh_token(active_user_session.id, wrong_secret)
        make_rotation_state(active_user_session, session_now, wrong_secret)
        original_hash = active_user_session.refresh_token_hash
        original_generation = active_user_session.refresh_generation
        original_last_used_at = active_user_session.last_used_at
        original_expires_at = active_user_session.expires_at
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session

        def commit_revocation():
            user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
            assert active_user_session.revoked_at == session_now
            assert active_user_session.revoked_reason == SessionRevocationReason.REUSE_DETECTED

        unit_of_work_mock.commit.side_effect = commit_revocation

        with capture_logs() as logs:
            with pytest.raises(AuthenticationException, match="Invalid or expired token"):
                await user_service.refresh_session(refresh_token)

        assert logs == [
            {
                "event": "refresh_token_reuse_detected",
                "session_id": str(active_user_session.id),
                "user_id": active_user_session.user_id,
                "log_level": "warning",
            }
        ]

        assert active_user_session.refresh_token_hash == original_hash
        assert active_user_session.refresh_generation == original_generation
        assert active_user_session.last_used_at == original_last_used_at
        assert active_user_session.expires_at == original_expires_at
        assert active_user_session.revoked_at == session_now
        assert active_user_session.revoked_reason == SessionRevocationReason.REUSE_DETECTED
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(active_user_session.id)
        unit_of_work_mock.commit.assert_awaited_once()


class TestLogout:
    async def test_logout_current_token_revokes_session(
        self,
        mocker: MockerFixture,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
    ):
        events = []

        async def acquire_session_lock(session_id: uuid.UUID):
            events.append("lock")
            return active_user_session

        def read_clock():
            events.append("clock")
            return session_now

        user_session_repo_mock.get_by_id_for_update.side_effect = acquire_session_lock
        mocker.patch("app.services.user_service.utc_now", side_effect=read_clock)
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        result = await user_service.logout(refresh_token)

        assert events == ["lock", "clock"]
        assert result is None
        assert active_user_session.revoked_at == session_now
        assert active_user_session.revoked_reason == SessionRevocationReason.LOGOUT
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(active_user_session.id)
        user_session_repo_mock.get_active_with_user.assert_not_awaited()
        user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
        unit_of_work_mock.commit.assert_awaited_once()

    @pytest.mark.parametrize(
        "token",
        [
            pytest.param("", id="empty"),
            pytest.param("malformed-token", id="malformed"),
            pytest.param("invalid-uuid.secret.signature", id="invalid_uuid"),
        ],
    )
    async def test_logout_malformed_token_skips_revocation(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        token: str,
    ):
        with capture_logs() as logs:
            result = await user_service.logout(token)

        assert result is None
        assert logs == [{"event": "refresh_token_rejected_malformed", "log_level": "warning"}]
        user_session_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "signature",
        [
            pytest.param("forged-signature", id="ascii"),
            pytest.param("підроблений-підпис", id="non_ascii"),
        ],
    )
    async def test_logout_invalid_signature_skips_revocation(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        signature: str,
    ):
        forged_token = forge_refresh_token(active_user_session.id, refresh_secret, signature)
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session

        with capture_logs() as logs:
            result = await user_service.logout(forged_token)

        assert result is None
        assert logs == [
            {
                "event": "refresh_token_rejected_invalid_signature",
                "session_id": str(active_user_session.id),
                "log_level": "warning",
            }
        ]
        assert active_user_session.revoked_at is None
        assert active_user_session.revoked_reason is None
        user_session_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_logout_unknown_session_skips_revocation(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
    ):
        wrong_secret = "wrong-refresh-secret"
        refresh_token = create_refresh_token(active_user_session.id, wrong_secret)
        user_session_repo_mock.get_by_id_for_update.return_value = None

        with capture_logs() as logs:
            result = await user_service.logout(refresh_token)

        assert result is None
        assert logs == [
            {
                "event": "refresh_token_rejected_session_not_found",
                "session_id": str(active_user_session.id),
                "log_level": "warning",
            }
        ]
        user_session_repo_mock.update.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_logout_wrong_secret_revokes_session_as_reuse(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        session_now: datetime,
    ):
        wrong_secret = "wrong-refresh-secret"
        refresh_token = create_refresh_token(active_user_session.id, wrong_secret)
        original_hash = active_user_session.refresh_token_hash
        original_generation = active_user_session.refresh_generation
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session

        def commit_revocation():
            user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
            assert active_user_session.revoked_at == session_now
            assert active_user_session.revoked_reason == SessionRevocationReason.REUSE_DETECTED

        unit_of_work_mock.commit.side_effect = commit_revocation

        with capture_logs() as logs:
            result = await user_service.logout(refresh_token)

        assert result is None
        assert active_user_session.refresh_token_hash == original_hash
        assert active_user_session.refresh_generation == original_generation
        assert active_user_session.revoked_at == session_now
        assert active_user_session.revoked_reason == SessionRevocationReason.REUSE_DETECTED
        assert logs == [
            {
                "event": "logout_token_reuse_detected",
                "session_id": str(active_user_session.id),
                "user_id": active_user_session.user_id,
                "log_level": "warning",
            }
        ]
        unit_of_work_mock.commit.assert_awaited_once()

    @pytest.mark.parametrize(
        "rotation_age",
        [
            pytest.param(timedelta(seconds=1), id="within_grace"),
            pytest.param(
                timedelta(seconds=settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS),
                id="at_grace_boundary",
            ),
        ],
    )
    async def test_logout_previous_token_in_grace_revokes_session(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
        rotation_age: timedelta,
    ):
        current_hash = hash_refresh_secret(RANDOM_CURRENT_SECRET)
        previous_hash = hash_refresh_secret(refresh_secret)
        rotated_at = session_now - rotation_age
        active_user_session.refresh_token_hash = current_hash
        active_user_session.previous_refresh_token_hash = previous_hash
        active_user_session.rotated_at = rotated_at
        original_generation = active_user_session.refresh_generation
        original_last_used_at = active_user_session.last_used_at
        original_expires_at = active_user_session.expires_at
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            result = await user_service.logout(refresh_token)

        assert result is None
        assert_model_fields(
            active_user_session,
            refresh_token_hash=current_hash,
            previous_refresh_token_hash=previous_hash,
            refresh_generation=original_generation,
            rotated_at=rotated_at,
            last_used_at=original_last_used_at,
            expires_at=original_expires_at,
            revoked_at=session_now,
            revoked_reason=SessionRevocationReason.LOGOUT,
        )
        assert logs == [
            {
                "event": "user_logout_success",
                "session_id": str(active_user_session.id),
                "match": "previous_in_grace",
                "log_level": "info",
            }
        ]
        user_session_repo_mock.get_by_id_for_update.assert_awaited_once_with(active_user_session.id)
        user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
        unit_of_work_mock.commit.assert_awaited_once()

    async def test_logout_previous_token_outside_grace_revokes_session_as_reuse(
        self,
        user_service: UserService,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        active_user_session: UserSession,
        refresh_secret: str,
        session_now: datetime,
    ):
        grace_interval = timedelta(seconds=settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS)
        one_microsecond = timedelta(microseconds=1)
        current_hash = hash_refresh_secret(RANDOM_CURRENT_SECRET)
        previous_hash = hash_refresh_secret(refresh_secret)
        rotated_at = session_now - grace_interval - one_microsecond
        active_user_session.refresh_token_hash = current_hash
        active_user_session.previous_refresh_token_hash = previous_hash
        active_user_session.rotated_at = rotated_at
        user_session_repo_mock.get_by_id_for_update.return_value = active_user_session
        refresh_token = create_refresh_token(active_user_session.id, refresh_secret)

        with capture_logs() as logs:
            result = await user_service.logout(refresh_token)

        assert result is None
        assert_model_fields(
            active_user_session,
            refresh_token_hash=current_hash,
            previous_refresh_token_hash=previous_hash,
            rotated_at=rotated_at,
            revoked_at=session_now,
            revoked_reason=SessionRevocationReason.REUSE_DETECTED,
        )
        assert logs == [
            {
                "event": "logout_token_reuse_detected",
                "session_id": str(active_user_session.id),
                "user_id": active_user_session.user_id,
                "log_level": "warning",
            }
        ]
        user_session_repo_mock.update.assert_awaited_once_with(active_user_session)
        unit_of_work_mock.commit.assert_awaited_once()


class TestUpdateUsername:
    @pytest.fixture
    def data(
        self,
    ):
        return UsernameUpdate(new_username="test_user")

    async def test_update_username_returns_updated_user(
        self,
        user_service: UserService,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UsernameUpdate,
    ):
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_username.return_value = None

        user_repo_mock.update.side_effect = as_persisted

        result = await user_service.update_username(data, existing_user.id)

        call_args = user_repo_mock.update.call_args[0][0]

        assert result == UserResponse.model_validate(call_args)

        assert_model_fields(
            call_args,
            email=existing_user.email,
            username=data.new_username,
        )

        user_repo_mock.get_by_id.assert_called_once_with(existing_user.id)

        user_repo_mock.get_by_username.assert_called_once_with(data.new_username)

        user_repo_mock.update.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()

    async def test_update_username_taken_username_raises_already_exists(
        self,
        user_service: UserService,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UsernameUpdate,
    ):
        user_repo_mock.get_by_id.return_value = existing_user

        duplicate_user = make_user(
            id=existing_user.id + 1,
            email="other@test.com",
            username=data.new_username,
            hashed_password="hashed_password",
        )
        user_repo_mock.get_by_username.return_value = duplicate_user

        with pytest.raises(ValueExistsException, match="Username is already taken"):
            await user_service.update_username(data, existing_user.id)

        user_repo_mock.update.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_update_username_own_username_returns_user(
        self,
        user_service: UserService,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UsernameUpdate,
    ):
        data.new_username = existing_user.username
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_username.return_value = existing_user
        user_repo_mock.update.return_value = existing_user

        result = await user_service.update_username(data, existing_user.id)

        assert result == UserResponse.model_validate(existing_user)

        call_args = user_repo_mock.update.call_args[0][0]
        assert_model_fields(
            call_args,
            email=existing_user.email,
            username=data.new_username,
        )

        user_repo_mock.update.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()


class TestUpdatePassword:
    @pytest.fixture
    def data(self, plain_existing_user_password: str):
        return PasswordUpdate(
            current_password=plain_existing_user_password,
            new_password="UpdatedPassword1234!",
        )

    @pytest.mark.parametrize(
        "operation",
        [pytest.param("verify", id="verify"), pytest.param("hash", id="hash")],
    )
    async def test_update_password_full_hash_queue_raises_queue_full(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
        operation: str,
    ):
        pending_count = 22
        error = PasswordHashQueueFullError(pending_count)
        original_hash = existing_user.hashed_password
        user_repo_mock.get_by_id.return_value = existing_user
        password_hasher_mock.verify.return_value = True
        getattr(password_hasher_mock, operation).side_effect = error

        with pytest.raises(PasswordHashQueueFullError) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert exc_info.value is error
        assert existing_user.hashed_password == original_hash
        user_repo_mock.get_by_id_for_update.assert_not_awaited()
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.revoke_active.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_update_password_unknown_user_raises_user_no_longer_exists(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        user_repo_mock.get_by_id.return_value = None
        mock_password = password_hasher_mock.verify
        mock_hash = password_hasher_mock.hash

        with pytest.raises(
            AuthenticationException, match=f"^{re.escape(USER_NO_LONGER_EXISTS_MESSAGE)}$"
        ) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        user_repo_mock.get_by_id.assert_awaited_once_with(existing_user.id)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()
        mock_password.assert_not_awaited()
        mock_hash.assert_not_awaited()
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.revoke_active.assert_not_awaited()
        unit_of_work_mock.commit.assert_not_awaited()

    @pytest.mark.parametrize(
        "revoked_count",
        [pytest.param(0, id="none_revoked"), pytest.param(2, id="some_revoked")],
    )
    async def test_update_password_updates_hash_and_revokes_sessions(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        session_now: datetime,
        data: PasswordUpdate,
        revoked_count: int,
    ):
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user
        user_session_repo_mock.revoke_active.return_value = revoked_count
        expected_commit_count = 2
        original_hashed_password = existing_user.hashed_password
        original_password_changed_at = existing_user.password_changed_at
        original_password_version = existing_user.password_version
        hashed_password = "hashed"

        mock_password = password_hasher_mock.verify
        password_hasher_mock.verify.return_value = True

        mock_hash = password_hasher_mock.hash
        password_hasher_mock.hash.return_value = hashed_password

        async def commit_password_and_revocation():
            # The first commit only ends the read transaction, before the lock is taken
            if user_repo_mock.get_by_id_for_update.await_count == 0:
                return

            user_repo_mock.update.assert_awaited_once_with(existing_user)
            user_session_repo_mock.revoke_active.assert_awaited_once_with(
                existing_user.id,
                now=session_now,
                reason=SessionRevocationReason.PASSWORD_CHANGED,
            )
            assert existing_user.hashed_password == hashed_password
            assert existing_user.password_changed_at == session_now
            assert existing_user.password_version == original_password_version + 1
            assert logs == []

        unit_of_work_mock.commit.side_effect = commit_password_and_revocation

        with capture_logs() as logs:
            result = await user_service.update_password(data, existing_user.id)

        assert result is None

        user_repo_mock.get_by_id.assert_awaited_once_with(existing_user.id)
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)

        call_args = user_repo_mock.update.call_args[0][0]
        assert_model_fields(
            call_args,
            email=existing_user.email,
            username=existing_user.username,
            hashed_password=hashed_password,
        )

        mock_password.assert_awaited_once_with(data.current_password, original_hashed_password)

        mock_hash.assert_awaited_once_with(data.new_password)

        assert original_password_changed_at < existing_user.password_changed_at
        assert existing_user.password_version == original_password_version + 1

        user_repo_mock.update.assert_called_once()

        assert unit_of_work_mock.commit.await_count == expected_commit_count
        assert logs == [
            {
                "event": "password_update_success",
                "user_id": existing_user.id,
                "revoked_count": revoked_count,
                "log_level": "info",
            }
        ]

    async def test_update_password_wrong_current_password_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        data.current_password = "wrong_password"

        user_repo_mock.get_by_id.return_value = existing_user

        mock_password = password_hasher_mock.verify
        password_hasher_mock.verify.return_value = False

        with pytest.raises(
            AuthenticationException, match=f"^{re.escape(CURRENT_PASSWORD_INCORRECT_MESSAGE)}$"
        ):
            await user_service.update_password(data, existing_user.id)

        user_repo_mock.get_by_id.assert_awaited_once_with(existing_user.id)
        user_repo_mock.get_by_id_for_update.assert_not_awaited()
        mock_password.assert_awaited_once_with(data.current_password, existing_user.hashed_password)

        user_repo_mock.update.assert_not_called()
        user_session_repo_mock.revoke_active.assert_not_awaited()

        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_update_password_commits_before_verifying_password(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        user_repo_mock.get_by_id.return_value = existing_user
        mock_password = password_hasher_mock.verify

        async def verify_password(*args) -> bool:
            user_repo_mock.get_by_id.assert_awaited_once_with(existing_user.id)
            unit_of_work_mock.commit.assert_awaited_once_with()
            user_repo_mock.get_by_id_for_update.assert_not_awaited()
            return False

        mock_password.side_effect = verify_password

        with pytest.raises(
            AuthenticationException, match=f"^{re.escape(CURRENT_PASSWORD_INCORRECT_MESSAGE)}$"
        ):
            await user_service.update_password(data, existing_user.id)

        mock_password.assert_awaited_once_with(data.current_password, existing_user.hashed_password)
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_update_password_hashes_before_locking(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        existing_user: User,
        data: PasswordUpdate,
    ):
        hashed_password = "hashed"
        revoked_count = 0
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user
        user_session_repo_mock.revoke_active.return_value = revoked_count
        password_hasher_mock.verify.return_value = True

        async def hash_password(*args) -> str:
            user_repo_mock.get_by_id_for_update.assert_not_awaited()
            return hashed_password

        password_hasher_mock.hash.side_effect = hash_password

        await user_service.update_password(data, existing_user.id)

        password_hasher_mock.hash.assert_awaited_once_with(data.new_password)
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        assert existing_user.hashed_password == hashed_password

    async def test_update_password_password_changed_after_verification_raises_invalid_credentials(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        verified_hashed_password = existing_user.hashed_password
        verified_password_version = existing_user.password_version
        changed_hashed_password = "changed-hashed-password"
        changed_password_version = verified_password_version + 1

        password_hasher_mock.verify.return_value = True

        def lock_user_with_changed_password(user_id: int) -> User:
            # Mimic populate_existing: the locked re-read overwrites the same object.
            existing_user.hashed_password = changed_hashed_password
            existing_user.password_version = changed_password_version
            return existing_user

        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_id_for_update.side_effect = lock_user_with_changed_password

        with capture_logs() as logs:
            with pytest.raises(
                AuthenticationException, match=f"^{re.escape(CURRENT_PASSWORD_INCORRECT_MESSAGE)}$"
            ) as exc_info:
                await user_service.update_password(data, existing_user.id)

        assert exc_info.value.code == ErrorCode.INVALID_CREDENTIALS
        password_hasher_mock.verify.assert_awaited_once_with(
            data.current_password, verified_hashed_password
        )
        assert existing_user.hashed_password == changed_hashed_password
        assert existing_user.password_version == changed_password_version
        assert logs == [
            {
                "event": "password_update_rejected_password_changed",
                "user_id": existing_user.id,
                "log_level": "warning",
            }
        ]

        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.revoke_active.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_update_password_user_deleted_after_verification_raises_user_no_longer_exists(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        password_hasher_mock.verify.return_value = True
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = None

        with pytest.raises(
            AuthenticationException, match=f"^{re.escape(USER_NO_LONGER_EXISTS_MESSAGE)}$"
        ) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        user_repo_mock.update.assert_not_awaited()
        user_session_repo_mock.revoke_active.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_update_password_revocation_failure_skips_commit(
        self,
        user_service: UserService,
        password_hasher_mock: Argon2Hasher,
        user_repo_mock: UserRepository,
        user_session_repo_mock: UserSessionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: PasswordUpdate,
    ):
        user_repo_mock.get_by_id.return_value = existing_user
        user_repo_mock.get_by_id_for_update.return_value = existing_user
        password_hasher_mock.verify.return_value = True
        password_hasher_mock.hash.return_value = "new-hashed-password"
        revocation_error = RuntimeError("Session revocation failed")
        user_session_repo_mock.revoke_active.side_effect = revocation_error

        with pytest.raises(RuntimeError) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert exc_info.value is revocation_error
        user_repo_mock.get_by_id.assert_awaited_once_with(existing_user.id)
        user_repo_mock.get_by_id_for_update.assert_awaited_once_with(existing_user.id)
        user_session_repo_mock.revoke_active.assert_awaited_once()
        unit_of_work_mock.commit.assert_awaited_once_with()
