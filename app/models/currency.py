from sqlalchemy import Boolean, CheckConstraint, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core import AMOUNT_SCALE, Base


class Currency(Base):
    __tablename__ = "currencies"

    code: Mapped[str] = mapped_column(String(3), primary_key=True)

    symbol: Mapped[str] = mapped_column(String(5))

    name: Mapped[str] = mapped_column(String(50))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # ISO 4217 minor units. No default: a wrong one would silently make a currency
    # accept amounts it does not have.
    decimal_places: Mapped[int] = mapped_column(SmallInteger)

    @validates("code")
    def validate_code(self, key, value):
        if not value:
            raise ValueError("Currency code is required")

        normalized = value.upper().strip()

        if len(normalized) != 3:
            raise ValueError("Currency code must be exactly 3 characters")

        return normalized

    __table_args__ = (
        # Amount columns keep AMOUNT_SCALE digits, so a currency cannot need more
        CheckConstraint(
            f"decimal_places BETWEEN 0 AND {AMOUNT_SCALE}",
            name="check_currency_decimal_places_range",
        ),
    )
