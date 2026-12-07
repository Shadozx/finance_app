from fastapi import status
from httpx import AsyncClient

from tests.integration.endpoints.helpers import assert_security_headers, category_payload
from tests.integration.endpoints.types import AuthenticatedUser

API_HEALTH = "/api/v1/health"
API_CATEGORIES = "/api/v1/categories"

# CORS_ORIGINS is empty in tests, so this origin is not allowed
UNLISTED_ORIGIN = "http://frontend.test"
PREFLIGHT_REQUEST_METHOD = "POST"
# What CORSMiddleware answers to a preflight from an origin that is not allowed. Without
# CORSMiddleware the OPTIONS request reaches the router and gets a 405 instead
CORS_REJECTION_TEXT = "Disallowed CORS origin"


class TestSecurityHeaders:
    async def test_ok_response_has_security_headers(self, client: AsyncClient):
        response = await client.get(API_HEALTH)

        assert response.status_code == status.HTTP_200_OK
        assert_security_headers(response)

    async def test_created_response_has_security_headers(
        self, client: AsyncClient, authenticated_user: AuthenticatedUser
    ):
        response = await client.post(
            API_CATEGORIES, json=category_payload(), headers=authenticated_user["headers"]
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert_security_headers(response)

    async def test_preflight_response_has_security_headers(self, client: AsyncClient):
        """CORSMiddleware answers a preflight itself, so the headers are there only if
        the security headers middleware is outside it. The status and body prove that the
        response came from CORSMiddleware, not from the router."""
        response = await client.options(
            API_CATEGORIES,
            headers={
                "Origin": UNLISTED_ORIGIN,
                "Access-Control-Request-Method": PREFLIGHT_REQUEST_METHOD,
            },
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.text == CORS_REJECTION_TEXT
        assert_security_headers(response)
