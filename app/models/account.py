from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.core import Base
from app.models.enums import AccountType
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models import User


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)

    name: Mapped[str] = mapped_column(String(100))

    type: Mapped[AccountType] = mapped_column(Enum(AccountType))

    currency_code: Mapped[str] = mapped_column(ForeignKey("currencies.code"))

    credit_limit: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0"))

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    user: Mapped["User"] = relationship()

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @validates("credit_limit")
    def validate_credit_limit(self, key, value):
        if value is None:
            raise ValueError("Credit limit is required")

        if value < 0:
            raise ValueError("Credit limit cannot be negative")

        return value

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_user_account_name"),
        CheckConstraint("credit_limit >= 0", name="check_account_credit_limit_non_negative"),
        CheckConstraint(
            "type <> 'CASH' OR credit_limit = 0", name="check_account_cash_credit_limit_zero"
        ),
        Index("ix_accounts_user_id", "user_id"),
    )
