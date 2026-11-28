from datetime import datetime

from sessionwarden.sqlalchemy import UserAuthMixin
from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core import Base, utc_now


class User(UserAuthMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    username: Mapped[str] = mapped_column(String(50), unique=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )
