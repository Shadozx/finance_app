"""Errors the library raises; the application maps them to its own responses and messages."""


class AuthError(Exception):
    """Base class for every error raised by sessionwarden."""


class InvalidCredentials(AuthError):
    """Unknown email or wrong password on login."""


class CurrentPasswordIncorrect(AuthError):
    """Wrong current password on a password change."""


class InvalidToken(AuthError):
    """A refresh or access token is rejected; the reason is logged, never exposed."""


class AuthServiceBusy(AuthError):
    """The password hasher has no room for another task."""

    def __init__(self, pending_count: int):
        self.pending_count = pending_count
        super().__init__("Password hash queue is full")


class EmailAlreadyRegistered(AuthError):
    """The email already belongs to a user."""


class SessionNotFound(AuthError):
    """The session does not exist or belongs to another user."""
