"""add parent to categories

Revision ID: 744cae7a880f
Revises: 3a435a909cd2
Create Date: 2026-12-08 17:41:47.291348

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '744cae7a880f'
down_revision: Union[str, Sequence[str], None] = '3a435a909cd2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Every existing category becomes a top-level one: the column is nullable, nothing to fill.
    op.add_column('categories', sa.Column('parent_id', sa.Integer(), nullable=True))
    # Autogenerate leaves a foreign key unnamed and skips check constraints altogether
    op.create_foreign_key(op.f('categories_parent_id_fkey'), 'categories', 'categories', ['parent_id'], ['id'])
    op.create_check_constraint('check_category_not_own_parent', 'categories', 'parent_id <> id')
    op.create_index('ix_categories_parent_id', 'categories', ['parent_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_categories_parent_id', table_name='categories')
    op.drop_constraint('check_category_not_own_parent', 'categories', type_='check')
    op.drop_constraint(op.f('categories_parent_id_fkey'), 'categories', type_='foreignkey')
    op.drop_column('categories', 'parent_id')
