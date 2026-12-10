from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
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

    # No ondelete: the default NO ACTION. A category row is deleted only by the cascade from its
    # user, one DELETE that removes parents and subcategories together, and a parent that is still
    # referenced is a bug to surface, not a thing to cascade or null out. Deleting a user with a
    # parent and its subcategory is covered by a repository test.
    # No relationship either: lazy loading it in async code raises MissingGreenlet.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_user_category_name"),
        CheckConstraint("parent_id <> id", name="check_category_not_own_parent"),
        Index("ix_categories_user_id", "user_id"),
        Index("ix_categories_parent_id", "parent_id"),
    )
