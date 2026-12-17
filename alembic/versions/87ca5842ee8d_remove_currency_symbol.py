"""remove currency symbol

Revision ID: 87ca5842ee8d
Revises: d3c5f5976f2b
Create Date: 2026-12-16 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '87ca5842ee8d'
down_revision: Union[str, Sequence[str], None] = 'd3c5f5976f2b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column('currencies', 'symbol')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('currencies', sa.Column('symbol', sa.String(length=5), nullable=True))

    # The seeded currencies get their original symbols back; any other currency has none
    # to restore, so its code stands in for it
    op.execute(
        "UPDATE currencies SET symbol = CASE code"
        " WHEN 'UAH' THEN '₴'"
        " WHEN 'USD' THEN '$'"
        " WHEN 'EUR' THEN '€'"
        " WHEN 'GBP' THEN '£'"
        " WHEN 'PLN' THEN 'zł'"
        " ELSE code END"
    )
    op.alter_column('currencies', 'symbol', nullable=False)
