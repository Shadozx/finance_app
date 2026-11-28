from sessionwarden.sqlalchemy import UserSessionMixin
from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core import Base


class UserSession(UserSessionMixin, Base):
    __tablename__ = "user_sessions"

    # index=True gives ix_user_sessions_user_id; a __table_args__ of the model's own would
    # replace the mixin's check constraint
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
