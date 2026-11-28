"""Initial values the migrations and sessionwarden start a user and a session from.

Kept here rather than imported from the library, so the tests stay an independent reference:
a change to either value in the library fails them instead of moving along with it.
"""

# password_version of a new user, and of every user the migration that added it backfilled
INITIAL_PASSWORD_VERSION = 0

# refresh_generation of a new session, and of every session the migration backfilled
INITIAL_REFRESH_GENERATION = 0
