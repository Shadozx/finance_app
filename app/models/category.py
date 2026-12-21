from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import Base
from app.models.enums import CategoryType
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models import User


class Category(Base, TimestampMixin):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)

    name: Mapped[str] = mapped_column(String(100))

    type: Mapped[CategoryType] = mapped_column(Enum(CategoryType))

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    user: Mapped["User"] = relationship()

    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Composite key with user_id: the parent belongs to the same user.
    # No ondelete: categories are deleted only by the cascade from their user.
    # No relationship: lazy loading it in async code raises MissingGreenlet.
    parent_id: Mapped[int | None] = mapped_column()

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_user_category_name"),
        UniqueConstraint("user_id", "id", name="uq_user_category_id"),
        ForeignKeyConstraint(
            ["user_id", "parent_id"],
            ["categories.user_id", "categories.id"],
            name="fk_user_category_parent",
        ),
        CheckConstraint("parent_id <> id", name="check_category_not_own_parent"),
        Index("ix_categories_user_id", "user_id"),
        Index("ix_categories_parent_id", "parent_id"),
    )
