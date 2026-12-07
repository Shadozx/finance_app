from fastapi import status
from httpx import ASGITransport, AsyncClient
from starlette.types import Message, Receive, Scope, Send

from app.core.middleware import SecurityHeadersMiddleware

# Spelled out, not imported from the app: the values are a contract
EXPECTED_NO_STORE = ["no-store"]
EXPECTED_NOSNIFF = ["nosniff"]
ENDPOINT_CACHE_CONTROL = "max-age=3600"

BASE_URL = "http://test"
PATH = "/"


async def app_without_headers(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": status.HTTP_200_OK, "headers": []})
    await send({"type": "http.response.body", "body": b""})


async def app_with_own_cache_control(scope: Scope, receive: Receive, send: Send) -> None:
    headers = [(b"cache-control", ENDPOINT_CACHE_CONTROL.encode())]
    await send({"type": "http.response.start", "status": status.HTTP_200_OK, "headers": headers})
    await send({"type": "http.response.body", "body": b""})


class TestSecurityHeadersMiddleware:
    async def test_adds_headers_when_endpoint_set_none(self):
        transport = ASGITransport(app=SecurityHeadersMiddleware(app_without_headers))

        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            response = await client.get(PATH)

        assert response.headers.get_list("cache-control") == EXPECTED_NO_STORE
        assert response.headers.get_list("x-content-type-options") == EXPECTED_NOSNIFF

    async def test_keeps_header_set_by_endpoint(self):
        """setdefault: assignment would overwrite the endpoint's value, append would
        leave two Cache-Control headers."""
        transport = ASGITransport(app=SecurityHeadersMiddleware(app_with_own_cache_control))

        async with AsyncClient(transport=transport, base_url=BASE_URL) as client:
            response = await client.get(PATH)

        assert response.headers.get_list("cache-control") == [ENDPOINT_CACHE_CONTROL]
        assert response.headers.get_list("x-content-type-options") == EXPECTED_NOSNIFF

    async def test_non_http_scope_passed_through_unchanged(self):
        received_calls: list[tuple[Scope, Receive, Send]] = []

        async def inner_app(scope: Scope, receive: Receive, send: Send) -> None:
            received_calls.append((scope, receive, send))

        async def receive() -> Message:
            raise AssertionError("receive must not be called")

        async def send(message: Message) -> None:
            raise AssertionError("send must not be called")

        scope: Scope = {"type": "lifespan"}

        await SecurityHeadersMiddleware(inner_app)(scope, receive, send)

        assert received_calls == [(scope, receive, send)]
