"""make usernames unique regardless of case

Revision ID: 3a435a909cd2
Revises: 42871896cd17
Create Date: 2026-12-08 16:36:34.989166

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3a435a909cd2'
down_revision: Union[str, Sequence[str], None] = '42871896cd17'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The new index goes first: a duplicate such as TestUser and testuser fails here, before
    # anything is dropped. Both statements run in one transaction, so there is no moment
    # without a guard.
    op.create_index('uq_users_username_lower', 'users', [sa.literal_column('lower(username)')], unique=True)
    op.drop_constraint(op.f('users_username_key'), 'users', type_='unique')


def downgrade() -> None:
    """Downgrade schema."""
    # lower(username) unique implies username unique, so the exact constraint cannot fail on
    # any data the index has let in. The index stays until the constraint exists.
    op.create_unique_constraint(op.f('users_username_key'), 'users', ['username'])
    op.drop_index('uq_users_username_lower', table_name='users')
