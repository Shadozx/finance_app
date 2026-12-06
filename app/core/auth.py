"""The sessionwarden setup of the app: its config, its password hasher and the service per request.

Not re-exported from app.core: it imports the models, which import app.core themselves.
"""

from datetime import timedelta
from typing import TypeAlias

from sessionwarden import MIN_PASSWORD_LENGTH_FLOOR, Argon2Hasher, AuthConfig, AuthService
from sessionwarden.sqlalchemy import build_auth_service
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import settings
from app.models import User, UserSession

# No mandatory character classes; the floor the library allows
MIN_PASSWORD_LENGTH = MIN_PASSWORD_LENGTH_FLOOR

auth_config = AuthConfig(
    secret_key=settings.SECRET_KEY,
    refresh_hmac_key=settings.REFRESH_HMAC_KEY,
    refresh_secret_key=settings.REFRESH_SECRET_KEY,
    email_fingerprint_key=settings.EMAIL_FINGERPRINT_KEY,
    issuer=settings.JWT_ISSUER,
    audience=settings.JWT_AUDIENCE,
    jwt_algorithm=settings.ALGORITHM,
    access_token_ttl=timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    session_idle_ttl=timedelta(days=settings.SESSION_IDLE_DAYS),
    session_max_ttl=timedelta(days=settings.SESSION_MAX_DAYS),
    refresh_reuse_grace=timedelta(seconds=settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS),
    min_password_length=MIN_PASSWORD_LENGTH,
)

# The Argon2 parameters are the library defaults, the same ones the stored hashes were made with
password_hasher = Argon2Hasher(
    concurrency=settings.PASSWORD_HASH_CONCURRENCY,
    max_queue=settings.PASSWORD_HASH_MAX_QUEUE,
)


# Users are keyed by their integer id
AppAuthService: TypeAlias = AuthService[User, UserSession, int]


def build_auth(session: AsyncSession) -> AppAuthService:
    """The auth service of one request, working in that request's database session."""

    return build_auth_service(
        session,
        user_model=User,
        session_model=UserSession,
        config=auth_config,
        password_hasher=password_hasher,
        # Looked up on every call, so tests that patch app.core.auth.utc_now move the clock
        clock=lambda: utc_now(),
    )
