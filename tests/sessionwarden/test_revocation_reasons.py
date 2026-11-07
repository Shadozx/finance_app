from sessionwarden.enums import SessionRevocationReason

# Values stored in the sessionrevocationreason database enum, in declaration order
STORED_REASON_VALUES = ["LOGOUT", "REUSE_DETECTED", "REVOKED_BY_USER", "PASSWORD_CHANGED"]

LOGOUT_VALUE = "LOGOUT"
LOGOUT_QUALIFIED_NAME = "SessionRevocationReason.LOGOUT"


class TestSessionRevocationReason:
    def test_iter_returns_stored_values_in_order(self):
        assert [reason.value for reason in SessionRevocationReason] == STORED_REASON_VALUES

    def test_eq_stored_value_returns_true(self):
        assert SessionRevocationReason.LOGOUT == LOGOUT_VALUE

    def test_str_returns_qualified_name(self):
        assert str(SessionRevocationReason.LOGOUT) == LOGOUT_QUALIFIED_NAME
