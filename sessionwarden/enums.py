import enum


# A str mixin rather than StrEnum: StrEnum changes __str__, which shows up in logs
class SessionRevocationReason(str, enum.Enum):
    LOGOUT = "LOGOUT"
    REUSE_DETECTED = "REUSE_DETECTED"
    REVOKED_BY_USER = "REVOKED_BY_USER"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"
