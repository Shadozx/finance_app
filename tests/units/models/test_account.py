from decimal import Decimal

import pytest

from app.models import Account

NEGATIVE_CREDIT_LIMIT = Decimal("-0.01")
NO_CREDIT_LIMIT = Decimal("0")
CREDIT_LIMIT = Decimal("5000.00")


class TestValidateCreditLimit:
    def test_validate_credit_limit_rejects_negative(self):
        with pytest.raises(ValueError, match="Credit limit cannot be negative"):
            Account(credit_limit=NEGATIVE_CREDIT_LIMIT)

    def test_validate_credit_limit_rejects_none(self):
        with pytest.raises(ValueError, match="Credit limit is required"):
            Account(credit_limit=None)

    @pytest.mark.parametrize(
        "credit_limit",
        [
            pytest.param(NO_CREDIT_LIMIT, id="zero"),
            pytest.param(CREDIT_LIMIT, id="positive"),
        ],
    )
    def test_validate_credit_limit_accepts_zero_and_positive(self, credit_limit: Decimal):
        assert Account(credit_limit=credit_limit).credit_limit == credit_limit
