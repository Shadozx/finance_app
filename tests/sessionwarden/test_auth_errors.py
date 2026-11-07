import pytest

from sessionwarden.errors import (
    AuthError,
    AuthServiceBusy,
    CurrentPasswordIncorrect,
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidToken,
    SessionNotFound,
)

PENDING_COUNT = 20


class TestAuthError:
    @pytest.mark.parametrize(
        "error_class",
        [
            pytest.param(InvalidCredentials, id="invalid_credentials"),
            pytest.param(CurrentPasswordIncorrect, id="current_password_incorrect"),
            pytest.param(InvalidToken, id="invalid_token"),
            pytest.param(AuthServiceBusy, id="auth_service_busy"),
            pytest.param(EmailAlreadyRegistered, id="email_already_registered"),
            pytest.param(SessionNotFound, id="session_not_found"),
        ],
    )
    def test_issubclass_library_error_returns_true(self, error_class: type[Exception]):
        assert issubclass(error_class, AuthError)


class TestAuthServiceBusy:
    def test_init_pending_count_sets_pending_count(self):
        error = AuthServiceBusy(PENDING_COUNT)

        assert error.pending_count == PENDING_COUNT
