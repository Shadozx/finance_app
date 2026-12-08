from datetime import datetime

from sessionwarden.sqlalchemy import UserAuthMixin
from sqlalchemy import DateTime, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core import Base, utc_now


class User(UserAuthMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    username: Mapped[str] = mapped_column(String(50))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

    # A username is unique regardless of case. UserRepository.get_by_username must filter by
    # the same lower(username) expression, or PostgreSQL cannot use this index.
    __table_args__ = (Index("uq_users_username_lower", text("lower(username)"), unique=True),)
