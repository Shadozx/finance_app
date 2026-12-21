"""add decimal places to currencies

Revision ID: d3c5f5976f2b
Revises: 5daa694d6411
Create Date: 2026-12-15 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3c5f5976f2b'
down_revision: Union[str, Sequence[str], None] = '5daa694d6411'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('currencies', sa.Column('decimal_places', sa.SmallInteger(), nullable=True))

    # UAH, USD, EUR, GBP and PLN all have two decimal places in ISO 4217
    op.execute("UPDATE currencies SET decimal_places = 2")
    op.alter_column('currencies', 'decimal_places', nullable=False)

    op.create_check_constraint(
        'check_currency_decimal_places_range', 'currencies', 'decimal_places BETWEEN 0 AND 2'
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('check_currency_decimal_places_range', 'currencies', type_='check')
    op.drop_column('currencies', 'decimal_places')
