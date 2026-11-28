import structlog
from sessionwarden import (
    CurrentPasswordIncorrect,
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidToken,
    PasswordInvalidCharacters,
    TokenPair,
    UserNotFound,
)

from app.core import UnitOfWork
from app.core.auth import AppAuthService
from app.core.error_codes import ErrorCode
from app.core.exceptions import (
    AuthenticationException,
    ValidationException,
    ValueExistsException,
)
from app.models import Category, User
from app.repositories import CategoryRepository, UserRepository
from app.schemas import (
    PasswordUpdate,
    TokenResponse,
    UserCreate,
    UserLogin,
    UsernameUpdate,
    UserResponse,
)
from app.services import validators
from app.services.default_categories import DEFAULT_CATEGORIES

logger = structlog.get_logger()

INVALID_CREDENTIALS_MESSAGE = "Invalid email or password"
CURRENT_PASSWORD_INCORRECT_MESSAGE = "Current password is incorrect"
INVALID_TOKEN_MESSAGE = "Invalid or expired token"
PASSWORD_INVALID_CHARACTERS_MESSAGE = "Password contains characters that are not allowed"


def _to_token_response(tokens: TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


class UserService:
    def __init__(
        self,
        user_repository: UserRepository,
        unit_of_work: UnitOfWork,
        category_repository: CategoryRepository,
        *,
        auth_service: AppAuthService,
    ):
        self.user_repository = user_repository
        self.unit_of_work = unit_of_work
        self.category_repository = category_repository
        self.auth_service = auth_service

    async def register_user(self, user: UserCreate) -> UserResponse:
        try:
            await self.auth_service.ensure_email_available(user.email)
        except EmailAlreadyRegistered as err:
            raise ValueExistsException(
                "User with this email already exists", loc=("email",)
            ) from err

        if await self.user_repository.get_by_username(user.username):
            raise ValueExistsException("User with this username already exists", loc=("username",))

        # Release the read transaction's connection before waiting for Argon2.
        await self.unit_of_work.commit()

        try:
            hashed_password = await self.auth_service.hash_new_password(user.password)
        except PasswordInvalidCharacters as err:
            raise ValidationException(
                PASSWORD_INVALID_CHARACTERS_MESSAGE, loc=("password",)
            ) from err

        new_user = User(
            username=user.username,
            email=user.email,
            hashed_password=hashed_password,
        )

        created_user = await self.user_repository.add(new_user)

        default_categories = [
            Category(name=name, type=category_type, user_id=created_user.id)
            for name, category_type in DEFAULT_CATEGORIES
        ]
        await self.category_repository.add_all(default_categories)

        await self.unit_of_work.commit()

        logger.info("user_register_success", user_id=created_user.id)

        return UserResponse.model_validate(created_user)

    async def authenticate(self, user: UserLogin, *, user_agent: str | None) -> TokenResponse:
        try:
            tokens = await self.auth_service.authenticate(
                user.email, user.password, user_agent=user_agent
            )
        except InvalidCredentials as err:
            raise AuthenticationException(
                INVALID_CREDENTIALS_MESSAGE, code=ErrorCode.INVALID_CREDENTIALS
            ) from err

        return _to_token_response(tokens)

    async def refresh_session(self, refresh_token: str) -> TokenResponse:
        try:
            tokens = await self.auth_service.refresh(refresh_token)
        except InvalidToken as err:
            raise AuthenticationException(INVALID_TOKEN_MESSAGE) from err

        return _to_token_response(tokens)

    async def logout(self, refresh_token: str) -> None:
        await self.auth_service.logout(refresh_token)

    async def update_username(self, data: UsernameUpdate, user_id: int) -> UserResponse:
        existing_user = await validators.validate_user(self.user_repository, user_id)

        duplicate_username_user = await self.user_repository.get_by_username(data.new_username)

        if duplicate_username_user and duplicate_username_user.id != user_id:
            logger.info("username_update_failed", user_id=user_id, new_username=data.new_username)

            raise ValueExistsException("Username is already taken", loc=("new_username",))

        existing_user.username = data.new_username
        updated_user = await self.user_repository.update(existing_user)

        await self.unit_of_work.commit()

        logger.info(
            "username_update_success", user_id=updated_user.id, new_username=data.new_username
        )

        return UserResponse.model_validate(updated_user)

    async def update_password(self, data: PasswordUpdate, user_id: int) -> None:
        try:
            await self.auth_service.change_password(
                user_id, current_password=data.current_password, new_password=data.new_password
            )
        except PasswordInvalidCharacters as err:
            raise ValidationException(
                PASSWORD_INVALID_CHARACTERS_MESSAGE, loc=("new_password",)
            ) from err
        except CurrentPasswordIncorrect as err:
            raise AuthenticationException(
                CURRENT_PASSWORD_INCORRECT_MESSAGE,
                code=ErrorCode.INVALID_CREDENTIALS,
                loc=("current_password",),
            ) from err
        except UserNotFound as err:
            raise AuthenticationException(validators.USER_NO_LONGER_EXISTS_MESSAGE) from err
