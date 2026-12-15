import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Account,
    AccountType,
    Budget,
    Category,
    CategoryType,
    Currency,
    Transaction,
    TransactionKind,
    TransactionSplit,
    TransactionType,
    User,
)
from app.repositories import (
    AccountRepository,
    BudgetRepository,
    CategoryRepository,
    TransactionRepository,
    TransactionSplitRepository,
    UserRepository,
)
from app.schemas import CategoryStatisticsFilters, StatisticsFilters, TransactionFilters
from tests.integration.helpers import UNKNOWN_ID
from tests.integration.repositories.helpers import make_transaction

# The period of TestGetSpentByBudgets.budget, so one expense serves every aggregation
PERIOD_START = date(2026, 7, 1)
PERIOD_END = date(2026, 7, 31)
EXPENSE_DATE = date(2026, 7, 10)
PARENT_EXPENSE = Decimal("100.00")
SUBCATEGORY_EXPENSE = Decimal("40.00")
# A split across the parent category, its subcategory and an unrelated category
PARENT_PART = Decimal("30.00")
SUBCATEGORY_PART = Decimal("50.00")
HOUSEHOLD_PART = Decimal("20.00")


async def add_expense(
    transaction_repository: TransactionRepository,
    account: Account,
    category_id: int | None,
    amount: Decimal,
) -> Transaction:
    return await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            amount=amount,
            currency_code=account.currency_code,
            category_id=category_id,
            user_id=account.user_id,
            account_id=account.id,
            date=EXPENSE_DATE,
        )
    )


async def add_split_expense(
    transaction_repository: TransactionRepository,
    transaction_split_repository: TransactionSplitRepository,
    account: Account,
    parts: dict[int, Decimal],
) -> Transaction:
    """An expense split into parts, category id -> amount; its own category stays empty."""
    split_transaction = await add_expense(
        transaction_repository, account, None, sum(parts.values(), Decimal("0"))
    )

    await transaction_split_repository.add_all(
        [
            TransactionSplit(
                transaction_id=split_transaction.id,
                category_id=category_id,
                amount=amount,
                settled_amount=amount,
            )
            for category_id, amount in parts.items()
        ]
    )

    return split_transaction


@pytest.fixture
async def household(category_repository: CategoryRepository, user: User):
    return await category_repository.add(
        Category(type=CategoryType.ANY, name="Household", user_id=user.id)
    )


@pytest.fixture
async def split_expense(
    transaction_repository: TransactionRepository,
    transaction_split_repository: TransactionSplitRepository,
    uah_account: Account,
    category: Category,
    subcategory: Category,
    household: Category,
):
    return await add_split_expense(
        transaction_repository,
        transaction_split_repository,
        uah_account,
        {category.id: PARENT_PART, subcategory.id: SUBCATEGORY_PART, household.id: HOUSEHOLD_PART},
    )


@pytest.fixture
async def transaction(
    transaction_repository: TransactionRepository,
    user: User,
    uah_account: Account,
    category: Category,
    uah_currency: Currency,
):
    return await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            description="Morning Coffee",
            amount=Decimal("100.00"),
            currency_code=uah_currency.code,
            category_id=category.id,
            user_id=user.id,
            account_id=uah_account.id,
            date=date(2025, 3, 1),
        )
    )


class TestAdd:
    async def test_add(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
    ):
        transaction = make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            description="Morning Coffee",
            amount=Decimal("100.00"),
            currency_code=uah_currency.code,
            category_id=category.id,
            user_id=user.id,
            account_id=uah_account.id,
            date=date(2025, 3, 1),
        )

        created_transaction = await transaction_repository.add(transaction)

        assert created_transaction.id is not None

        assert created_transaction.type == transaction.type
        assert created_transaction.description == transaction.description
        assert created_transaction.amount == transaction.amount
        assert created_transaction.currency_code == transaction.currency_code
        assert created_transaction.settled_amount == transaction.settled_amount
        assert created_transaction.settled_currency_code == transaction.settled_currency_code
        assert created_transaction.category_id == transaction.category_id
        assert created_transaction.user_id == transaction.user_id
        assert created_transaction.account_id == transaction.account_id
        assert created_transaction.date == transaction.date
        assert created_transaction.created_at is not None
        assert created_transaction.updated_at is not None


class TestGetById:
    async def test_get_by_id(
        self,
        transaction_repository: TransactionRepository,
        transaction: Transaction,
    ):
        found_transaction = await transaction_repository.get_by_id(transaction.id)

        assert found_transaction.id == transaction.id
        assert found_transaction.type == transaction.type
        assert found_transaction.user_id == transaction.user_id

    async def test_get_by_id_not_found(
        self,
        transaction_repository: TransactionRepository,
    ):
        found_transaction = await transaction_repository.get_by_id(UNKNOWN_ID)

        assert found_transaction is None


class TestGetByUser:
    async def test_get_by_user(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        transaction: Transaction,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="Foods",
                amount=Decimal("550.00"),
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2025, 3, 3),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("35000.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 1, 15),
            )
        )

        transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())

        assert len(transactions) == 3

        assert all(t.user_id == user.id for t in transactions)

    async def test_get_by_user_empty(
        self,
        test_session: AsyncSession,
        transaction_repository: TransactionRepository,
        user: User,
    ):
        transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())

        assert len(transactions) == 0

    async def test_get_by_user_returns_only_own(
        self,
        test_session: AsyncSession,
        transaction_repository: TransactionRepository,
        account_repository: AccountRepository,
        user: User,
        transaction: Transaction,
        usd_currency: Currency,
    ):
        other_user_repository = UserRepository(test_session)
        other_user = await other_user_repository.add(
            User(
                email="other@test.com",
                username="other",
                hashed_password="hashed",
            )
        )

        other_account = await account_repository.add(
            Account(
                name="Other user account",
                type=AccountType.BANK,
                currency_code=usd_currency.code,
                user_id=other_user.id,
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("50.00"),
                description="Netflix",
                currency_code=usd_currency.code,
                user_id=other_user.id,
                account_id=other_account.id,
                date=date(2026, 2, 15),
            )
        )

        transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())

        assert len(transactions) == 1

        assert transactions[0].id == transaction.id
        assert transactions[0].description == transaction.description
        assert transactions[0].user_id == transaction.user_id
        assert transactions[0].account_id == transaction.account_id

    async def test_get_by_user_ordered_by_date_desc(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        t_old = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Old",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 1, 1),
            )
        )

        t_new = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("200.00"),
                description="New",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        t_mid = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("150.00"),
                description="Mid",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 2, 1),
            )
        )

        transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())

        assert transactions[0].id == t_new.id  # March
        assert transactions[1].id == t_mid.id  # February
        assert transactions[2].id == t_old.id  # January


@pytest.fixture
async def transactions(
    transaction_repository: TransactionRepository,
    user: User,
    uah_account: Account,
    usd_account: Account,
    uah_currency: Currency,
    usd_currency: Currency,
    category: Category,
):
    t1 = await transaction_repository.add(
        make_transaction(
            type=TransactionType.INCOME,
            kind=TransactionKind.REGULAR,
            amount=Decimal("10000.00"),
            description="Salary",
            currency_code=usd_currency.code,
            user_id=user.id,
            category_id=category.id,
            account_id=usd_account.id,
            date=date(2026, 1, 15),
        )
    )

    t2 = await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            amount=Decimal("150.00"),
            description="Coffee",
            currency_code=uah_currency.code,
            user_id=user.id,
            category_id=category.id,
            account_id=uah_account.id,
            date=date(2026, 2, 10),
        )
    )

    t3 = await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            amount=Decimal("50.00"),
            description="Netflix",
            currency_code=usd_currency.code,
            user_id=user.id,
            category_id=None,
            account_id=usd_account.id,
            date=date(2026, 2, 15),
        )
    )

    t4 = await transaction_repository.add(
        make_transaction(
            type=TransactionType.INCOME,
            kind=TransactionKind.REGULAR,
            amount=Decimal("500.00"),
            description="Freelance",
            currency_code=usd_currency.code,
            user_id=user.id,
            category_id=None,
            account_id=usd_account.id,
            date=date(2026, 3, 1),
        )
    )

    t5 = await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.REGULAR,
            amount=Decimal("200.00"),
            description="Lunch",
            currency_code=uah_currency.code,
            user_id=user.id,
            category_id=category.id,
            account_id=uah_account.id,
            date=date(2026, 3, 10),
        )
    )

    return [t1, t2, t3, t4, t5]


class TestPagination:
    async def test_pagination_is_deterministic_for_transactions_on_same_date(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        transaction_date = date(2026, 3, 15)
        created = [
            await transaction_repository.add(
                make_transaction(
                    type=TransactionType.EXPENSE,
                    kind=TransactionKind.REGULAR,
                    amount=Decimal("100.00"),
                    description=f"Transaction {index}",
                    currency_code=uah_currency.code,
                    user_id=user.id,
                    account_id=uah_account.id,
                    date=transaction_date,
                )
            )
            for index in range(5)
        ]

        first_page_size = 2
        second_page_size = 3

        first_page = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), limit=first_page_size
        )
        last_of_first_page = first_page[-1]
        second_page = await transaction_repository.get_by_user(
            user.id,
            TransactionFilters(),
            limit=second_page_size,
            after=(last_of_first_page.date, last_of_first_page.id),
        )

        returned_ids = [transaction.id for transaction in first_page + second_page]
        expected_ids = sorted((transaction.id for transaction in created), reverse=True)

        assert returned_ids == expected_ids

    async def test_pagination_limit(
        self, transaction_repository: TransactionRepository, user: User, transactions
    ):
        limit = 2
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), limit=limit
        )

        assert len(user_transactions) == limit

    async def test_pagination_after_position(
        self, transaction_repository: TransactionRepository, user: User, transactions
    ):
        all_transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())
        skipped = 2
        boundary = all_transactions[skipped - 1]

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), after=(boundary.date, boundary.id)
        )

        assert [t.id for t in user_transactions] == [t.id for t in all_transactions[skipped:]]

    async def test_pagination_after_position_excludes_the_boundary_row(
        self, transaction_repository: TransactionRepository, user: User, transactions
    ):
        all_transactions = await transaction_repository.get_by_user(user.id, TransactionFilters())
        boundary = all_transactions[0]

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), after=(boundary.date, boundary.id)
        )

        assert boundary.id not in {t.id for t in user_transactions}

    async def test_pagination_after_position_of_a_deleted_row(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        transaction_date = date(2026, 3, 15)
        created = [
            await transaction_repository.add(
                make_transaction(
                    type=TransactionType.EXPENSE,
                    kind=TransactionKind.REGULAR,
                    amount=Decimal("100.00"),
                    description=f"Transaction {index}",
                    currency_code=uah_currency.code,
                    user_id=user.id,
                    account_id=uah_account.id,
                    date=transaction_date,
                )
            )
            for index in range(3)
        ]
        newest, middle, oldest = sorted(created, key=lambda t: t.id, reverse=True)
        position = (middle.date, middle.id)

        await transaction_repository.delete(middle)
        await transaction_repository.session.flush()

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), after=position
        )

        assert [t.id for t in user_transactions] == [oldest.id]

    async def test_pagination_after_position_compares_date_before_id(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        # The older row gets the larger id: a comparison on id alone would put it before the
        # boundary, a per-column comparison would drop it
        newer_date = date(2026, 3, 20)
        older_date = date(2026, 3, 10)
        newer = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Newer date, smaller id",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=newer_date,
            )
        )
        older = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Older date, larger id",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                date=older_date,
            )
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(), after=(newer.date, newer.id)
        )

        assert older.id > newer.id
        assert [t.id for t in user_transactions] == [older.id]


class TestFilters:
    async def test_filter_by_type(
        self, transaction_repository: TransactionRepository, user: User, transactions
    ):
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(type=TransactionType.EXPENSE)
        )

        assert len(user_transactions) == 3

        assert all(t.type == TransactionType.EXPENSE for t in user_transactions)

    async def test_filter_by_currency_code(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        uah_currency: Currency,
    ):
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(currency_code=uah_currency.code)
        )

        assert len(user_transactions) == 2
        assert all(t.currency_code == uah_currency.code for t in user_transactions)

    async def test_filter_by_category_id(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        category: Category,
    ):
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert len(user_transactions) == 3

        assert all(t.category_id == category.id for t in user_transactions)

    async def test_filter_by_category_keeps_order(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        transaction_date = date(2026, 3, 15)

        created = [
            await transaction_repository.add(
                make_transaction(
                    type=TransactionType.EXPENSE,
                    kind=TransactionKind.REGULAR,
                    amount=Decimal("100.00"),
                    description=f"Transaction {index}",
                    currency_code=uah_currency.code,
                    user_id=user.id,
                    account_id=uah_account.id,
                    category_id=category.id,
                    date=transaction_date,
                )
            )
            for index in range(3)
        ]

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Uncategorized",
                currency_code=uah_currency.code,
                user_id=user.id,
                account_id=uah_account.id,
                category_id=None,
                date=transaction_date,
            )
        )

        filtered = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert [transaction.id for transaction in filtered] == sorted(
            (transaction.id for transaction in created), reverse=True
        )

    async def test_filter_by_date_range(
        self, transaction_repository: TransactionRepository, user: User, transactions
    ):
        start_date = date(2026, 1, 15)
        end_date = date(2026, 2, 15)

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(start_date=start_date, end_date=end_date)
        )

        assert len(user_transactions) == 3

        assert all((start_date <= t.date <= end_date) for t in user_transactions)

    async def test_filter_by_account_id(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        transactions,
    ):
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(account_id=uah_account.id)
        )

        assert len(user_transactions) == 2

        assert all(t.account_id == uah_account.id for t in user_transactions)

    async def test_filter_combined(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        uah_currency: Currency,
    ):
        user_transactions = await transaction_repository.get_by_user(
            user.id,
            TransactionFilters(currency_code=uah_currency.code, type=TransactionType.EXPENSE),
        )

        assert len(user_transactions) == 2

        assert all(
            t.type == TransactionType.EXPENSE and t.currency_code == uah_currency.code
            for t in user_transactions
        )

    async def test_filter_by_category_finds_split(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="ATB",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("800.00"),
                    settled_amount=Decimal("800.00"),
                ),
            ]
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert len(user_transactions) == 1

        assert user_transactions[0].id == split_transaction.id
        assert user_transactions[0].category_id is None
        assert user_transactions[0].amount == Decimal("1000.00")

    async def test_filter_by_category_skips_unrelated_splits(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="Unrelated",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("600.00"),
                    settled_amount=Decimal("600.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("400.00"),
                    settled_amount=Decimal("400.00"),
                ),
            ]
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert user_transactions == []

    async def test_filter_by_category_no_duplicates(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """Two lines of one receipt share a category: the transaction is still one row."""
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="Ice cream and pasta",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("600.00"),
                    settled_amount=Decimal("600.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("400.00"),
                    settled_amount=Decimal("400.00"),
                ),
            ]
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert len(user_transactions) == 1

        assert user_transactions[0].id == split_transaction.id

    async def test_filter_by_category_and_account(
        self,
        account_repository: AccountRepository,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """The category condition is an OR: it must not loosen the other filters."""
        second_account = await account_repository.add(
            Account(
                name="Second account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=user.id,
            )
        )

        wanted = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="Right account",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        unwanted = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="Wrong account",
                amount=Decimal("500.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=second_account.id,
                date=date(2026, 3, 1),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=wanted.id,
                    category_id=category.id,
                    amount=Decimal("400.00"),
                    settled_amount=Decimal("400.00"),
                ),
                TransactionSplit(
                    transaction_id=wanted.id,
                    category_id=None,
                    amount=Decimal("600.00"),
                    settled_amount=Decimal("600.00"),
                ),
                TransactionSplit(
                    transaction_id=unwanted.id,
                    category_id=category.id,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
                TransactionSplit(
                    transaction_id=unwanted.id,
                    category_id=None,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
            ]
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id,
            TransactionFilters(category_id=category.id, account_id=uah_account.id),
        )

        assert len(user_transactions) == 1

        assert user_transactions[0].id == wanted.id

    async def test_filter_by_category_and_date_range(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """Same guard for dates: a matching split does not pull in an out-of-range date."""
        in_range = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="March",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 3, 15),
            )
        )

        out_of_range = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="April",
                amount=Decimal("500.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 4, 15),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=in_range.id,
                    category_id=category.id,
                    amount=Decimal("400.00"),
                    settled_amount=Decimal("400.00"),
                ),
                TransactionSplit(
                    transaction_id=in_range.id,
                    category_id=None,
                    amount=Decimal("600.00"),
                    settled_amount=Decimal("600.00"),
                ),
                TransactionSplit(
                    transaction_id=out_of_range.id,
                    category_id=category.id,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
                TransactionSplit(
                    transaction_id=out_of_range.id,
                    category_id=None,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
            ]
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id,
            TransactionFilters(
                category_id=category.id,
                start_date=date(2026, 3, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(user_transactions) == 1

        assert user_transactions[0].id == in_range.id

    async def test_filter_by_category_includes_subcategory_transaction(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        subcategory_transaction = await add_expense(
            transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert [t.id for t in user_transactions] == [subcategory_transaction.id]

    async def test_filter_by_category_keeps_own_transactions_with_subcategories(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        parent_transaction = await add_expense(
            transaction_repository, uah_account, category.id, PARENT_EXPENSE
        )
        subcategory_transaction = await add_expense(
            transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert sorted(t.id for t in user_transactions) == sorted(
            [parent_transaction.id, subcategory_transaction.id]
        )

    async def test_filter_by_subcategory_skips_parent_transaction(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        subcategory_transaction = await add_expense(
            transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=subcategory.id)
        )

        assert [t.id for t in user_transactions] == [subcategory_transaction.id]

    async def test_filter_by_category_includes_archived_subcategory_transaction(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        archived_subcategory: Category,
    ):
        archived_subcategory_transaction = await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert [t.id for t in user_transactions] == [archived_subcategory_transaction.id]

    async def test_filter_by_category_lists_split_across_subcategory_once(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        category: Category,
        split_expense: Transaction,
    ):
        """Parts on the category and on its subcategory still make one row."""
        user_transactions = await transaction_repository.get_by_user(
            user.id, TransactionFilters(category_id=category.id)
        )

        assert [t.id for t in user_transactions] == [split_expense.id]


class TestUpdate:
    async def test_update(
        self, transaction_repository: TransactionRepository, transaction: Transaction
    ):
        created_at = transaction.created_at
        updated_at_old = transaction.updated_at

        transaction.amount = Decimal("155.00")

        updated_transaction = await transaction_repository.update(transaction)

        assert updated_transaction.id == transaction.id
        assert updated_transaction.amount == transaction.amount

        found_transaction = await transaction_repository.get_by_id(transaction.id)

        assert found_transaction.amount == transaction.amount
        assert found_transaction.created_at == created_at
        assert found_transaction.updated_at > updated_at_old


class TestDelete:
    async def test_delete(
        self, transaction_repository: TransactionRepository, transaction: Transaction
    ):
        await transaction_repository.delete(transaction)

        found_transaction = await transaction_repository.get_by_id(transaction.id)
        assert found_transaction is None


class TestGetSummary:
    async def test_get_summary(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        summary = await transaction_repository.get_summary(
            user.id, StatisticsFilters(start_date=date(2026, 1, 1), end_date=date(2026, 3, 31))
        )

        assert len(summary) == 3

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.EXPENSE)] == Decimal("350.00")
        assert totals[(usd_currency.code, TransactionType.EXPENSE)] == Decimal("50.00")
        assert totals[(usd_currency.code, TransactionType.INCOME)] == Decimal("10500.00")

        assert (uah_currency.code, TransactionType.INCOME) not in totals

    async def test_get_summary_empty(
        self,
        transaction_repository: TransactionRepository,
        user: User,
    ):
        summary = await transaction_repository.get_summary(
            user.id, StatisticsFilters(start_date=date(2026, 1, 1), end_date=date(2026, 3, 31))
        )

        assert len(summary) == 0

    async def test_get_summary_returns_only_own(
        self,
        account_repository: AccountRepository,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        user: User,
        transactions,
        usd_currency: Currency,
        uah_currency: Currency,
    ):
        other_user = await user_repository.add(
            User(
                email="otheruser@test.com",
                username="otheruser",
                hashed_password="hashed_password",
            )
        )

        other_account = await account_repository.add(
            Account(
                name="Other user account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("999.00"),
                description="Other user expense",
                currency_code=uah_currency.code,
                user_id=other_user.id,
                category_id=None,
                account_id=other_account.id,
                date=date(2026, 2, 20),
            )
        )

        summary = await transaction_repository.get_summary(
            user.id, StatisticsFilters(start_date=date(2026, 1, 1), end_date=date(2026, 3, 31))
        )

        assert len(summary) == 3

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.EXPENSE)] == Decimal("350.00")
        assert totals[(usd_currency.code, TransactionType.EXPENSE)] == Decimal("50.00")
        assert totals[(usd_currency.code, TransactionType.INCOME)] == Decimal("10500.00")

    async def test_get_summary_filter_by_date_range(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        usd_currency: Currency,
    ):
        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                currency_code=usd_currency.code,
                type=TransactionType.INCOME,
                start_date=date(2026, 1, 15),
                end_date=date(2026, 2, 15),
            ),
        )

        assert len(summary) == 1

        usd_income_summary = summary[0]

        assert usd_income_summary.type == TransactionType.INCOME
        assert usd_income_summary.currency_code == usd_currency.code
        assert usd_income_summary.total == Decimal("10000.00")

    async def test_get_summary_with_type_filter(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
                type=TransactionType.EXPENSE,
            ),
        )

        assert len(summary) == 2

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.EXPENSE)] == Decimal("350.00")
        assert totals[(usd_currency.code, TransactionType.EXPENSE)] == Decimal("50.00")

        assert (uah_currency.code, TransactionType.INCOME) not in totals
        assert (usd_currency.code, TransactionType.INCOME) not in totals

    async def test_get_summary_filter_by_category(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        transactions,
        category: Category,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("450.00"),
                description="Refund from a friend",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 3, 1),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("75.00"),
                description="Gym membership",
                currency_code=usd_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=usd_account.id,
                date=date(2026, 1, 20),
            )
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=date(2026, 1, 1), end_date=date(2026, 3, 31), category_id=category.id
            ),
        )

        assert len(summary) == 4

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.EXPENSE)] == Decimal("350.00")
        assert totals[(uah_currency.code, TransactionType.INCOME)] == Decimal("450.00")
        assert totals[(usd_currency.code, TransactionType.EXPENSE)] == Decimal("75.00")
        assert totals[(usd_currency.code, TransactionType.INCOME)] == Decimal("10000.00")

    async def test_get_summary_filter_by_category_counts_split_part(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        category: Category,
        household: Category,
    ):
        """A split transaction has no category of its own; its part in the category counts."""
        await add_split_expense(
            transaction_repository,
            transaction_split_repository,
            uah_account,
            {category.id: PARENT_PART, household.id: HOUSEHOLD_PART},
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=category.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): PARENT_PART
        }

    async def test_get_summary_filter_by_category_includes_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=category.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): SUBCATEGORY_EXPENSE
        }

    async def test_get_summary_filter_by_category_keeps_own_expenses_with_subcategories(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=category.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): PARENT_EXPENSE
            + SUBCATEGORY_EXPENSE
        }

    async def test_get_summary_filter_by_subcategory_skips_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=subcategory.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): SUBCATEGORY_EXPENSE
        }

    async def test_get_summary_filter_by_category_includes_archived_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        archived_subcategory: Category,
    ):
        await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=category.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): SUBCATEGORY_EXPENSE
        }

    async def test_get_summary_filter_by_category_sums_split_parts_with_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        split_expense: Transaction,
    ):
        """Each part on the category or its subcategory counts once; the Household part not."""
        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=PERIOD_START, end_date=PERIOD_END, category_id=category.id
            ),
        )

        assert {(row.currency_code, row.type): row.total for row in summary} == {
            (uah_account.currency_code, TransactionType.EXPENSE): PARENT_PART + SUBCATEGORY_PART
        }

    async def test_get_summary_excludes_adjustment(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.ADJUSTMENT,
                amount=Decimal("5000.00"),
                description="Opening balance",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.INCOME)] == Decimal("100.00")

    async def test_get_summary_excludes_transfer(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        group_id = uuid.uuid4()

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.TRANSFER,
                amount=Decimal("1000.00"),
                description="Transfer out",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                transfer_group_id=group_id,
                date=date(2026, 2, 11),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.TRANSFER,
                amount=Decimal("24.00"),
                description="Transfer in",
                currency_code=usd_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=usd_account.id,
                transfer_group_id=group_id,
                date=date(2026, 2, 11),
            )
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.INCOME)] == Decimal("100.00")

    async def test_get_summary_uses_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        """A USD purchase on a UAH card falls into the UAH group, by the settled amount."""
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="USD purchase on a UAH card",
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_currency_code=uah_currency.code,
                settled_amount=Decimal("1000.00"),
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.type): row.total for row in summary}

        assert totals[(uah_currency.code, TransactionType.EXPENSE)] == Decimal("1000.00")


class TestGetByCategory:
    async def test_get_by_category(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transactions,
        category: Category,
        uah_currency: Currency,
    ):
        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 2

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("350.00")
        assert totals[("UAH", category.id)].category_name == category.name
        assert totals[("USD", None)].total == Decimal("50.00")
        assert totals[("USD", None)].category_name is None

        assert ("UAH", None) not in totals
        assert ("USD", category.id) not in totals

    async def test_get_by_category_filter_by_category_id(
        self,
        category_repository: CategoryRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """The filter narrows to one category — categories created later must stay out."""
        later_category = await category_repository.add(
            Category(type=CategoryType.ANY, name="Household", user_id=user.id)
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Groceries",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("700.00"),
                description="Soap",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=later_category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
                category_id=category.id,
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[(uah_currency.code, category.id)].total == Decimal("300.00")

        assert (uah_currency.code, later_category.id) not in totals

    async def test_get_by_category_does_not_mix_types(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("10000.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 1, 15),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("300.00")

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.INCOME,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("10000.00")

    async def test_get_by_category_groups_uncategorized_together(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("250.00"),
                description="Ice cream",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 1, 15),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", None)].total == Decimal("350.00")
        assert totals[("UAH", None)].category_name is None
        assert totals[("UAH", None)].category_id is None

    async def test_get_by_category_returns_only_own(
        self,
        user_repository: UserRepository,
        account_repository: AccountRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        other_user = await user_repository.add(
            User(
                email="otheruser@test.com",
                username="otheruser",
                hashed_password="hashed_password",
            )
        )

        other_account = await account_repository.add(
            Account(
                name="Other user account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("999.00"),
                description="Other user expense",
                currency_code=uah_currency.code,
                user_id=other_user.id,
                category_id=None,
                account_id=other_account.id,
                date=date(2026, 2, 20),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("150.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("150.00")

    async def test_get_by_category_uses_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="USD purchase on a UAH card",
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_amount=Decimal("1000.00"),
                settled_currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[(uah_currency.code, category.id)].total == Decimal("1000.00")

    async def test_get_by_category_empty(
        self,
        transaction_repository: TransactionRepository,
        user: User,
    ):
        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 0

    async def test_get_by_category_excludes_adjustment(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.ADJUSTMENT,
                amount=Decimal("5000.00"),
                description="Opening balance",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("100.00")
        assert totals[("UAH", category.id)].category_name == category.name

    async def test_get_by_category_excludes_transfer(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.TRANSFER,
                amount=Decimal("5000.00"),
                description="Transfer out",
                currency_code=uah_currency.code,
                user_id=user.id,
                # category_id is intentionally not None: a real transfer has NULL here,
                # but then the row would be filtered out by category, not by kind —
                # and the test would stop guarding _counts_in_totals()
                category_id=category.id,
                account_id=uah_account.id,
                transfer_group_id=uuid.uuid4(),
                date=date(2026, 2, 10),
            )
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("100.00")
        assert totals[("UAH", category.id)].category_name == category.name

    async def test_get_by_category_spreads_split_across_categories(
        self,
        category_repository: CategoryRepository,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """A split receipt lands in its categories, not in the uncategorised bucket."""
        household = await category_repository.add(
            Category(type=CategoryType.ANY, name="Household", user_id=user.id)
        )

        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="ATB",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("800.00"),
                    settled_amount=Decimal("800.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=household.id,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 2

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("800.00")
        assert totals[("UAH", household.id)].total == Decimal("200.00")

        assert ("UAH", None) not in totals

    async def test_get_by_category_merges_repeated_split_category(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """Ice cream and pasta are two lines of one category: the report shows one row."""
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="Ice cream and pasta",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("600.00"),
                    settled_amount=Decimal("600.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("400.00"),
                    settled_amount=Decimal("400.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("1000.00")

    async def test_get_by_category_counts_uncategorised_split_part(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """An unsorted part of a receipt is uncategorised money, and the report says so."""
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="Partly sorted",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("700.00"),
                    settled_amount=Decimal("700.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 2

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("700.00")
        assert totals[("UAH", None)].total == Decimal("300.00")
        assert totals[("UAH", None)].category_name is None

    async def test_get_by_category_sums_plain_and_split_transactions(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """Both sources land in the same row, and neither is counted twice."""
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 5),
            )
        )

        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="ATB",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("800.00"),
                    settled_amount=Decimal("800.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("1100.00")
        assert totals[("UAH", None)].total == Decimal("200.00")

    async def test_get_by_category_keeps_split_currencies_apart(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
        category: Category,
    ):
        """Splits are grouped by the settled currency, so two accounts never blend."""
        uah_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="ATB",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        usd_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("40.00"),
                description="Lidl",
                currency_code=usd_currency.code,
                settled_currency_code=usd_currency.code,
                settled_amount=Decimal("40.00"),
                user_id=user.id,
                category_id=None,
                account_id=usd_account.id,
                date=date(2026, 2, 12),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=uah_transaction.id,
                    category_id=category.id,
                    amount=Decimal("800.00"),
                    settled_amount=Decimal("800.00"),
                ),
                TransactionSplit(
                    transaction_id=uah_transaction.id,
                    category_id=None,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
                TransactionSplit(
                    transaction_id=usd_transaction.id,
                    category_id=category.id,
                    amount=Decimal("30.00"),
                    settled_amount=Decimal("30.00"),
                ),
                TransactionSplit(
                    transaction_id=usd_transaction.id,
                    category_id=None,
                    amount=Decimal("10.00"),
                    settled_amount=Decimal("10.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        totals = {(row.currency_code, row.category_id): row for row in summary}

        assert totals[("UAH", category.id)].total == Decimal("800.00")
        assert totals[("USD", category.id)].total == Decimal("30.00")

    async def test_get_by_category_total_matches_summary(
        self,
        category_repository: CategoryRepository,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        category: Category,
    ):
        """Two independent queries must agree: every hryvnia is counted exactly once."""
        household = await category_repository.add(
            Category(type=CategoryType.ANY, name="Household", user_id=user.id)
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=category.id,
                account_id=uah_account.id,
                date=date(2026, 2, 5),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("150.00"),
                description="Unsorted",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 6),
            )
        )

        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="ATB",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("500.00"),
                    settled_amount=Decimal("500.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=household.id,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
            ]
        )

        summary = await transaction_repository.get_summary(
            user.id,
            StatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        by_category = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=date(2026, 1, 1),
                end_date=date(2026, 3, 31),
            ),
        )

        assert len(summary) == 1
        expense_total = summary[0].total

        assert expense_total == Decimal("1450.00")

        assert sum(row.total for row in by_category) == expense_total

    async def test_get_by_category_filter_by_category_includes_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
                category_id=category.id,
            ),
        )

        assert {row.category_id: row.total for row in summary} == {
            subcategory.id: SUBCATEGORY_EXPENSE
        }

    async def test_get_by_category_filter_by_category_keeps_own_row_with_subcategories(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
                category_id=category.id,
            ),
        )

        assert {row.category_id: row.total for row in summary} == {
            category.id: PARENT_EXPENSE,
            subcategory.id: SUBCATEGORY_EXPENSE,
        }

    async def test_get_by_category_filter_by_subcategory_skips_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
                category_id=subcategory.id,
            ),
        )

        assert {row.category_id: row.total for row in summary} == {
            subcategory.id: SUBCATEGORY_EXPENSE
        }

    async def test_get_by_category_filter_by_category_includes_archived_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        archived_subcategory: Category,
    ):
        await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
                category_id=category.id,
            ),
        )

        assert {row.category_id: row.total for row in summary} == {
            archived_subcategory.id: SUBCATEGORY_EXPENSE
        }

    async def test_get_by_category_filter_by_category_sums_split_parts_with_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        category: Category,
        subcategory: Category,
        split_expense: Transaction,
    ):
        """Parts on the category and its subcategory stay separate rows; Household is left out."""
        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
                category_id=category.id,
            ),
        )

        assert {row.category_id: row.total for row in summary} == {
            category.id: PARENT_PART,
            subcategory.id: SUBCATEGORY_PART,
        }

    async def test_get_by_category_subcategory_row_has_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE, start_date=PERIOD_START, end_date=PERIOD_END
            ),
        )

        rows = {row.category_id: row for row in summary}
        assert rows[subcategory.id].parent_id == category.id
        assert rows[subcategory.id].parent_name == category.name

    async def test_get_by_category_subcategory_only_returns_one_row_with_parent_name(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
    ):
        """The parent category has no expenses of its own, so only the join names it."""
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE, start_date=PERIOD_START, end_date=PERIOD_END
            ),
        )

        assert len(summary) == 1
        assert summary[0].category_id == subcategory.id
        assert summary[0].parent_id == category.id
        assert summary[0].parent_name == category.name

    async def test_get_by_category_top_level_category_has_no_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE, start_date=PERIOD_START, end_date=PERIOD_END
            ),
        )

        assert len(summary) == 1
        assert summary[0].category_id == category.id
        assert summary[0].parent_id is None
        assert summary[0].parent_name is None

    async def test_get_by_category_uncategorized_has_no_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
    ):
        await add_expense(transaction_repository, uah_account, None, PARENT_EXPENSE)

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE, start_date=PERIOD_START, end_date=PERIOD_END
            ),
        )

        assert len(summary) == 1
        assert summary[0].category_id is None
        assert summary[0].parent_id is None
        assert summary[0].parent_name is None

    async def test_get_by_category_archived_subcategory_has_parent(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        archived_subcategory: Category,
    ):
        await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        summary = await transaction_repository.get_by_category(
            user.id,
            CategoryStatisticsFilters(
                type=TransactionType.EXPENSE, start_date=PERIOD_START, end_date=PERIOD_END
            ),
        )

        assert len(summary) == 1
        assert summary[0].category_id == archived_subcategory.id
        assert summary[0].parent_id == category.id
        assert summary[0].parent_name == category.name


class TestGetSpentByBudgets:
    @pytest.fixture
    async def budget(
        self,
        budget_repository: BudgetRepository,
        user: User,
        category: Category,
        uah_currency: Currency,
    ):
        return await budget_repository.add(
            Budget(
                name="Food July",
                amount=Decimal("5000.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                start_date=PERIOD_START,
                end_date=PERIOD_END,
            )
        )

    @pytest.fixture
    async def budget_without_subcategories(
        self,
        budget_repository: BudgetRepository,
        budget: Budget,
    ):
        """Same category, currency and period as `budget`, counting the category alone."""
        return await budget_repository.add(
            Budget(
                name="Food July without subcategories",
                amount=budget.amount,
                currency_code=budget.currency_code,
                category_id=budget.category_id,
                user_id=budget.user_id,
                start_date=budget.start_date,
                end_date=budget.end_date,
                include_subcategories=False,
            )
        )

    async def test_get_spent_by_budgets_sums_budget_expenses(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("2000.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 5),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 20),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("3000.00")}

    async def test_get_spent_by_budgets_counts_split_parts(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("700.00"),
                    settled_amount=Decimal("700.00"),
                ),
            ]
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("300.00")}

    async def test_get_spent_by_budgets_counts_overlapping_budgets_separately(
        self,
        budget_repository: BudgetRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        vacation_budget = await budget_repository.add(
            Budget(
                name="Food vacation week",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                start_date=date(2026, 7, 10),
                end_date=date(2026, 7, 17),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("200.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 5),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget.id, vacation_budget.id]
        )

        assert spent == {
            budget.id: Decimal("300.00"),
            vacation_budget.id: Decimal("200.00"),
        }

    async def test_get_spent_by_budgets_ignores_transactions_outside_period(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("500.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 6, 30),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {}

    async def test_get_spent_by_budgets_ignores_other_currency(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        usd_account: Account,
        category: Category,
        usd_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("500.00"),
                currency_code=usd_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=usd_account.id,
                date=date(2026, 7, 12),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {}

    async def test_get_spent_by_budgets_ignores_income_and_non_regular_kinds(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 10),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("5000.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 11),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.ADJUSTMENT,
                amount=Decimal("700.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.TRANSFER,
                amount=Decimal("800.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                transfer_group_id=uuid.uuid4(),
                date=date(2026, 7, 13),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("100.00")}

    async def test_get_spent_by_budgets_skips_budgets_without_expenses(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        budget: Budget,
    ):
        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {}

    async def test_get_spent_by_budgets_returns_only_own(
        self,
        account_repository: AccountRepository,
        budget_repository: BudgetRepository,
        category_repository: CategoryRepository,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        other_user = await user_repository.add(
            User(email="other3@test.com", username="other3", hashed_password="hashed")
        )
        other_category = await category_repository.add(
            Category(type=CategoryType.ANY, name="Other food", user_id=other_user.id)
        )
        other_account = await account_repository.add(
            Account(
                name="Other account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )
        other_budget = await budget_repository.add(
            Budget(
                name="Other user budget",
                amount=Decimal("5000.00"),
                currency_code=uah_currency.code,
                category_id=other_category.id,
                user_id=other_user.id,
                start_date=date(2026, 7, 1),
                end_date=date(2026, 7, 31),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("500.00"),
                currency_code=uah_currency.code,
                category_id=other_category.id,
                user_id=other_user.id,
                account_id=other_account.id,
                date=date(2026, 7, 12),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget.id, other_budget.id]
        )

        assert spent == {budget.id: Decimal("100.00")}

    async def test_get_spent_by_budgets_returns_empty_for_no_ids(
        self,
        transaction_repository: TransactionRepository,
        user: User,
    ):
        assert await transaction_repository.get_spent_by_budgets(user.id, []) == {}

    async def test_get_spent_by_budgets_keeps_budget_categories_apart(
        self,
        budget_repository: BudgetRepository,
        category_repository: CategoryRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        """Category is matched per budget, not filtered once for the whole query."""
        household = await category_repository.add(
            Category(type=CategoryType.ANY, name="Household", user_id=user.id)
        )

        household_budget = await budget_repository.add(
            Budget(
                name="Household July",
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=household.id,
                user_id=user.id,
                start_date=date(2026, 7, 1),
                end_date=date(2026, 7, 31),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("250.00"),
                currency_code=uah_currency.code,
                category_id=household.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget.id, household_budget.id]
        )

        assert spent == {budget.id: Decimal("100.00"), household_budget.id: Decimal("250.00")}

    async def test_get_spent_by_budgets_keeps_budget_currencies_apart(
        self,
        budget_repository: BudgetRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        category: Category,
        uah_currency: Currency,
        usd_currency: Currency,
        budget: Budget,
    ):
        """Currency is matched per budget, not filtered once for the whole query."""
        usd_budget = await budget_repository.add(
            Budget(
                name="Food July USD",
                amount=Decimal("500.00"),
                currency_code=usd_currency.code,
                category_id=category.id,
                user_id=user.id,
                start_date=date(2026, 7, 1),
                end_date=date(2026, 7, 31),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("40.00"),
                currency_code=usd_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=usd_account.id,
                date=date(2026, 7, 12),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget.id, usd_budget.id]
        )

        assert spent == {budget.id: Decimal("100.00"), usd_budget.id: Decimal("40.00")}

    async def test_get_spent_by_budgets_counts_repeated_split_category(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("200.00"),
                    settled_amount=Decimal("200.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("500.00"),
                    settled_amount=Decimal("500.00"),
                ),
            ]
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("500.00")}

    async def test_get_spent_by_budgets_uses_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        usd_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_currency_code=uah_currency.code,
                settled_amount=Decimal("1000.00"),
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("1000.00")}

    async def test_get_spent_by_budgets_splits_use_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        usd_currency: Currency,
        budget: Budget,
    ):
        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_currency_code=uah_currency.code,
                settled_amount=Decimal("1000.00"),
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("2.00"),
                    settled_amount=Decimal("83.33"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("22.00"),
                    settled_amount=Decimal("916.67"),
                ),
            ]
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("83.33")}

    async def test_get_spent_by_budgets_sums_plain_and_split_transactions(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 10),
            )
        )

        split_transaction = await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                currency_code=uah_currency.code,
                category_id=None,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 12),
            )
        )

        await transaction_split_repository.add_all(
            [
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=category.id,
                    amount=Decimal("300.00"),
                    settled_amount=Decimal("300.00"),
                ),
                TransactionSplit(
                    transaction_id=split_transaction.id,
                    category_id=None,
                    amount=Decimal("700.00"),
                    settled_amount=Decimal("700.00"),
                ),
            ]
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("400.00")}

    async def test_get_spent_by_budgets_counts_period_boundaries(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        uah_currency: Currency,
        budget: Budget,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 1),
            )
        )
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("200.00"),
                currency_code=uah_currency.code,
                category_id=category.id,
                user_id=user.id,
                account_id=uah_account.id,
                date=date(2026, 7, 31),
            )
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: Decimal("300.00")}

    async def test_get_spent_by_budgets_counts_subcategory_expense(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        subcategory: Category,
        budget: Budget,
    ):
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: SUBCATEGORY_EXPENSE}

    async def test_get_spent_by_budgets_keeps_own_expenses_with_subcategories(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
        budget: Budget,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: PARENT_EXPENSE + SUBCATEGORY_EXPENSE}

    async def test_get_spent_by_budgets_subcategory_budget_skips_parent_expense(
        self,
        budget_repository: BudgetRepository,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
        budget: Budget,
    ):
        subcategory_budget = await budget_repository.add(
            Budget(
                name="Subcategory July",
                amount=budget.amount,
                currency_code=budget.currency_code,
                category_id=subcategory.id,
                user_id=user.id,
                start_date=budget.start_date,
                end_date=budget.end_date,
            )
        )
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(user.id, [subcategory_budget.id])

        assert spent == {subcategory_budget.id: SUBCATEGORY_EXPENSE}

    async def test_get_spent_by_budgets_counts_archived_subcategory_expense(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        archived_subcategory: Category,
        budget: Budget,
    ):
        await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: SUBCATEGORY_EXPENSE}

    async def test_get_spent_by_budgets_sums_split_parts_with_subcategory(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        split_expense: Transaction,
        budget: Budget,
    ):
        """Each part on the category or its subcategory counts once; the Household part not."""
        spent = await transaction_repository.get_spent_by_budgets(user.id, [budget.id])

        assert spent == {budget.id: PARENT_PART + SUBCATEGORY_PART}

    async def test_get_spent_by_budgets_without_subcategories_skips_subcategory_expense(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        subcategory: Category,
        budget_without_subcategories: Budget,
    ):
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget_without_subcategories.id]
        )

        assert spent == {}

    async def test_get_spent_by_budgets_without_subcategories_counts_own_expense(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
        budget_without_subcategories: Budget,
    ):
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget_without_subcategories.id]
        )

        assert spent == {budget_without_subcategories.id: PARENT_EXPENSE}

    async def test_get_spent_by_budgets_without_subcategories_skips_archived_subcategory_expense(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        archived_subcategory: Category,
        budget_without_subcategories: Budget,
    ):
        await add_expense(
            transaction_repository, uah_account, archived_subcategory.id, SUBCATEGORY_EXPENSE
        )

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget_without_subcategories.id]
        )

        assert spent == {}

    async def test_get_spent_by_budgets_without_subcategories_counts_only_own_split_part(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        split_expense: Transaction,
        budget_without_subcategories: Budget,
    ):
        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget_without_subcategories.id]
        )

        assert spent == {budget_without_subcategories.id: PARENT_PART}

    async def test_get_spent_by_budgets_reads_include_subcategories_of_each_budget(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        category: Category,
        subcategory: Category,
        budget: Budget,
        budget_without_subcategories: Budget,
    ):
        """Same category and period, different include_subcategories: different sums."""
        await add_expense(transaction_repository, uah_account, category.id, PARENT_EXPENSE)
        await add_expense(transaction_repository, uah_account, subcategory.id, SUBCATEGORY_EXPENSE)

        spent = await transaction_repository.get_spent_by_budgets(
            user.id, [budget.id, budget_without_subcategories.id]
        )

        assert spent == {
            budget.id: PARENT_EXPENSE + SUBCATEGORY_EXPENSE,
            budget_without_subcategories.id: PARENT_EXPENSE,
        }


class TestGetBalance:
    async def test_get_balance_empty_account_returns_zero(
        self,
        transaction_repository: TransactionRepository,
        uah_account: Account,
    ):
        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("0")

    async def test_get_balance_income_adds_expense_subtracts(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 11),
            )
        )

        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("700.00")

    async def test_get_balance_includes_adjustment(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.ADJUSTMENT,
                amount=Decimal("5000.00"),
                description="Opening balance",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 11),
            )
        )

        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("4900.00")

    async def test_get_balance_includes_future_dates(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Future income",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2099, 1, 1),
            )
        )

        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("100.00")

    async def test_get_balance_returns_only_own_account(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="UAH income",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("999.00"),
                description="USD income",
                currency_code=usd_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=usd_account.id,
                date=date(2026, 2, 10),
            )
        )

        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("100.00")

    async def test_get_balance_uses_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        """A USD purchase on a UAH card: the balance moves by what the account was charged."""
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="USD purchase on a UAH card",
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_currency_code=uah_currency.code,
                settled_amount=Decimal("1000.00"),
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        balance = await transaction_repository.get_balance(uah_account.id)

        assert balance == Decimal("-1000.00")


class TestGetBalancesByAccount:
    async def test_get_balances_by_account(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("1000.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                amount=Decimal("300.00"),
                description="Coffee",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 11),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("50.00"),
                description="Refund",
                currency_code=usd_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=usd_account.id,
                date=date(2026, 2, 12),
            )
        )

        balances = await transaction_repository.get_balances_by_account(user.id)

        assert balances[uah_account.id] == Decimal("700.00")
        assert balances[usd_account.id] == Decimal("50.00")

    async def test_get_balances_by_account_skips_accounts_without_transactions(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        uah_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Salary",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        balances = await transaction_repository.get_balances_by_account(user.id)

        assert balances[uah_account.id] == Decimal("100.00")
        assert usd_account.id not in balances

    async def test_get_balances_by_account_returns_only_own(
        self,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        account_repository: AccountRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
    ):
        other_user = await user_repository.add(
            User(
                email="otherbalance@test.com",
                username="otherbalance",
                hashed_password="hashed_password",
            )
        )

        other_account = await account_repository.add(
            Account(
                name="Other user account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("999.00"),
                description="Other user income",
                currency_code=uah_currency.code,
                user_id=other_user.id,
                category_id=None,
                account_id=other_account.id,
                date=date(2026, 2, 10),
            )
        )

        await transaction_repository.add(
            make_transaction(
                type=TransactionType.INCOME,
                kind=TransactionKind.REGULAR,
                amount=Decimal("100.00"),
                description="Own income",
                currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        balances = await transaction_repository.get_balances_by_account(user.id)

        assert balances[uah_account.id] == Decimal("100.00")
        assert other_account.id not in balances

    async def test_get_balances_by_account_uses_settled_amount(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        uah_currency: Currency,
        usd_currency: Currency,
    ):
        await transaction_repository.add(
            make_transaction(
                type=TransactionType.EXPENSE,
                kind=TransactionKind.REGULAR,
                description="USD purchase on a UAH card",
                amount=Decimal("24.00"),
                currency_code=usd_currency.code,
                settled_amount=Decimal("1000.00"),
                settled_currency_code=uah_currency.code,
                user_id=user.id,
                category_id=None,
                account_id=uah_account.id,
                date=date(2026, 2, 10),
            )
        )

        balances = await transaction_repository.get_balances_by_account(user.id)

        assert balances[uah_account.id] == Decimal("-1000.00")


@pytest.fixture
async def transfer(
    transaction_repository: TransactionRepository,
    user: User,
    uah_account: Account,
    usd_account: Account,
    uah_currency: Currency,
    usd_currency: Currency,
):
    """A cross-currency transfer pair: 1000 UAH out, 24 USD in."""
    group_id = uuid.uuid4()

    from_side = await transaction_repository.add(
        make_transaction(
            type=TransactionType.EXPENSE,
            kind=TransactionKind.TRANSFER,
            amount=Decimal("1000.00"),
            description="Transfer",
            currency_code=uah_currency.code,
            user_id=user.id,
            category_id=None,
            account_id=uah_account.id,
            transfer_group_id=group_id,
            date=date(2026, 2, 10),
        )
    )

    to_side = await transaction_repository.add(
        make_transaction(
            type=TransactionType.INCOME,
            kind=TransactionKind.TRANSFER,
            amount=Decimal("24.00"),
            description="Transfer",
            currency_code=usd_currency.code,
            user_id=user.id,
            category_id=None,
            account_id=usd_account.id,
            transfer_group_id=group_id,
            date=date(2026, 2, 10),
        )
    )

    return from_side, to_side


class TestGetByTransferGroup:
    async def test_get_by_transfer_group_returns_both_sides(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transfer,
    ):
        from_side, to_side = transfer

        sides = await transaction_repository.get_by_transfer_group(
            from_side.transfer_group_id, user.id
        )

        assert len(sides) == 2
        assert {side.id for side in sides} == {from_side.id, to_side.id}

    async def test_get_by_transfer_group_unknown_group_returns_empty(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transfer,
    ):
        sides = await transaction_repository.get_by_transfer_group(uuid.uuid4(), user.id)

        assert sides == []

    async def test_get_by_transfer_group_returns_only_own(
        self,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        transfer,
    ):
        from_side, _ = transfer

        other_user = await user_repository.add(
            User(
                email="othertransfer@test.com",
                username="othertransfer",
                hashed_password="hashed_password",
            )
        )

        sides = await transaction_repository.get_by_transfer_group(
            from_side.transfer_group_id, other_user.id
        )

        assert sides == []


class TestDeleteByTransferGroup:
    async def test_delete_by_transfer_group_removes_both_sides(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transfer,
    ):
        from_side, to_side = transfer

        await transaction_repository.delete_by_transfer_group(from_side.transfer_group_id, user.id)

        assert await transaction_repository.get_by_id(from_side.id) is None
        assert await transaction_repository.get_by_id(to_side.id) is None

    async def test_delete_by_transfer_group_keeps_other_transactions(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transaction: Transaction,
        transfer,
    ):
        from_side, _ = transfer

        await transaction_repository.delete_by_transfer_group(from_side.transfer_group_id, user.id)

        assert await transaction_repository.get_by_id(transaction.id) is not None

    async def test_delete_by_transfer_group_does_not_delete_other_users_group(
        self,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        transfer,
    ):
        from_side, to_side = transfer

        other_user = await user_repository.add(
            User(
                email="otherdelete@test.com",
                username="otherdelete",
                hashed_password="hashed_password",
            )
        )

        await transaction_repository.delete_by_transfer_group(
            from_side.transfer_group_id, other_user.id
        )

        assert await transaction_repository.get_by_id(from_side.id) is not None
        assert await transaction_repository.get_by_id(to_side.id) is not None


class TestGetCounterpartAccountIds:
    async def test_get_counterpart_account_ids_maps_each_side_to_the_other(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        uah_account: Account,
        usd_account: Account,
        transfer,
    ):
        from_side, to_side = transfer

        counterparts = await transaction_repository.get_counterpart_account_ids(
            [from_side.transfer_group_id], user.id
        )

        assert counterparts[from_side.id] == usd_account.id
        assert counterparts[to_side.id] == uah_account.id

    async def test_get_counterpart_account_ids_ignores_regular_transactions(
        self,
        transaction_repository: TransactionRepository,
        user: User,
        transaction: Transaction,
        transfer,
    ):
        from_side, _ = transfer

        counterparts = await transaction_repository.get_counterpart_account_ids(
            [from_side.transfer_group_id], user.id
        )

        assert transaction.id not in counterparts

    async def test_get_counterpart_account_ids_returns_only_own(
        self,
        transaction_repository: TransactionRepository,
        user_repository: UserRepository,
        transfer,
    ):
        from_side, _ = transfer

        other_user = await user_repository.add(
            User(
                email="othercounterpart@test.com",
                username="othercounterpart",
                hashed_password="hashed_password",
            )
        )

        counterparts = await transaction_repository.get_counterpart_account_ids(
            [from_side.transfer_group_id], other_user.id
        )

        assert counterparts == {}
