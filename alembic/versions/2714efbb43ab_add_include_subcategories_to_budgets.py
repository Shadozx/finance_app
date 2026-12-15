"""add include subcategories to budgets

Revision ID: 2714efbb43ab
Revises: 744cae7a880f
Create Date: 2026-12-12 19:39:19.817485

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2714efbb43ab'
down_revision: Union[str, Sequence[str], None] = '744cae7a880f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('budgets', sa.Column('include_subcategories', sa.Boolean(), nullable=True))

    # Existing budgets keep counting the subcategories of their category, as they did
    # before this column existed
    op.execute("UPDATE budgets SET include_subcategories = true")
    op.alter_column('budgets', 'include_subcategories', nullable=False)

    op.drop_constraint('uq_budget_user_category_currency_period', 'budgets', type_='unique')
    op.create_unique_constraint(
        'uq_budget_user_category_currency_period_subcategories',
        'budgets',
        [
            'user_id',
            'category_id',
            'currency_code',
            'start_date',
            'end_date',
            'include_subcategories',
        ],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'uq_budget_user_category_currency_period_subcategories', 'budgets', type_='unique'
    )

    # Fails with an IntegrityError while two budgets differ only in include_subcategories
    op.create_unique_constraint(
        'uq_budget_user_category_currency_period',
        'budgets',
        ['user_id', 'category_id', 'currency_code', 'start_date', 'end_date'],
    )
    op.drop_column('budgets', 'include_subcategories')
