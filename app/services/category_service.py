from datetime import UTC, datetime

import structlog

from app.core import UnitOfWork
from app.core.error_codes import ErrorCode, FieldErrorCode
from app.core.exceptions import (
    FieldError,
    NotAllowedActionException,
    NotFoundException,
    ValidationException,
    ValueExistsException,
)
from app.models import USABLE_CATEGORY_TYPES, Category, CategoryType, TransactionType
from app.repositories import CategoryRepository
from app.schemas import CategoryCreate, CategoryResponse, CategoryStatus, CategoryUpdate, Page
from app.services import validators

logger = structlog.get_logger()

CATEGORY_OWN_PARENT_MESSAGE = "Category cannot be its own parent"
CATEGORY_NESTING_TOO_DEEP_MESSAGE = "Categories can be nested one level deep only"
CATEGORY_PARENT_TYPE_MISMATCH_MESSAGE = "Category type must match the type of its parent"
CATEGORY_PARENT_ARCHIVED_MESSAGE = "Category cannot be restored while its parent is archived"
CATEGORY_BUDGET_TYPE_MESSAGE = (
    "Category type cannot change to one unfit for expenses while a budget uses the category "
    "or its subcategories"
)


class CategoryService:
    def __init__(self, category_repository: CategoryRepository, unit_of_work: UnitOfWork):
        self.category_repository = category_repository
        self.unit_of_work = unit_of_work

    async def create_category(
        self,
        data: CategoryCreate,
        user_id: int,
    ) -> CategoryResponse:
        if await self.category_repository.get_by_user_and_name(user_id, data.name):
            raise ValueExistsException("Category with this name exists", loc=("name",))

        if data.parent_id is not None:
            # Held until the commit: the parent cannot be moved under another category, or have
            # its type changed, while the subcategory is being added to it.
            await self.category_repository.get_by_ids_for_update({data.parent_id}, user_id)

            await self._validate_parent(
                user_id, data.parent_id, data.type, allow_archived_parent=False
            )

        new_category = Category(
            name=data.name,
            type=data.type,
            parent_id=data.parent_id,
            user_id=user_id,
        )

        created_category = await self.category_repository.add(new_category)

        await self.unit_of_work.commit()

        logger.info("category_create_success", user_id=user_id, category_id=created_category.id)

        return CategoryResponse.model_validate(created_category)

    async def get_user_categories(
        self,
        user_id: int,
        status: CategoryStatus = CategoryStatus.ACTIVE,
        limit: int = 200,
        offset: int = 0,
        *,
        usable_for: TransactionType | None = None,
    ) -> Page[CategoryResponse]:
        rows = await self.category_repository.get_by_user(
            user_id, status, limit + 1, offset, usable_for=usable_for
        )

        has_more = len(rows) > limit
        categories = rows[:limit]

        return Page(
            items=[CategoryResponse.model_validate(cat) for cat in categories],
            limit=limit,
            offset=offset,
            has_more=has_more,
        )

    async def update_category(
        self,
        category_id: int,
        data: CategoryUpdate,
        user_id: int,
    ) -> CategoryResponse:
        if data.parent_id == category_id:
            raise ValidationException(
                errors=[
                    FieldError(
                        loc=("parent_id",),
                        code=FieldErrorCode.MUST_DIFFER,
                        detail=CATEGORY_OWN_PARENT_MESSAGE,
                    )
                ]
            )

        # One statement, ids in order: two requests that share a category, in whatever role,
        # queue up instead of both passing the checks below. The category is locked even
        # without a parent, because adding a subcategory to it locks it as the parent.
        locked_ids = {category_id} if data.parent_id is None else {category_id, data.parent_id}
        locked_categories = {
            category.id: category
            for category in await self.category_repository.get_by_ids_for_update(
                locked_ids, user_id
            )
        }
        existing_category = locked_categories.get(category_id)

        if existing_category is None:
            # The lock skips other users' rows, so a foreign category looks missing; the log is
            # the only place that still tells the two apart
            if await self.category_repository.get_by_id(category_id) is not None:
                logger.warning(
                    "category_permission_denied", user_id=user_id, category_id=category_id
                )

            raise NotFoundException("Category not found")

        duplicate = await self.category_repository.get_by_user_and_name(user_id, data.name)

        if duplicate and duplicate.id != category_id:
            raise ValueExistsException("Category with this name exists", loc=("name",))

        # Only after the lock: a subcategory added a moment ago has committed by now, and none can
        # appear until this request commits
        has_subcategories = await self.category_repository.has_subcategories(category_id)

        if data.parent_id is not None:
            await self._validate_parent(
                user_id,
                data.parent_id,
                data.type,
                allow_archived_parent=data.parent_id == existing_category.parent_id,
            )

            if has_subcategories:
                raise NotAllowedActionException(
                    CATEGORY_NESTING_TOO_DEEP_MESSAGE,
                    code=ErrorCode.NESTING_TOO_DEEP,
                    loc=("parent_id",),
                )

        type_changed = data.type != existing_category.type

        if (
            type_changed
            and data.type not in USABLE_CATEGORY_TYPES[TransactionType.EXPENSE]
            and await self.category_repository.has_budgets(category_id)
        ):
            raise NotAllowedActionException(
                CATEGORY_BUDGET_TYPE_MESSAGE, code=ErrorCode.TYPE_MISMATCH, loc=("type",)
            )

        existing_category.name = data.name
        existing_category.type = data.type
        existing_category.parent_id = data.parent_id

        if type_changed and has_subcategories:
            await self.category_repository.set_subcategories_type(category_id, data.type)

        updated_category = await self.category_repository.update(existing_category)

        await self.unit_of_work.commit()

        logger.info("category_update_success", user_id=user_id, category_id=updated_category.id)

        return CategoryResponse.model_validate(updated_category)

    async def _validate_parent(
        self,
        user_id: int,
        parent_id: int,
        category_type: CategoryType,
        *,
        allow_archived_parent: bool,
    ) -> None:
        """Checks that hold for a new parent, whether the subcategory is new or moved.

        Types are compared for equality, not through USABLE_CATEGORY_TYPES: that table is about
        the direction of a transaction, not about a hierarchy. The caller has locked the parent.
        """
        parent = await validators.validate_category(
            self.category_repository,
            user_id,
            parent_id,
            allow_archived=allow_archived_parent,
            loc=("parent_id",),
        )

        assert parent is not None

        if parent.parent_id is not None:
            raise NotAllowedActionException(
                CATEGORY_NESTING_TOO_DEEP_MESSAGE,
                code=ErrorCode.NESTING_TOO_DEEP,
                loc=("parent_id",),
            )

        if parent.type != category_type:
            raise NotAllowedActionException(
                CATEGORY_PARENT_TYPE_MISMATCH_MESSAGE,
                code=ErrorCode.TYPE_MISMATCH,
                loc=("parent_id",),
            )

    async def _lock_with_subcategories(self, category_id: int, user_id: int) -> Category:
        """Lock the category with its subcategories and return the category.

        The locks are held until the commit and are taken in id order, the same order
        update_category uses, so the two cannot deadlock over a parent and its subcategory.
        """
        locked_categories = await self.category_repository.get_with_subcategories_for_update(
            category_id, user_id
        )
        existing_category = next(
            (category for category in locked_categories if category.id == category_id), None
        )

        if existing_category is None:
            # The lock skips other users' rows, so a foreign category looks missing; the log is
            # the only place that still tells the two apart
            if await self.category_repository.get_by_id(category_id) is not None:
                logger.warning(
                    "category_permission_denied", user_id=user_id, category_id=category_id
                )

            raise NotFoundException("Category not found")

        return existing_category

    async def archive_category(self, category_id: int, user_id: int) -> None:
        existing_category = await self._lock_with_subcategories(category_id, user_id)

        if existing_category.archived_at:
            raise NotAllowedActionException("Category is archived", code=ErrorCode.ALREADY_IN_STATE)

        archived_at = datetime.now(UTC)

        await self.category_repository.archive(existing_category, archived_at)
        # A separate statement after the lock: a subcategory added while the lock was awaited has
        # committed by now and is archived too
        await self.category_repository.archive_active_subcategories(category_id, archived_at)

        await self.unit_of_work.commit()

        logger.info("category_archive_success", user_id=user_id, category_id=existing_category.id)

    async def restore_category(self, category_id: int, user_id: int) -> CategoryResponse:
        existing_category = await self._lock_with_subcategories(category_id, user_id)

        if not existing_category.archived_at:
            raise NotAllowedActionException(
                "Category is not archived", code=ErrorCode.ALREADY_IN_STATE
            )

        if existing_category.parent_id is not None:
            # Read without a lock: archiving the parent waits for this subcategory's row and then
            # archives the restored subcategory together with the parent
            parent = await self.category_repository.get_by_id(existing_category.parent_id)

            assert parent is not None

            if parent.archived_at:
                raise NotAllowedActionException(
                    CATEGORY_PARENT_ARCHIVED_MESSAGE, code=ErrorCode.ARCHIVED
                )

        else:
            # Archiving a parent gives it and its active subcategories one shared time, so equality
            # picks exactly the subcategories archived with it; ones archived earlier stay archived.
            # Runs before restore, which clears the parent's time.
            await self.category_repository.restore_subcategories_archived_at(
                category_id, existing_category.archived_at
            )

        await self.category_repository.restore(existing_category)

        await self.unit_of_work.commit()

        logger.info("category_restore_success", user_id=user_id, category_id=existing_category.id)

        return CategoryResponse.model_validate(existing_category)
