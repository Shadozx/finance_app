import re
from itertools import combinations

import pytest
from pydantic import ValidationError

from app.core.config import (
    FORBIDDEN_SECRETS,
    KEY_SETTING_NAMES,
    MIN_SECRET_LENGTH,
    RATE_LIMIT_DISABLED_IN_PROD_MESSAGE,
    SESSION_IDLE_EXCEEDS_MAX_MESSAGE,
    Environment,
    Settings,
)

TOKEN_LIFETIME_SETTING_NAMES = (
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "SESSION_IDLE_DAYS",
    "SESSION_MAX_DAYS",
    "REFRESH_TOKEN_REUSE_GRACE_SECONDS",
)


JWT_CLAIM_SETTING_NAMES = ("JWT_ISSUER", "JWT_AUDIENCE")

JWT_ISSUER = "test-issuer"
JWT_AUDIENCE = "test-audience"

EXPECTED_KEY_SETTING_NAMES = (
    "SECRET_KEY",
    "REFRESH_HMAC_KEY",
    "REFRESH_SECRET_KEY",
    "EMAIL_FINGERPRINT_KEY",
)

# Every key paired with each key listed before it, which it must differ from
EARLIER_KEY_PAIRS = [
    pytest.param(field_name, earlier_name, id=f"{field_name}_vs_{earlier_name}".lower())
    for earlier_name, field_name in combinations(EXPECTED_KEY_SETTING_NAMES, 2)
]

SECRET_KEY = "test-secret-key-that-is-long-enough-for-settings"
REFRESH_HMAC_KEY = "test-refresh-hmac-key-that-is-long-enough-for-settings"
REFRESH_SECRET_KEY = "test-refresh-secret-key-that-is-long-enough-for-settings"
EMAIL_FINGERPRINT_KEY = "test-email-fingerprint-key-that-is-long-enough-for-settings"

# Every forbidden value as it is stored, in capitals and padded, which .strip().lower() accepts
PLACEHOLDER_KEYS = sorted(
    {
        variant
        for placeholder in FORBIDDEN_SECRETS
        for variant in (placeholder, placeholder.upper(), f"  {placeholder.title()}  ")
    }
)


@pytest.fixture
def base_settings(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    # Keep the tests independent of variables exported on the machine running them.
    for name in TOKEN_LIFETIME_SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in ("PASSWORD_HASH_CONCURRENCY", "PASSWORD_HASH_MAX_QUEUE"):
        monkeypatch.delenv(name, raising=False)
    for name in JWT_CLAIM_SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in EXPECTED_KEY_SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in ("ENVIRONMENT", "RATE_LIMIT_ENABLED"):
        monkeypatch.delenv(name, raising=False)

    return {
        "POSTGRES_USER": "test-user",
        "POSTGRES_PASSWORD": "test-password",
        "POSTGRES_SERVER": "localhost",
        "POSTGRES_DB": "test-db",
        "SECRET_KEY": SECRET_KEY,
        "REFRESH_HMAC_KEY": REFRESH_HMAC_KEY,
        "REFRESH_SECRET_KEY": REFRESH_SECRET_KEY,
        "EMAIL_FINGERPRINT_KEY": EMAIL_FINGERPRINT_KEY,
        "JWT_ISSUER": JWT_ISSUER,
        "JWT_AUDIENCE": JWT_AUDIENCE,
    }


def make_settings(base_settings: dict[str, str], **overrides: int | str) -> Settings:
    return Settings(_env_file=None, **{**base_settings, **overrides})  # type: ignore[arg-type, call-arg]


class TestPasswordHashSettings:
    def test_password_hash_settings_not_given_use_defaults(self, base_settings: dict[str, str]):
        default_concurrency = 2
        default_max_queue = 20

        settings = make_settings(base_settings)

        assert settings.PASSWORD_HASH_CONCURRENCY == default_concurrency
        assert settings.PASSWORD_HASH_MAX_QUEUE == default_max_queue

    def test_password_hash_concurrency_zero_raises_validation_error(
        self, base_settings: dict[str, str]
    ):
        zero_concurrency = 0

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, PASSWORD_HASH_CONCURRENCY=zero_concurrency)

        assert exc_info.value.errors()[0]["loc"] == ("PASSWORD_HASH_CONCURRENCY",)
        assert exc_info.value.errors()[0]["type"] == "greater_than"

    def test_password_hash_max_queue_zero_accepted(self, base_settings: dict[str, str]):
        no_queue = 0

        settings = make_settings(base_settings, PASSWORD_HASH_MAX_QUEUE=no_queue)

        assert settings.PASSWORD_HASH_MAX_QUEUE == no_queue

    def test_password_hash_max_queue_negative_raises_validation_error(
        self, base_settings: dict[str, str]
    ):
        negative_max_queue = -1

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, PASSWORD_HASH_MAX_QUEUE=negative_max_queue)

        assert exc_info.value.errors()[0]["loc"] == ("PASSWORD_HASH_MAX_QUEUE",)
        assert exc_info.value.errors()[0]["type"] == "greater_than_equal"


class TestTokenLifetimeSettings:
    def test_token_lifetime_settings_not_given_use_defaults(self, base_settings: dict[str, str]):
        default_access_token_expire_minutes = 15
        default_session_idle_days = 30
        default_session_max_days = 90
        default_refresh_token_reuse_grace_seconds = 30

        settings = make_settings(base_settings)

        assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == default_access_token_expire_minutes
        assert settings.SESSION_IDLE_DAYS == default_session_idle_days
        assert settings.SESSION_MAX_DAYS == default_session_max_days
        assert settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS == (
            default_refresh_token_reuse_grace_seconds
        )

    def test_session_idle_days_equal_to_session_max_days_accepted(
        self, base_settings: dict[str, str]
    ):
        session_days = 60

        settings = make_settings(
            base_settings, SESSION_IDLE_DAYS=session_days, SESSION_MAX_DAYS=session_days
        )

        assert settings.SESSION_IDLE_DAYS == settings.SESSION_MAX_DAYS == session_days

    def test_session_idle_days_greater_than_session_max_days_raises_validation_error(
        self, base_settings: dict[str, str]
    ):
        session_max_days = 60
        session_idle_days = session_max_days + 1

        with pytest.raises(
            ValidationError, match=re.escape(SESSION_IDLE_EXCEEDS_MAX_MESSAGE)
        ) as exc_info:
            make_settings(
                base_settings,
                SESSION_IDLE_DAYS=session_idle_days,
                SESSION_MAX_DAYS=session_max_days,
            )

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == ("SESSION_MAX_DAYS",)

    @pytest.mark.parametrize(
        "field_name",
        ["ACCESS_TOKEN_EXPIRE_MINUTES", "SESSION_IDLE_DAYS", "SESSION_MAX_DAYS"],
    )
    def test_token_lifetime_setting_zero_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str
    ):
        zero_lifetime = 0

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: zero_lifetime})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["type"] == "greater_than"

    def test_refresh_token_reuse_grace_seconds_zero_accepted(self, base_settings: dict[str, str]):
        no_grace_seconds = 0

        settings = make_settings(base_settings, REFRESH_TOKEN_REUSE_GRACE_SECONDS=no_grace_seconds)

        assert settings.REFRESH_TOKEN_REUSE_GRACE_SECONDS == no_grace_seconds

    def test_refresh_token_reuse_grace_seconds_negative_raises_validation_error(
        self, base_settings: dict[str, str]
    ):
        negative_grace_seconds = -1

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, REFRESH_TOKEN_REUSE_GRACE_SECONDS=negative_grace_seconds)

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == ("REFRESH_TOKEN_REUSE_GRACE_SECONDS",)
        assert errors[0]["type"] == "greater_than_equal"


class TestJwtClaimSettings:
    @pytest.mark.parametrize("field_name", JWT_CLAIM_SETTING_NAMES)
    def test_jwt_claim_setting_missing_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str
    ):
        settings_without_field = {
            name: value for name, value in base_settings.items() if name != field_name
        }

        with pytest.raises(ValidationError) as exc_info:
            make_settings(settings_without_field)

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["type"] == "missing"

    @pytest.mark.parametrize(
        "field_name, value",
        [
            pytest.param("JWT_ISSUER", "", id="issuer_empty"),
            pytest.param("JWT_AUDIENCE", " ", id="audience_only_spaces"),
        ],
    )
    def test_jwt_claim_setting_blank_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str, value: str
    ):
        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: value})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["msg"] == f"Value error, {field_name} must not be empty."

    def test_jwt_claim_settings_given_values_accepted(self, base_settings: dict[str, str]):
        settings = make_settings(base_settings)

        assert settings.JWT_ISSUER == JWT_ISSUER
        assert settings.JWT_AUDIENCE == JWT_AUDIENCE

    @pytest.mark.parametrize(
        "field_name, value",
        [
            pytest.param("JWT_ISSUER", " padded-value", id="issuer_leading_space"),
            pytest.param("JWT_AUDIENCE", "padded-value\n", id="audience_trailing_newline"),
        ],
    )
    def test_jwt_claim_setting_padded_value_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str, value: str
    ):
        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: value})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["msg"] == (
            f"Value error, {field_name} must not start or end with whitespace."
        )


class TestKeySettings:
    @pytest.mark.parametrize("field_name", EXPECTED_KEY_SETTING_NAMES)
    def test_key_setting_missing_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str
    ):
        settings_without_key = {
            name: value for name, value in base_settings.items() if name != field_name
        }

        with pytest.raises(ValidationError) as exc_info:
            make_settings(settings_without_key)

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["type"] == "missing"

    def test_key_settings_given_values_accepted(self, base_settings: dict[str, str]):
        settings = make_settings(base_settings)

        assert settings.SECRET_KEY == SECRET_KEY
        assert settings.REFRESH_HMAC_KEY == REFRESH_HMAC_KEY
        assert settings.REFRESH_SECRET_KEY == REFRESH_SECRET_KEY
        assert settings.EMAIL_FINGERPRINT_KEY == EMAIL_FINGERPRINT_KEY

    @pytest.mark.parametrize("value", PLACEHOLDER_KEYS, ids=repr)
    def test_key_setting_placeholder_raises_validation_error(
        self, base_settings: dict[str, str], value: str
    ):
        field_name = "SECRET_KEY"

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: value})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["msg"] == f"Value error, {field_name} is a placeholder or empty."

    @pytest.mark.parametrize("field_name", EXPECTED_KEY_SETTING_NAMES)
    def test_key_setting_shorter_than_minimum_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str
    ):
        too_short_key = "x" * (MIN_SECRET_LENGTH - 1)

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: too_short_key})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["msg"] == f"Value error, {field_name} must be ≥ {MIN_SECRET_LENGTH} chars."

    @pytest.mark.parametrize("field_name", EXPECTED_KEY_SETTING_NAMES)
    def test_key_setting_exactly_minimum_length_accepted(
        self, base_settings: dict[str, str], field_name: str
    ):
        shortest_key = "x" * MIN_SECRET_LENGTH

        settings = make_settings(base_settings, **{field_name: shortest_key})

        assert getattr(settings, field_name) == shortest_key

    @pytest.mark.parametrize("field_name, earlier_name", EARLIER_KEY_PAIRS)
    def test_key_setting_same_as_earlier_key_raises_validation_error(
        self, base_settings: dict[str, str], field_name: str, earlier_name: str
    ):
        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, **{field_name: base_settings[earlier_name]})

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == (field_name,)
        assert errors[0]["msg"] == f"Value error, {field_name} must differ from {earlier_name}."

    def test_key_setting_padded_copy_of_earlier_key_accepted(self, base_settings: dict[str, str]):
        key_with_trailing_space = f"{SECRET_KEY} "

        settings = make_settings(base_settings, REFRESH_HMAC_KEY=key_with_trailing_space)

        assert settings.REFRESH_HMAC_KEY == key_with_trailing_space

    def test_key_settings_shared_weak_value_raises_no_must_differ_error(
        self, base_settings: dict[str, str]
    ):
        weak_key = "x" * (MIN_SECRET_LENGTH - 1)

        with pytest.raises(ValidationError) as exc_info:
            make_settings(base_settings, SECRET_KEY=weak_key, REFRESH_HMAC_KEY=weak_key)

        errors = exc_info.value.errors()
        assert {error["loc"] for error in errors} == {("SECRET_KEY",), ("REFRESH_HMAC_KEY",)}
        assert all("must differ" not in error["msg"] for error in errors)

    def test_key_setting_fields_order_matches_key_setting_names(self):
        declared_key_names = [name for name in Settings.model_fields if name in KEY_SETTING_NAMES]

        assert declared_key_names == list(KEY_SETTING_NAMES)


class TestRateLimitSettings:
    def test_rate_limit_enabled_not_given_defaults_to_true(self, base_settings: dict[str, str]):
        settings = make_settings(base_settings)

        assert settings.RATE_LIMIT_ENABLED is True

    @pytest.mark.parametrize(
        "environment",
        [
            pytest.param(Environment.DEV, id="dev"),
            pytest.param(Environment.STAGING, id="staging"),
        ],
    )
    def test_rate_limit_enabled_false_outside_prod_accepted(
        self, base_settings: dict[str, str], environment: Environment
    ):
        settings = make_settings(
            base_settings, ENVIRONMENT=environment.value, RATE_LIMIT_ENABLED=False
        )

        assert settings.RATE_LIMIT_ENABLED is False

    def test_rate_limit_enabled_false_in_prod_raises_validation_error(
        self, base_settings: dict[str, str]
    ):
        with pytest.raises(
            ValidationError, match=re.escape(RATE_LIMIT_DISABLED_IN_PROD_MESSAGE)
        ) as exc_info:
            make_settings(
                base_settings, ENVIRONMENT=Environment.PROD.value, RATE_LIMIT_ENABLED=False
            )

        errors = exc_info.value.errors()
        assert len(errors) == 1
        assert errors[0]["loc"] == ("RATE_LIMIT_ENABLED",)

    def test_rate_limit_enabled_true_in_prod_accepted(self, base_settings: dict[str, str]):
        settings = make_settings(
            base_settings, ENVIRONMENT=Environment.PROD.value, RATE_LIMIT_ENABLED=True
        )

        assert settings.RATE_LIMIT_ENABLED is True
