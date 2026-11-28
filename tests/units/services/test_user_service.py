import pytest
from sessionwarden import (
    AuthService,
    AuthServiceBusy,
    CurrentPasswordIncorrect,
    EmailAlreadyRegistered,
    PasswordInvalidCharacters,
    UserNotFound,
)

from app.core import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    AuthenticationException,
    ValidationException,
    ValueExistsException,
)
from app.models import User
from app.repositories import CategoryRepository, UserRepository
from app.schemas import PasswordUpdate, UserCreate, UsernameUpdate, UserResponse
from app.services import UserService
from app.services.default_categories import DEFAULT_CATEGORIES
from app.services.user_service import (
    CURRENT_PASSWORD_INCORRECT_MESSAGE,
    PASSWORD_INVALID_CHARACTERS_MESSAGE,
)
from app.services.validators import USER_NO_LONGER_EXISTS_MESSAGE
from tests.units.services.helpers import (
    as_persisted,
    as_persisted_all,
    assert_model_fields,
    make_user,
)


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
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        hashed_password = "hashed"
        expected_commit_count = 2

        auth_service_mock.hash_new_password.return_value = hashed_password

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

        auth_service_mock.ensure_email_available.assert_awaited_once_with(data.email)

        user_repo_mock.get_by_username.assert_called_once_with(data.username)

        auth_service_mock.hash_new_password.assert_awaited_once_with(data.password)

        user_repo_mock.add.assert_called_once()

        category_repo_mock.add_all.assert_awaited_once()

        assert unit_of_work_mock.commit.await_count == expected_commit_count

    async def test_register_commits_before_hashing_password(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        hashed_password = "hashed"
        expected_commit_count = 2
        user_repo_mock.get_by_username.return_value = None
        user_repo_mock.add.side_effect = as_persisted
        category_repo_mock.add_all.side_effect = as_persisted_all

        async def hash_password(password: str) -> str:
            auth_service_mock.ensure_email_available.assert_awaited_once_with(data.email)
            user_repo_mock.get_by_username.assert_awaited_once_with(data.username)
            unit_of_work_mock.commit.assert_awaited_once_with()
            user_repo_mock.add.assert_not_awaited()
            category_repo_mock.add_all.assert_not_awaited()
            return hashed_password

        auth_service_mock.hash_new_password.side_effect = hash_password

        result = await user_service.register_user(data)

        created_user = user_repo_mock.add.call_args[0][0]
        assert result == UserResponse.model_validate(created_user)
        assert created_user.hashed_password == hashed_password
        auth_service_mock.hash_new_password.assert_awaited_once_with(data.password)
        assert unit_of_work_mock.commit.await_count == expected_commit_count

    async def test_register_full_hash_queue_raises_auth_service_busy(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        pending_count = 22
        error = AuthServiceBusy(pending_count)
        auth_service_mock.hash_new_password.side_effect = error
        user_repo_mock.get_by_username.return_value = None

        with pytest.raises(AuthServiceBusy) as exc_info:
            await user_service.register_user(data)

        assert exc_info.value is error
        auth_service_mock.hash_new_password.assert_awaited_once_with(data.password)
        user_repo_mock.add.assert_not_awaited()
        category_repo_mock.add_all.assert_not_awaited()
        unit_of_work_mock.commit.assert_awaited_once_with()

    async def test_register_password_with_invalid_characters_raises_validation_exception(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        data: UserCreate,
    ):
        auth_service_mock.hash_new_password.side_effect = PasswordInvalidCharacters()
        user_repo_mock.get_by_username.return_value = None

        with pytest.raises(
            ValidationException, match=PASSWORD_INVALID_CHARACTERS_MESSAGE
        ) as exc_info:
            await user_service.register_user(data)

        assert [error.loc for error in exc_info.value.errors] == [("password",)]
        user_repo_mock.add.assert_not_awaited()
        category_repo_mock.add_all.assert_not_awaited()

    async def test_register_existing_email_raises_already_exists(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        data: UserCreate,
    ):
        auth_service_mock.ensure_email_available.side_effect = EmailAlreadyRegistered()

        with pytest.raises(ValueExistsException, match="User with this email already exists"):
            await user_service.register_user(data)

        auth_service_mock.ensure_email_available.assert_awaited_once_with(data.email)

        auth_service_mock.hash_new_password.assert_not_awaited()

        user_repo_mock.add.assert_not_called()

        category_repo_mock.add_all.assert_not_awaited()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_register_existing_username_raises_already_exists(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        user_repo_mock: UserRepository,
        category_repo_mock: CategoryRepository,
        unit_of_work_mock: UnitOfWork,
        existing_user: User,
        data: UserCreate,
    ):
        user_repo_mock.get_by_username.return_value = existing_user

        with pytest.raises(ValueExistsException, match="User with this username already exists"):
            await user_service.register_user(data)

        user_repo_mock.get_by_username.assert_called_once_with(data.username)

        auth_service_mock.hash_new_password.assert_not_awaited()

        user_repo_mock.add.assert_not_called()

        category_repo_mock.add_all.assert_not_awaited()

        unit_of_work_mock.commit.assert_not_awaited()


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
            current_password=plain_existing_user_password, new_password="NewPassword123456"
        )

    async def test_update_password_valid_passwords_changes_password(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        existing_user: User,
        data: PasswordUpdate,
    ):
        await user_service.update_password(data, existing_user.id)

        auth_service_mock.change_password.assert_awaited_once_with(
            existing_user.id,
            current_password=data.current_password,
            new_password=data.new_password,
        )

    async def test_update_password_new_password_with_invalid_characters_raises_validation_exception(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        existing_user: User,
        data: PasswordUpdate,
    ):
        auth_service_mock.change_password.side_effect = PasswordInvalidCharacters()

        with pytest.raises(
            ValidationException, match=PASSWORD_INVALID_CHARACTERS_MESSAGE
        ) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert [error.loc for error in exc_info.value.errors] == [("new_password",)]

    async def test_update_password_wrong_current_password_raises_invalid_credentials(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        existing_user: User,
        data: PasswordUpdate,
    ):
        auth_service_mock.change_password.side_effect = CurrentPasswordIncorrect()

        with pytest.raises(
            AuthenticationException, match=CURRENT_PASSWORD_INCORRECT_MESSAGE
        ) as exc_info:
            await user_service.update_password(data, existing_user.id)

        assert exc_info.value.code == ErrorCode.INVALID_CREDENTIALS
        assert [error.loc for error in exc_info.value.errors] == [("current_password",)]

    async def test_update_password_unknown_user_raises_user_no_longer_exists(
        self,
        user_service: UserService,
        auth_service_mock: AuthService,
        existing_user: User,
        data: PasswordUpdate,
    ):
        auth_service_mock.change_password.side_effect = UserNotFound()

        with pytest.raises(AuthenticationException, match=USER_NO_LONGER_EXISTS_MESSAGE):
            await user_service.update_password(data, existing_user.id)
