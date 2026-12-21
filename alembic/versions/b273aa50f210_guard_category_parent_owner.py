"""guard category parent owner

Revision ID: b273aa50f210
Revises: c25fec9edd28
Create Date: 2026-12-21 22:25:09.874183

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b273aa50f210'
down_revision: Union[str, Sequence[str], None] = 'c25fec9edd28'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The composite key references the unique constraint, so the constraint comes first
    op.create_unique_constraint('uq_user_category_id', 'categories', ['user_id', 'id'])
    op.drop_constraint('categories_parent_id_fkey', 'categories', type_='foreignkey')
    op.create_foreign_key(
        'fk_user_category_parent',
        'categories',
        'categories',
        ['user_id', 'parent_id'],
        ['user_id', 'id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    # The unique constraint goes only after the key that references it
    op.drop_constraint('fk_user_category_parent', 'categories', type_='foreignkey')
    op.drop_constraint('uq_user_category_id', 'categories', type_='unique')
    op.create_foreign_key('categories_parent_id_fkey', 'categories', 'categories', ['parent_id'], ['id'])
