import pytest
from fastapi import status
from httpx import AsyncClient

from app.core.error_codes import FieldErrorCode
from app.schemas.pagination import MAX_PAGE_OFFSET
from tests.integration.endpoints.helpers import assert_validation_error
from tests.integration.endpoints.types import CurrencyData

API_GET_CURRENCIES = "/api/v1/currencies"
# Removed from the currency: the code alone names it, the client takes the symbol from its platform
SYMBOL_FIELD = "symbol"


class TestGetCurrencies:
    async def test_get_currencies_empty_success_without_token(
        self,
        client: AsyncClient,
    ):
        response = await client.get(API_GET_CURRENCIES)

        assert response.status_code == status.HTTP_200_OK

        assert response.json()["items"] == []

    async def test_get_currencies_returns_only_active(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
        inactive_currency: CurrencyData,
    ):
        response = await client.get(API_GET_CURRENCIES)

        assert response.status_code == status.HTTP_200_OK

        body = response.json()
        items = body["items"]
        codes = {currency["code"] for currency in items}

        assert body["limit"] == 200
        assert active_currency["code"] in codes
        assert inactive_currency["code"] not in codes
        assert all(currency["is_active"] is True for currency in items)

    async def test_get_currencies_pagination_envelope(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
        second_currency: CurrencyData,
    ):
        limit = 1
        offset = 0

        response = await client.get(
            API_GET_CURRENCIES,
            params={"limit": limit, "offset": offset},
        )

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert set(body) == {"items", "limit", "offset", "has_more"}
        assert body["limit"] == limit
        assert body["offset"] == offset
        assert body["has_more"] is True
        assert len(body["items"]) == limit

    async def test_get_currencies_offset_beyond_range_returns_empty_page(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        offset = 100

        response = await client.get(API_GET_CURRENCIES, params={"offset": offset})

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["items"] == []
        assert body["has_more"] is False

    async def test_get_currencies_max_offset_returns_empty_page(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.get(API_GET_CURRENCIES, params={"offset": MAX_PAGE_OFFSET})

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
    async def test_get_currencies_invalid_offset_rejected(
        self,
        client: AsyncClient,
        offset: int,
        code: FieldErrorCode,
    ):
        response = await client.get(API_GET_CURRENCIES, params={"offset": offset})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert_validation_error(response, ["query", "offset"], code)

    async def test_get_currencies_returns_decimal_places(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
        yen_currency: CurrencyData,
    ):
        response = await client.get(API_GET_CURRENCIES)

        assert response.status_code == status.HTTP_200_OK

        decimal_places = {
            currency["code"]: currency["decimal_places"] for currency in response.json()["items"]
        }

        assert decimal_places == {
            active_currency["code"]: active_currency["decimal_places"],
            yen_currency["code"]: yen_currency["decimal_places"],
        }

    async def test_get_currencies_returns_no_symbol(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.get(API_GET_CURRENCIES)

        assert response.status_code == status.HTTP_200_OK

        items = response.json()["items"]

        assert items
        assert all(SYMBOL_FIELD not in currency for currency in items)


class TestGetCurrencyByCode:
    async def test_get_currency_by_code_success(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/{active_currency['code']}")

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["code"] == active_currency["code"]
        assert body["name"] == active_currency["name"]
        assert body["is_active"] == active_currency["is_active"]

    async def test_get_currency_by_code_lowercase_normalized(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/{active_currency['code'].lower()}")

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["code"] == active_currency["code"]
        assert body["name"] == active_currency["name"]
        assert body["is_active"] == active_currency["is_active"]

    async def test_get_currency_by_code_unknown(
        self,
        client: AsyncClient,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/XXX")

        assert response.status_code == status.HTTP_404_NOT_FOUND

        assert "detail" in response.json()

    async def test_get_currency_by_code_returns_inactive_currency(
        self,
        client: AsyncClient,
        inactive_currency: CurrencyData,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/{inactive_currency['code']}")

        assert response.status_code == status.HTTP_200_OK

        body = response.json()

        assert body["code"] == inactive_currency["code"]
        assert body["name"] == inactive_currency["name"]
        assert body["is_active"] == inactive_currency["is_active"]

    async def test_get_currency_by_code_returns_decimal_places(
        self,
        client: AsyncClient,
        yen_currency: CurrencyData,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/{yen_currency['code']}")

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["decimal_places"] == yen_currency["decimal_places"]

    async def test_get_currency_by_code_returns_no_symbol(
        self,
        client: AsyncClient,
        active_currency: CurrencyData,
    ):
        response = await client.get(f"{API_GET_CURRENCIES}/{active_currency['code']}")

        assert response.status_code == status.HTTP_200_OK
        assert SYMBOL_FIELD not in response.json()
