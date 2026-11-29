"""Values sessionwarden must keep: the initial ones of a user and a session, and Argon2's.

Kept here rather than imported from the library, so the tests stay an independent reference:
a change to any of them in the library fails them instead of moving along with it.
"""

from argon2 import Type

# password_version of a new user, and of every user the migration that added it backfilled
INITIAL_PASSWORD_VERSION = 0

# refresh_generation of a new session, and of every session the migration backfilled
INITIAL_REFRESH_GENERATION = 0

# Argon2 parameters every stored hash is made with: a change makes each login rehash its password
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST_KIB = 65536
ARGON2_PARALLELISM = 4
ARGON2_HASH_LENGTH_BYTES = 32
ARGON2_SALT_LENGTH_BYTES = 16
ARGON2_TYPE = Type.ID
