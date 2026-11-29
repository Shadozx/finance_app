"""Standard-library copies of the access and refresh token formats, for tests.

The tests build and read tokens with these instead of sessionwarden's own code, so they stay an
independent reference: a change to the format in the library fails them rather than moving
along with it. The names and signatures are those of the app's former token module.
"""

import base64
import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple
from uuid import UUID

from app.core.config import settings
from tests.jwt_helpers import encode_test_jwt, read_jwt_claims, read_jwt_header, sign_jwt

REFRESH_TOKEN_PART_COUNT = 3


class ParsedRefreshToken(NamedTuple):
    session_id: UUID
    secret: str
    signature: str


def derive_refresh_secret(session_id: UUID, generation: int) -> str:
    message = f"refresh-secret:{session_id}:{generation}"
    digest = hmac.new(settings.REFRESH_SECRET_KEY.encode(), message.encode(), hashlib.sha256)

    return base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode()


def hash_refresh_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _sign_refresh_token(session_id: UUID, secret: str) -> str:
    message = f"refresh-token:{session_id}.{secret}"

    return hmac.new(
        settings.REFRESH_HMAC_KEY.encode(), message.encode(), hashlib.sha256
    ).hexdigest()


def create_refresh_token(session_id: UUID, secret: str) -> str:
    return f"{session_id}.{secret}.{_sign_refresh_token(session_id, secret)}"


def parse_refresh_token(token: str) -> ParsedRefreshToken | None:
    parts = token.split(".")
    if len(parts) != REFRESH_TOKEN_PART_COUNT or not all(parts):
        return None

    session_id, secret, signature = parts
    try:
        return ParsedRefreshToken(UUID(session_id), secret, signature)
    except ValueError:
        return None


def verify_refresh_token_signature(session_id: UUID, secret: str, signature: str) -> bool:
    return hmac.compare_digest(_sign_refresh_token(session_id, secret), signature)


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """A token with the server claims added to the given ones, as the server issues them."""

    now = datetime.now(UTC)
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    claims = {
        **data,
        "exp": (now + lifetime).timestamp(),
        "iat": now.timestamp(),
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
    }

    return encode_test_jwt(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def verify_token(token: str) -> dict[str, Any]:
    """The claims of a token the server signed and that is still valid; ValueError otherwise."""

    try:
        header = read_jwt_header(token)
        claims = read_jwt_claims(token)
        signing_input, signature = token.rsplit(".", 1)
    # A token with too few segments fails the index, one with bad base64 or JSON a ValueError
    except (ValueError, IndexError) as err:
        raise ValueError("Invalid token") from err

    expected_signature = sign_jwt(signing_input, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    if header.get("alg") != settings.ALGORITHM or not hmac.compare_digest(
        expected_signature, signature
    ):
        raise ValueError("Invalid token")

    if claims.get("iss") != settings.JWT_ISSUER or claims.get("aud") != settings.JWT_AUDIENCE:
        raise ValueError("Invalid token")

    expires_at = claims.get("exp")
    if not isinstance(expires_at, int | float) or expires_at <= datetime.now(UTC).timestamp():
        raise ValueError("Invalid token")

    return claims
