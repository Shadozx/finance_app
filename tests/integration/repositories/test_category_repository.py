from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Budget, Category, CategoryType, Currency, TransactionType, User
from app.repositories import BudgetRepository, CategoryRepository, UserRepository
from app.schemas import CategoryStatus

RENAMED_NAME = "Renamed while locked"
# Above any id the sequences reach in a run: 999 can belong to a default category by then
UNKNOWN_CATEGORY_ID = 2_147_483_647
UNKNOWN_USER_ID = 2_147_483_647
OTHER_USER_EMAIL = "other@test.com"
OTHER_USERNAME = "other"


@pytest.fixture
async def archived_category(category_repository: CategoryRepository, user: User):
    category = Category(
        type=CategoryType.ANY,
        name="Archived Category",
        user_id=user.id,
        archived_at=datetime(2020, 1, 1, tzinfo=UTC),
    )
    return await category_repository.add(category)


@pytest.fixture
async def child_category(category_repository: CategoryRepository, category: Category):
    return await category_repository.add(
        Category(
            type=category.type,
            name="Child",
            user_id=category.user_id,
            parent_id=category.id,
        )
    )


@pytest.fixture
async def archived_child_category(category_repository: CategoryRepository, category: Category):
    return await category_repository.add(
        Category(
            type=category.type,
            name="Archived child",
            user_id=category.user_id,
            parent_id=category.id,
            archived_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
    )


@pytest.fixture
async def other_user(test_session: AsyncSession):
    return await UserRepository(test_session).add(
        User(email=OTHER_USER_EMAIL, username=OTHER_USERNAME, hashed_password="hashed")
    )


def make_budget(category: Category, currency: Currency) -> Budget:
    return Budget(
        name="Food July",
        amount=Decimal("5000.00"),
        currency_code=currency.code,
        category_id=category.id,
        user_id=category.user_id,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 31),
    )


@pytest.fixture
async def categories_for_ordering(
    category_repository: CategoryRepository,
    user: User,
):
    active_names = ("Transport", "Food")
    archived_names = ("Salary", "Auto")

    for name in active_names:
        await category_repository.add(Category(type=CategoryType.ANY, name=name, user_id=user.id))

    for name in archived_names:
        category = await category_repository.add(
            Category(type=CategoryType.ANY, name=name, user_id=user.id)
        )
        await category_repository.archive(category)


@pytest.fixture
async def categories_by_type(
    category_repository: CategoryRepository,
    user: User,
):
    typed_names = (
        ("Food", CategoryType.EXPENSE),
        ("Salary", CategoryType.INCOME),
        ("Gifts", CategoryType.ANY),
    )

    for name, category_type in typed_names:
        await category_repository.add(Category(type=category_type, name=name, user_id=user.id))


class TestAdd:
    async def test_add(
        self,
        category_repository: CategoryRepository,
        user: User,
    ):
        new_category = Category(
            type=CategoryType.ANY,
            name="Salary",
            user_id=user.id,
        )

        created_category = await category_repository.add(new_category)

        assert created_category.id is not None
        assert created_category.name == new_category.name
        assert created_category.user_id == new_category.user_id

    async def test_add_duplicate_name_same_user(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        duplicate_category = Category(
            type=CategoryType.ANY,
            name=category.name,
            user_id=category.user_id,
        )

        with pytest.raises(IntegrityError):
            await category_repository.add(duplicate_category)

    async def test_add_child_persists_parent_id(
        self, category_repository: CategoryRepository, category: Category, child_category: Category
    ):
        found_category = await category_repository.get_by_id(child_category.id)

        assert found_category.parent_id == category.id

    async def test_add_unknown_parent_raises_integrity_error(
        self, category_repository: CategoryRepository, user: User
    ):
        orphan = Category(
            type=CategoryType.ANY,
            name="Orphan",
            user_id=user.id,
            parent_id=UNKNOWN_CATEGORY_ID,
        )

        with pytest.raises(IntegrityError):
            await category_repository.add(orphan)


class TestUserDeletion:
    async def test_user_deletion_removes_parent_and_child_categories(
        self,
        test_session: AsyncSession,
        user: User,
        category: Category,
        child_category: Category,
    ):
        await test_session.execute(delete(User).where(User.id == user.id))

        remaining = (
            (await test_session.execute(select(Category.id).where(Category.user_id == user.id)))
            .scalars()
            .all()
        )

        assert remaining == []


class TestAddAll:
    async def test_add_all(
        self,
        category_repository: CategoryRepository,
        user: User,
    ):
        expected_categories = [
            Category(type=CategoryType.EXPENSE, name="Food", user_id=user.id),
            Category(type=CategoryType.INCOME, name="Salary", user_id=user.id),
        ]

        created_categories = await category_repository.add_all(expected_categories)

        assert created_categories == expected_categories
        assert all(category.id is not None for category in created_categories)

        found_categories = await category_repository.get_by_user(user.id)

        assert {
            (category.name, category.type, category.user_id) for category in found_categories
        } == {
            ("Food", CategoryType.EXPENSE, user.id),
            ("Salary", CategoryType.INCOME, user.id),
        }


class TestGetById:
    async def test_get_by_id(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        found_category = await category_repository.get_by_id(category.id)

        assert found_category.id == category.id
        assert found_category.name == category.name

    async def test_get_by_id_not_found(self, category_repository: CategoryRepository):
        found_category = await category_repository.get_by_id(999)

        assert found_category is None


class TestGetByIdsForUpdate:
    async def test_get_by_ids_for_update_orders_by_id(
        self,
        category_repository: CategoryRepository,
        category: Category,
        child_category: Category,
    ):
        found_categories = await category_repository.get_by_ids_for_update(
            {child_category.id, category.id}, category.user_id
        )

        assert [found.id for found in found_categories] == sorted([category.id, child_category.id])

    async def test_get_by_ids_for_update_loaded_category_returns_fresh_values(
        self,
        test_session: AsyncSession,
        category_repository: CategoryRepository,
        category: Category,
    ):
        loaded_category = await category_repository.get_by_id(category.id)
        await test_session.execute(
            update(Category)
            .where(Category.id == category.id)
            .values(name=RENAMED_NAME)
            .execution_options(synchronize_session=False)
        )

        (locked_category,) = await category_repository.get_by_ids_for_update(
            {category.id}, category.user_id
        )

        assert locked_category is loaded_category
        assert locked_category.name == RENAMED_NAME

    async def test_get_by_ids_for_update_excludes_unknown_ids(
        self, category_repository: CategoryRepository, category: Category
    ):
        found_categories = await category_repository.get_by_ids_for_update(
            {category.id, UNKNOWN_CATEGORY_ID}, category.user_id
        )

        assert [found.id for found in found_categories] == [category.id]

    async def test_get_by_ids_for_update_other_users_category_returns_empty_list(
        self, category_repository: CategoryRepository, category: Category, other_user: User
    ):
        found_categories = await category_repository.get_by_ids_for_update(
            {category.id}, other_user.id
        )

        assert found_categories == []

    async def test_get_by_ids_for_update_empty_ids_returns_empty_list(
        self, category_repository: CategoryRepository
    ):
        assert await category_repository.get_by_ids_for_update(set(), UNKNOWN_USER_ID) == []


class TestHasChildren:
    async def test_has_children_with_child_returns_true(
        self,
        category_repository: CategoryRepository,
        category: Category,
        child_category: Category,
    ):
        assert await category_repository.has_children(category.id) is True

    async def test_has_children_with_archived_child_returns_true(
        self,
        category_repository: CategoryRepository,
        category: Category,
        archived_child_category: Category,
    ):
        assert await category_repository.has_children(category.id) is True

    async def test_has_children_without_children_returns_false(
        self, category_repository: CategoryRepository, category: Category
    ):
        assert await category_repository.has_children(category.id) is False

    async def test_has_children_of_a_child_returns_false(
        self, category_repository: CategoryRepository, child_category: Category
    ):
        assert await category_repository.has_children(child_category.id) is False


class TestHasBudgets:
    async def test_has_budgets_with_budget_on_category_returns_true(
        self,
        category_repository: CategoryRepository,
        budget_repository: BudgetRepository,
        category: Category,
        uah_currency: Currency,
    ):
        await budget_repository.add(make_budget(category, uah_currency))

        assert await category_repository.has_budgets(category.id) is True

    async def test_has_budgets_with_budget_on_child_returns_true(
        self,
        category_repository: CategoryRepository,
        budget_repository: BudgetRepository,
        category: Category,
        child_category: Category,
        uah_currency: Currency,
    ):
        await budget_repository.add(make_budget(child_category, uah_currency))

        assert await category_repository.has_budgets(category.id) is True

    async def test_has_budgets_child_with_budget_on_parent_returns_false(
        self,
        category_repository: CategoryRepository,
        budget_repository: BudgetRepository,
        category: Category,
        child_category: Category,
        uah_currency: Currency,
    ):
        await budget_repository.add(make_budget(category, uah_currency))

        assert await category_repository.has_budgets(child_category.id) is False

    async def test_has_budgets_with_budget_on_other_category_returns_false(
        self,
        category_repository: CategoryRepository,
        budget_repository: BudgetRepository,
        category: Category,
        uah_currency: Currency,
    ):
        other_category = await category_repository.add(
            Category(type=CategoryType.ANY, name="Other", user_id=category.user_id)
        )
        await budget_repository.add(make_budget(other_category, uah_currency))

        assert await category_repository.has_budgets(category.id) is False


class TestSetChildrenType:
    async def test_set_children_type_persists_type_of_active_and_archived_children(
        self,
        test_session: AsyncSession,
        category_repository: CategoryRepository,
        category: Category,
        child_category: Category,
        archived_child_category: Category,
    ):
        await category_repository.set_children_type(category.id, CategoryType.INCOME)

        assert child_category.type == CategoryType.INCOME
        assert archived_child_category.type == CategoryType.INCOME

        stored_types = (
            (
                await test_session.execute(
                    select(Category.type).where(Category.parent_id.is_not(None))
                )
            )
            .scalars()
            .all()
        )

        assert stored_types == [CategoryType.INCOME, CategoryType.INCOME]

    async def test_set_children_type_excludes_parent_and_other_parents_children(
        self,
        category_repository: CategoryRepository,
        category: Category,
        child_category: Category,
    ):
        other_parent = await category_repository.add(
            Category(type=CategoryType.ANY, name="Other parent", user_id=category.user_id)
        )
        other_child = await category_repository.add(
            Category(
                type=CategoryType.ANY,
                name="Other child",
                user_id=category.user_id,
                parent_id=other_parent.id,
            )
        )

        await category_repository.set_children_type(category.id, CategoryType.INCOME)

        assert category.type == CategoryType.ANY
        assert other_parent.type == CategoryType.ANY
        assert other_child.type == CategoryType.ANY

    async def test_set_children_type_excludes_other_users_categories(
        self,
        category_repository: CategoryRepository,
        category: Category,
        child_category: Category,
        other_user: User,
    ):
        other_user_category = await category_repository.add(
            Category(type=CategoryType.ANY, name="Other user category", user_id=other_user.id)
        )

        await category_repository.set_children_type(category.id, CategoryType.INCOME)

        assert other_user_category.type == CategoryType.ANY


class TestGetByUser:
    async def test_get_by_user_default_returns_active_categories(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        new_category = Category(
            type=CategoryType.ANY,
            name="Lunch",
            user_id=category.user_id,
        )

        await category_repository.add(new_category)

        categories = await category_repository.get_by_user(category.user_id)

        assert len(categories) == 2

        category_ids = {cat.id for cat in categories}

        assert category.id in category_ids
        assert new_category.id in category_ids
        assert all(cat.archived_at is None for cat in categories)

    @pytest.mark.parametrize(
        "status, expected_names",
        [
            (CategoryStatus.ACTIVE, ["Food", "Transport"]),
            (CategoryStatus.ARCHIVED, ["Auto", "Salary"]),
            (CategoryStatus.ALL, ["Auto", "Food", "Salary", "Transport"]),
        ],
    )
    async def test_get_by_user_ordered_by_name(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_for_ordering,
        status: CategoryStatus,
        expected_names: list[str],
    ):
        user_categories = await category_repository.get_by_user(user.id, status=status)

        assert [category.name for category in user_categories] == expected_names

    @pytest.mark.parametrize(
        "usable_for, expected_names",
        [
            (TransactionType.EXPENSE, ["Food", "Gifts"]),
            (TransactionType.INCOME, ["Gifts", "Salary"]),
        ],
    )
    async def test_get_by_user_usable_for_keeps_any_and_drops_the_opposite(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_by_type,
        usable_for: TransactionType,
        expected_names: list[str],
    ):
        user_categories = await category_repository.get_by_user(user.id, usable_for=usable_for)

        assert [category.name for category in user_categories] == expected_names

    async def test_get_by_user_usable_for_applies_within_archived(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_by_type,
    ):
        archived_expense = await category_repository.add(
            Category(type=CategoryType.EXPENSE, name="Rent", user_id=user.id)
        )
        archived_income = await category_repository.add(
            Category(type=CategoryType.INCOME, name="Bonus", user_id=user.id)
        )

        await category_repository.archive(archived_expense)
        await category_repository.archive(archived_income)

        user_categories = await category_repository.get_by_user(
            user.id, status=CategoryStatus.ARCHIVED, usable_for=TransactionType.EXPENSE
        )

        assert [category.name for category in user_categories] == [archived_expense.name]

    async def test_get_by_user_pagination_does_not_repeat_or_skip(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_for_ordering,
    ):
        page_size = 2

        first_page = await category_repository.get_by_user(
            user.id, status=CategoryStatus.ALL, limit=page_size, offset=0
        )
        second_page = await category_repository.get_by_user(
            user.id, status=CategoryStatus.ALL, limit=page_size, offset=page_size
        )
        all_categories = await category_repository.get_by_user(user.id, status=CategoryStatus.ALL)

        returned_names = [category.name for category in first_page + second_page]

        assert returned_names == [category.name for category in all_categories]

    async def test_get_by_user_pagination_limit(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_for_ordering,
    ):
        limit = 2

        user_categories = await category_repository.get_by_user(
            user.id, status=CategoryStatus.ALL, limit=limit
        )

        assert len(user_categories) == limit

    async def test_get_by_user_pagination_offset(
        self,
        category_repository: CategoryRepository,
        user: User,
        categories_for_ordering,
    ):
        offset = 2

        user_categories = await category_repository.get_by_user(
            user.id, status=CategoryStatus.ALL, offset=offset
        )

        assert [category.name for category in user_categories] == ["Salary", "Transport"]

    async def test_get_by_user_default_excludes_archived_categories(
        self,
        category_repository: CategoryRepository,
        category: Category,
        archived_category: Category,
    ):
        categories = await category_repository.get_by_user(category.user_id)

        assert len(categories) == 1
        assert categories[0].id == category.id
        assert categories[0].archived_at is None

    async def test_get_by_user_returns_empty_list(
        self,
        category_repository: CategoryRepository,
        user: User,
    ):
        categories = await category_repository.get_by_user(user.id)

        assert categories == []

    async def test_get_by_user_default_returns_only_own_categories(
        self,
        test_session: AsyncSession,
        category_repository: CategoryRepository,
        category: Category,
    ):
        other_user_repository = UserRepository(test_session)
        other_user = await other_user_repository.add(
            User(
                email="other@test.com",
                username="other",
                hashed_password="hashed",
            )
        )

        other_category = Category(
            type=CategoryType.ANY,
            name="Other User Category",
            user_id=other_user.id,
        )
        await category_repository.add(other_category)

        categories = await category_repository.get_by_user(category.user_id)

        assert len(categories) == 1
        assert categories[0].id == category.id
        assert categories[0].user_id == category.user_id

    async def test_get_by_user_usable_for_returns_only_own_categories(
        self,
        test_session: AsyncSession,
        category_repository: CategoryRepository,
        user: User,
        categories_by_type,
    ):
        other_user_repository = UserRepository(test_session)
        other_user = await other_user_repository.add(
            User(
                email="other@test.com",
                username="other",
                hashed_password="hashed",
            )
        )

        await category_repository.add(
            Category(type=CategoryType.EXPENSE, name="Other User Food", user_id=other_user.id)
        )

        user_categories = await category_repository.get_by_user(
            user.id, usable_for=TransactionType.EXPENSE
        )

        assert [category.name for category in user_categories] == ["Food", "Gifts"]
        assert all(category.user_id == user.id for category in user_categories)

    async def test_get_by_user_status_archived_returns_only_archived_categories(
        self,
        category_repository: CategoryRepository,
        category: Category,
        archived_category: Category,
    ):
        categories = await category_repository.get_by_user(
            category.user_id,
            status=CategoryStatus.ARCHIVED,
        )

        assert len(categories) == 1
        assert categories[0].id == archived_category.id
        assert categories[0].archived_at is not None

    async def test_get_by_user_status_all_returns_active_and_archived_categories(
        self,
        category_repository: CategoryRepository,
        category: Category,
        archived_category: Category,
    ):
        categories = await category_repository.get_by_user(
            category.user_id,
            status=CategoryStatus.ALL,
        )

        assert len(categories) == 2

        category_ids = {cat.id for cat in categories}

        assert category.id in category_ids
        assert archived_category.id in category_ids

    async def test_get_by_user_status_all_returns_only_own_categories(
        self,
        test_session: AsyncSession,
        category_repository: CategoryRepository,
        category: Category,
        archived_category: Category,
    ):
        other_user_repository = UserRepository(test_session)
        other_user = await other_user_repository.add(
            User(
                email="other@test.com",
                username="other",
                hashed_password="hashed",
            )
        )

        other_active_category = Category(
            type=CategoryType.ANY,
            name="Other Active Category",
            user_id=other_user.id,
        )
        await category_repository.add(other_active_category)

        other_archived_category = Category(
            type=CategoryType.ANY,
            name="Other Archived Category",
            user_id=other_user.id,
            archived_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
        await category_repository.add(other_archived_category)

        categories = await category_repository.get_by_user(
            category.user_id,
            status=CategoryStatus.ALL,
        )

        assert len(categories) == 2

        category_ids = {cat.id for cat in categories}

        assert category.id in category_ids
        assert archived_category.id in category_ids
        assert other_active_category.id not in category_ids
        assert other_archived_category.id not in category_ids


class TestGetByUserAndName:
    async def test_get_by_user_and_name(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        found_category = await category_repository.get_by_user_and_name(
            category.user_id, category.name
        )

        assert found_category.id == category.id
        assert found_category.name == category.name
        assert found_category.user_id == category.user_id

    async def test_get_by_user_and_name_finds_archived(
        self,
        category_repository: CategoryRepository,
        user: User,
        archived_category: Category,
    ):
        found_category = await category_repository.get_by_user_and_name(
            user.id, archived_category.name
        )

        assert found_category.id == archived_category.id
        assert found_category.name == archived_category.name
        assert found_category.user_id == archived_category.user_id

    async def test_get_by_user_and_name_not_found(
        self,
        category_repository: CategoryRepository,
        user: User,
    ):
        found_category = await category_repository.get_by_user_and_name(user.id, "wrong name")

        assert found_category is None


class TestArchive:
    async def test_archive(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        await category_repository.archive(category)

        archived_category = await category_repository.get_by_id(category.id)

        assert archived_category.id == category.id
        assert archived_category.name == category.name
        assert archived_category.archived_at is not None


class TestRestore:
    async def test_restore(
        self,
        category_repository: CategoryRepository,
        user: User,
        archived_category: Category,
    ):
        await category_repository.restore(archived_category)

        restored_category = await category_repository.get_by_id(archived_category.id)

        assert restored_category.id == archived_category.id
        assert restored_category.name == archived_category.name
        assert restored_category.archived_at is None


class TestUpdate:
    async def test_update(self, category_repository: CategoryRepository, category: Category):
        category.name = "updated_category"

        updated_category = await category_repository.update(category)

        assert updated_category.id == category.id
        assert updated_category.name == category.name

        found_category = await category_repository.get_by_id(category.id)
        assert found_category.name == category.name

    async def test_update_own_parent_raises_integrity_error(
        self,
        category_repository: CategoryRepository,
        category: Category,
    ):
        category.parent_id = category.id

        with pytest.raises(IntegrityError, match="check_category_not_own_parent"):
            await category_repository.update(category)
