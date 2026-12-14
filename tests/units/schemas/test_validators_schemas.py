from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sessionwarden import MAX_PASSWORD_LENGTH_BEFORE_NORMALIZATION

from app.core.error_codes import FieldErrorCode
from app.schemas import validators
from app.schemas.user import PasswordUpdate
from app.schemas.validators import (
    MAX_AMOUNT,
    MAX_DATE_RANGE_DAYS,
    MAX_NAME_LENGTH,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    amount_validator,
    balance_validator,
    currency_code_validator,
    email_address_validator,
    name_validator,
    password_max_length_validator,
    password_validator,
    username_validator,
    validate_date_range,
)

# A name other than the default "Amount", so the message shows which one it used
VALUE_NAME = "Credit limit"

# The same password in two Unicode forms that look identical: a single composed character
# and a base letter followed by a combining mark
COMPOSED_PASSWORD = "LongPassword123\u0439"
DECOMPOSED_PASSWORD = "LongPassword123\u0438\u0306"
# The same letter in the same two forms, for tests that depend on the length
COMPOSED_LETTER = "\u00e9"
DECOMPOSED_LETTER = "e\u0301"


class TestNameValidator:
    def test_name_returned_as_is(self):
        assert name_validator("Groceries", "Category") == "Groceries"

    def test_name_stripped(self):
        assert name_validator("  Groceries  ", "Category") == "Groceries"

    def test_name_at_max_length_allowed(self):
        name = "a" * MAX_NAME_LENGTH

        assert name_validator(name, "Category") == name

    def test_name_empty_rejected(self):
        with pytest.raises(ValueError, match="Category name must be at least 1 character"):
            name_validator("", "Category")

    def test_name_whitespace_only_rejected(self):
        """Stripping happens first, so a blank name is caught rather than stored."""
        with pytest.raises(ValueError, match="Category name must be at least 1 character"):
            name_validator("   ", "Category")

    def test_name_above_max_length_rejected(self):
        with pytest.raises(ValueError, match="must be less than"):
            name_validator("a" * (MAX_NAME_LENGTH + 1), "Category")

    def test_entity_name_appears_in_message(self):
        """One validator serves every entity: the message names the caller."""
        with pytest.raises(ValueError, match="Template name must be at least 1 character"):
            name_validator("", "Template")


class TestPasswordValidator:
    def test_password_decomposed_normalized_to_composed(self):
        assert password_validator(DECOMPOSED_PASSWORD) == COMPOSED_PASSWORD

    def test_password_over_max_length_before_normalization_accepted(self):
        decomposed_password = DECOMPOSED_LETTER * MAX_PASSWORD_LENGTH
        composed_password = COMPOSED_LETTER * MAX_PASSWORD_LENGTH

        assert len(decomposed_password) > MAX_PASSWORD_LENGTH
        assert len(composed_password) == MAX_PASSWORD_LENGTH
        assert password_validator(decomposed_password) == composed_password

    def test_valid_password_returned_as_is(self):
        password = "LongPassword1234"

        assert password_validator(password) == password

    def test_password_not_stripped(self):
        """Unlike names, surrounding spaces are part of the secret."""
        password = "  LongPassword1234  "

        assert password_validator(password) == password

    def test_password_at_min_length_allowed(self):
        password = "a" * MIN_PASSWORD_LENGTH

        assert password_validator(password) == password

    def test_short_password_rejected(self):
        password = "a" * (MIN_PASSWORD_LENGTH - 1)

        with pytest.raises(
            ValueError, match=f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        ):
            password_validator(password)

    @pytest.mark.parametrize(
        "password",
        [
            pytest.param("a phrase without digits", id="words_only"),
            pytest.param("1" * MIN_PASSWORD_LENGTH, id="digits_only"),
        ],
    )
    def test_password_without_required_character_types_allowed(self, password: str):
        assert password_validator(password) == password

    def test_password_at_max_length_allowed(self):
        password = "a1" * (MAX_PASSWORD_LENGTH // 2)

        assert password_validator(password) == password

    def test_long_password_rejected(self):
        with pytest.raises(ValueError, match="Password must be at most"):
            password_validator("a" * (MAX_PASSWORD_LENGTH + 1))


class TestPasswordMaxLengthValidator:
    def test_password_decomposed_normalized_to_composed(self):
        assert password_max_length_validator(DECOMPOSED_PASSWORD) == COMPOSED_PASSWORD

    def test_password_over_max_length_before_normalization_accepted(self):
        decomposed_password = DECOMPOSED_LETTER * MAX_PASSWORD_LENGTH
        composed_password = COMPOSED_LETTER * MAX_PASSWORD_LENGTH

        assert len(decomposed_password) == len(DECOMPOSED_LETTER) * MAX_PASSWORD_LENGTH
        assert len(composed_password) == MAX_PASSWORD_LENGTH
        assert password_max_length_validator(decomposed_password) == composed_password

    def test_valid_password_returned_as_is(self):
        assert password_max_length_validator("Password1") == "Password1"

    def test_weak_password_allowed(self):
        """Strength rules apply only when a password is set, not when it is checked."""
        assert password_max_length_validator("short") == "short"

    def test_password_at_max_length_allowed(self):
        password = "a" * MAX_PASSWORD_LENGTH

        assert password_max_length_validator(password) == password

    def test_long_password_rejected(self):
        with pytest.raises(ValueError, match="Password must be at most"):
            password_max_length_validator("a" * (MAX_PASSWORD_LENGTH + 1))

    def test_password_too_long_to_normalize_rejected_without_normalizing(
        self, mocker: MockerFixture
    ):
        """Normalizing a body of megabytes would hold up the event loop."""
        normalize_spy = mocker.spy(validators, "normalize_password")
        password = "a" * (MAX_PASSWORD_LENGTH_BEFORE_NORMALIZATION + 1)

        with pytest.raises(ValueError, match="Password must be at most"):
            password_max_length_validator(password)

        normalize_spy.assert_not_called()


class TestPasswordUpdate:
    def test_new_password_decomposed_same_as_current_rejected(self):
        with pytest.raises(ValidationError) as exc_info:
            PasswordUpdate(current_password=COMPOSED_PASSWORD, new_password=DECOMPOSED_PASSWORD)

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == ("new_password",)
        assert errors[0]["type"] == FieldErrorCode.SAME_AS_CURRENT


class TestEmailAddressValidator:
    def test_valid_email_returned_as_is(self):
        assert email_address_validator("alice@example.com") == "alice@example.com"

    def test_email_lowercased(self):
        """The whole address is lower-cased, not only the domain EmailStr touches."""
        assert email_address_validator("Alice@example.com") == "alice@example.com"

    def test_email_stripped(self):
        assert email_address_validator("  alice@example.com  ") == "alice@example.com"

    @pytest.mark.parametrize(
        "email", ["o'connor@example.com", "user+tag@example.com", "a!#$%&*/=?^{|}~@example.com"]
    )
    def test_email_with_special_symbols_allowed(self, email: str):
        assert email_address_validator(email) == email

    @pytest.mark.parametrize("email", ["користувач@example.com", "user@münchen.de"])
    def test_non_ascii_email_rejected(self, email: str):
        with pytest.raises(ValueError, match="must contain only ASCII"):
            email_address_validator(email)


class TestUsernameValidator:
    def test_valid_username_returned_as_is(self):
        assert username_validator("user_123") == "user_123"

    def test_username_stripped(self):
        assert username_validator("  user  ") == "user"

    def test_username_at_min_length_allowed(self):
        assert username_validator("abc") == "abc"

    def test_username_at_max_length_allowed(self):
        username = "a" * 50

        assert username_validator(username) == username

    def test_short_username_rejected(self):
        with pytest.raises(ValueError, match="Username must be at least 3 characters"):
            username_validator("ab")

    def test_long_username_rejected(self):
        with pytest.raises(ValueError, match="Username must be less than 50 characters"):
            username_validator("a" * 51)

    @pytest.mark.parametrize("username", ["user name", "user-name", "user.name", "üser", "user@x"])
    def test_username_with_disallowed_characters_rejected(self, username: str):
        with pytest.raises(ValueError, match="letters, numbers and underscores"):
            username_validator(username)


class TestAmountValidator:
    @pytest.mark.parametrize(
        "amount",
        [Decimal("0"), Decimal("0.01"), Decimal("0.1"), Decimal("150.00"), Decimal("99999.99")],
    )
    def test_valid_amount_returned_as_is(self, amount: Decimal):
        assert amount_validator(amount) == amount

    def test_zero_allowed(self):
        """A zero amount is a valid record, not a missing one."""
        assert amount_validator(Decimal("0.00")) == Decimal("0.00")

    def test_amount_with_trailing_zeros_allowed(self):
        """Storing 1.0000 as NUMERIC(15, 2) loses nothing: only the form changes."""
        assert amount_validator(Decimal("1.0000")) == Decimal("1.00")

    def test_negative_amount_rejected(self):
        with pytest.raises(ValueError, match="Amount cannot be negative"):
            amount_validator(Decimal("-1.00"))

    @pytest.mark.parametrize("amount", [Decimal("33.333"), Decimal("0.001")])
    def test_amount_with_more_than_two_decimals_rejected(self, amount: Decimal):
        """NUMERIC(15, 2) would silently round these, breaking split sums."""
        with pytest.raises(ValueError, match="more than 2 decimal places"):
            amount_validator(amount)

    @pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_amount_rejected(self, amount: str):
        """NaN and Infinity are not amounts: quantize would raise InvalidOperation, not ValueError."""
        with pytest.raises(ValueError, match="Amount must be a finite number"):
            amount_validator(Decimal(amount))

    def test_amount_at_max_allowed(self):
        assert amount_validator(MAX_AMOUNT) == MAX_AMOUNT

    def test_amount_above_max_rejected(self):
        """NUMERIC(15, 2) cannot hold it: the database would fail with an overflow."""
        with pytest.raises(ValueError, match="Amount cannot exceed"):
            amount_validator(MAX_AMOUNT + Decimal("0.01"))

    @pytest.mark.parametrize(
        "amount",
        [
            pytest.param(Decimal("-1.00"), id="negative"),
            pytest.param(Decimal("33.333"), id="three_places"),
            pytest.param(Decimal("NaN"), id="not_finite"),
            pytest.param(MAX_AMOUNT + Decimal("0.01"), id="over_max"),
        ],
    )
    def test_value_name_starts_message(self, amount: Decimal):
        with pytest.raises(ValueError, match=f"^{VALUE_NAME} "):
            amount_validator(amount, value_name=VALUE_NAME)


class TestBalanceValidator:
    @pytest.mark.parametrize("balance", [Decimal("0"), Decimal("150.00"), Decimal("-150.00")])
    def test_valid_balance_returned_as_is(self, balance: Decimal):
        assert balance_validator(balance) == balance

    @pytest.mark.parametrize("balance", [MAX_AMOUNT, -MAX_AMOUNT])
    def test_balance_at_bounds_allowed(self, balance: Decimal):
        assert balance_validator(balance) == balance

    def test_balance_above_max_rejected(self):
        with pytest.raises(ValueError, match="Balance cannot exceed"):
            balance_validator(MAX_AMOUNT + Decimal("0.01"))

    def test_balance_below_min_rejected(self):
        with pytest.raises(ValueError, match="Balance cannot be less than"):
            balance_validator(-MAX_AMOUNT - Decimal("0.01"))

    @pytest.mark.parametrize("balance", [Decimal("33.333"), Decimal("-0.001")])
    def test_balance_with_more_than_two_decimals_rejected(self, balance: Decimal):
        """NUMERIC(15, 2) would silently round these, storing a different balance."""
        with pytest.raises(ValueError, match="more than 2 decimal places"):
            balance_validator(balance)

    @pytest.mark.parametrize("balance", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_balance_rejected(self, balance: str):
        with pytest.raises(ValueError, match="Balance must be a finite number"):
            balance_validator(Decimal(balance))


class TestCurrencyCodeValidator:
    def test_valid_code_returned_as_is(self):
        assert currency_code_validator("UAH") == "UAH"

    def test_code_uppercased(self):
        assert currency_code_validator("uah") == "UAH"

    def test_code_stripped(self):
        assert currency_code_validator("  usd  ") == "USD"

    @pytest.mark.parametrize("code", ["US", "USDT", ""])
    def test_code_of_wrong_length_rejected(self, code: str):
        with pytest.raises(ValueError, match="Currency code must be 3 letters"):
            currency_code_validator(code)


class TestValidateDateRange:
    def test_valid_range_passes(self):
        assert validate_date_range(date(2026, 1, 1), date(2026, 1, 31)) is None

    def test_same_day_allowed(self):
        assert validate_date_range(date(2026, 1, 1), date(2026, 1, 1)) is None

    def test_range_at_max_length_allowed(self):
        start = date(2026, 1, 1)

        assert validate_date_range(start, start.replace(year=2027)) is None

    def test_reversed_range_rejected(self):
        with pytest.raises(ValueError, match="Start date cannot be greater than end date"):
            validate_date_range(date(2026, 2, 1), date(2026, 1, 1))

    def test_range_above_max_length_rejected(self):
        start = date(2026, 1, 1)
        end = date(2027, 1, 2)

        assert (end - start).days == MAX_DATE_RANGE_DAYS + 1

        with pytest.raises(ValueError, match="Date range cannot exceed 1 year"):
            validate_date_range(start, end)
