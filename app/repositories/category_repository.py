from datetime import datetime

from sqlalchemy import (
    ColumnElement,
    Select,
    SQLColumnExpression,
    exists,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import USABLE_CATEGORY_TYPES, Budget, Category, CategoryType, TransactionType
from app.schemas import CategoryStatus


def is_category_or_its_subcategory(
    category_id: int | SQLColumnExpression[int],
) -> ColumnElement[bool]:
    """Whether a categories row is the given category or one of its subcategories.

    Archived subcategories match too: their history counts towards the parent. The id may be a
    column, e.g. Budget.category_id, which correlates the condition with the outer query.
    """
    return or_(Category.id == category_id, Category.parent_id == category_id)


def category_with_subcategories_ids(
    category_id: int | SQLColumnExpression[int],
) -> Select[tuple[int]]:
    """Ids of the given category and its subcategories, archived ones too, for an IN filter."""
    return select(Category.id).where(is_category_or_its_subcategory(category_id))


class CategoryRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, category_id: int) -> Category | None:
        return (
            await self.session.execute(select(Category).where(Category.id == category_id))
        ).scalar_one_or_none()

    async def get_by_ids(self, category_ids: set[int]) -> list[Category]:
        if not category_ids:
            return []

        result = await self.session.execute(select(Category).where(Category.id.in_(category_ids)))

        return list(result.scalars().all())

    async def get_by_ids_for_update(self, category_ids: set[int], user_id: int) -> list[Category]:
        """Lock the user's categories among the ids, in id order.

        One ordered statement keeps two callers locking overlapping sets from deadlocking. Other
        users' rows are neither locked nor returned, so they look like missing ones.
        populate_existing makes a category already loaded in the session take the values the lock
        has just waited for, not the ones it was loaded with.
        """
        if not category_ids:
            return []

        result = await self.session.execute(
            select(Category)
            .where(Category.id.in_(category_ids), Category.user_id == user_id)
            .order_by(Category.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        return list(result.scalars().all())

    async def get_with_subcategories_for_update(
        self, category_id: int, user_id: int
    ) -> list[Category]:
        """Lock the user's category and all its subcategories, archived ones too, in id order.

        One ordered statement takes the locks in the same order as get_by_ids_for_update, so
        archiving a parent cannot deadlock with a request that locks one of its subcategories
        together with the parent. Other users' rows are neither locked nor returned.
        populate_existing makes a category already loaded in the session take the values the
        lock has just waited for.
        """
        result = await self.session.execute(
            select(Category)
            .where(is_category_or_its_subcategory(category_id), Category.user_id == user_id)
            .order_by(Category.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        return list(result.scalars().all())

    async def has_subcategories(self, category_id: int) -> bool:
        return (
            await self.session.execute(select(exists().where(Category.parent_id == category_id)))
        ).scalar_one()

    async def has_budgets(self, category_id: int) -> bool:
        """Whether a budget sits on the category or on any of its subcategories."""
        category_ids = category_with_subcategories_ids(category_id)

        return (
            await self.session.execute(select(exists().where(Budget.category_id.in_(category_ids))))
        ).scalar_one()

    async def set_subcategories_type(self, parent_id: int, category_type: CategoryType) -> None:
        """Give every subcategory, archived ones too, the type of its parent."""
        await self.session.execute(
            update(Category)
            .where(Category.parent_id == parent_id)
            .values(type=category_type)
            .execution_options(synchronize_session="fetch")
        )

    async def get_by_user(
        self,
        user_id: int,
        status: CategoryStatus = CategoryStatus.ACTIVE,
        limit: int = 200,
        offset: int = 0,
        *,
        usable_for: TransactionType | None = None,
    ) -> list[Category]:
        query = select(Category).where(Category.user_id == user_id)

        if status == CategoryStatus.ACTIVE:
            query = query.where(Category.archived_at.is_(None))

        elif status == CategoryStatus.ARCHIVED:
            query = query.where(Category.archived_at.is_not(None))

        if usable_for is not None:
            query = query.where(Category.type.in_(USABLE_CATEGORY_TYPES[usable_for]))

        query = query.order_by(Category.name).offset(offset).limit(limit)

        result = await self.session.execute(query)

        return list(result.scalars().all())

    async def get_by_user_and_name(self, user_id: int, name: str) -> Category | None:
        return (
            await self.session.execute(
                select(Category).where(Category.user_id == user_id).where(Category.name == name)
            )
        ).scalar_one_or_none()

    async def add_all(self, categories: list[Category]) -> list[Category]:
        self.session.add_all(categories)

        await self.session.flush()

        return categories

    async def add(self, category: Category) -> Category:
        self.session.add(category)
        await self.session.flush()

        return category

    async def update(self, category: Category) -> Category:
        await self.session.flush()

        return category

    async def archive(self, category: Category, archived_at: datetime) -> None:
        category.archived_at = archived_at

        await self.session.flush()

    async def archive_active_subcategories(self, parent_id: int, archived_at: datetime) -> None:
        """Archive the active subcategories with the given time; archived ones keep their own."""
        await self.session.execute(
            update(Category)
            .where(Category.parent_id == parent_id, Category.archived_at.is_(None))
            .values(archived_at=archived_at)
            .execution_options(synchronize_session="fetch")
        )

    async def restore_subcategories_archived_at(
        self, parent_id: int, archived_at: datetime
    ) -> None:
        """Restore the subcategories archived at exactly the given time, i.e. with their parent."""
        await self.session.execute(
            update(Category)
            .where(Category.parent_id == parent_id, Category.archived_at == archived_at)
            .values(archived_at=None)
            .execution_options(synchronize_session="fetch")
        )

    async def restore(self, category: Category) -> None:
        category.archived_at = None

        await self.session.flush()
