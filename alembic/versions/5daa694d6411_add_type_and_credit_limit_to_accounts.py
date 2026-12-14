"""add type and credit limit to accounts

Revision ID: 5daa694d6411
Revises: 2714efbb43ab
Create Date: 2026-12-14 16:31:06.061746

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5daa694d6411'
down_revision: Union[str, Sequence[str], None] = '2714efbb43ab'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    account_type = sa.Enum('CASH', 'BANK', 'OTHER', name='accounttype')
    account_type.create(op.get_bind())

    op.add_column('accounts', sa.Column('type', account_type, nullable=True))
    op.add_column(
        'accounts', sa.Column('credit_limit', sa.Numeric(precision=15, scale=2), nullable=True)
    )

    # Existing accounts become bank accounts without a credit limit
    op.execute("UPDATE accounts SET type = 'BANK', credit_limit = 0")
    op.alter_column('accounts', 'type', nullable=False)
    op.alter_column('accounts', 'credit_limit', nullable=False)

    op.create_check_constraint(
        'check_account_credit_limit_non_negative', 'accounts', 'credit_limit >= 0'
    )
    op.create_check_constraint(
        'check_account_cash_credit_limit_zero', 'accounts', "type <> 'CASH' OR credit_limit = 0"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('check_account_cash_credit_limit_zero', 'accounts', type_='check')
    op.drop_constraint('check_account_credit_limit_non_negative', 'accounts', type_='check')
    op.drop_column('accounts', 'credit_limit')
    op.drop_column('accounts', 'type')
    sa.Enum(name='accounttype').drop(op.get_bind())
