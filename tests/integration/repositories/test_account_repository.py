from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, AccountType, Currency, User
from app.repositories import AccountRepository, UserRepository
from app.schemas import AccountStatus
from tests.integration.helpers import UNKNOWN_ID

CREDIT_LIMIT = Decimal("5000.00")
NO_CREDIT_LIMIT = Decimal("0")


@pytest.fixture
async def account(
    account_repository: AccountRepository,
    user: User,
    uah_currency: Currency,
):
    return await account_repository.add(
        Account(
            name="Monobank",
            type=AccountType.BANK,
            currency_code=uah_currency.code,
            user_id=user.id,
        )
    )


@pytest.fixture
async def archived_account(
    account_repository: AccountRepository,
    user: User,
    uah_currency: Currency,
):
    return await account_repository.add(
        Account(
            name="Closed Card",
            type=AccountType.BANK,
            currency_code=uah_currency.code,
            user_id=user.id,
            archived_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
    )


@pytest.fixture
async def accounts_for_ordering(
    account_repository: AccountRepository,
    user: User,
    uah_currency: Currency,
):
    active_names = ("Savings", "Cash")
    archived_names = ("Old Wallet", "Binance")

    for name in active_names:
        await account_repository.add(
            Account(
                name=name,
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=user.id,
            )
        )

    for name in archived_names:
        account = await account_repository.add(
            Account(
                name=name,
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=user.id,
            )
        )
        await account_repository.archive(account)


class TestAdd:
    async def test_add(
        self,
        account_repository: AccountRepository,
        user: User,
        uah_currency: Currency,
    ):
        new_account = Account(
            name="Cash",
            type=AccountType.CASH,
            currency_code=uah_currency.code,
            user_id=user.id,
        )

        created_account = await account_repository.add(new_account)

        assert created_account.id is not None
        assert created_account.name == new_account.name
        assert created_account.currency_code == new_account.currency_code
        assert created_account.user_id == new_account.user_id
        assert created_account.created_at is not None
        assert created_account.archived_at is None

    async def test_add_duplicate_name_same_user(
        self,
        account_repository: AccountRepository,
        account: Account,
        usd_currency: Currency,
    ):
        duplicate_account = Account(
            name=account.name,
            type=AccountType.BANK,
            currency_code=usd_currency.code,
            user_id=account.user_id,
        )

        with pytest.raises(IntegrityError):
            await account_repository.add(duplicate_account)

    async def test_add_same_name_for_different_users_allowed(
        self,
        test_session: AsyncSession,
        account_repository: AccountRepository,
        account: Account,
        uah_currency: Currency,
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
                name=account.name,
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        assert other_account.id != account.id
        assert other_account.name == account.name

    async def test_add_without_credit_limit_persists_zero(
        self,
        account_repository: AccountRepository,
        user: User,
        uah_currency: Currency,
    ):
        created_account = await account_repository.add(
            Account(
                name="Cash",
                type=AccountType.CASH,
                currency_code=uah_currency.code,
                user_id=user.id,
            )
        )

        assert created_account.type == AccountType.CASH
        assert created_account.credit_limit == NO_CREDIT_LIMIT

    async def test_add_persists_type_and_credit_limit(
        self,
        account_repository: AccountRepository,
        user: User,
        uah_currency: Currency,
    ):
        created_account = await account_repository.add(
            Account(
                name="Credit card",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                credit_limit=CREDIT_LIMIT,
                user_id=user.id,
            )
        )

        assert created_account.type == AccountType.BANK
        assert created_account.credit_limit == CREDIT_LIMIT

    async def test_add_cash_with_credit_limit_raises_integrity_error(
        self,
        account_repository: AccountRepository,
        user: User,
        uah_currency: Currency,
    ):
        with pytest.raises(IntegrityError, match="check_account_cash_credit_limit_zero"):
            await account_repository.add(
                Account(
                    name="Cash",
                    type=AccountType.CASH,
                    currency_code=uah_currency.code,
                    credit_limit=CREDIT_LIMIT,
                    user_id=user.id,
                )
            )


class TestGetById:
    async def test_get_by_id(
        self,
        account_repository: AccountRepository,
        account: Account,
    ):
        found_account = await account_repository.get_by_id(account.id)

        assert found_account.id == account.id
        assert found_account.name == account.name
        assert found_account.currency_code == account.currency_code

    async def test_get_by_id_not_found(
        self,
        account_repository: AccountRepository,
    ):
        found_account = await account_repository.get_by_id(UNKNOWN_ID)

        assert found_account is None


class TestGetByUser:
    async def test_get_by_user_default_returns_active_accounts(
        self,
        account_repository: AccountRepository,
        account: Account,
        usd_currency: Currency,
    ):
        new_account = await account_repository.add(
            Account(
                name="Dollars",
                type=AccountType.BANK,
                currency_code=usd_currency.code,
                user_id=account.user_id,
            )
        )

        accounts = await account_repository.get_by_user(account.user_id)

        assert len(accounts) == 2

        account_ids = {acc.id for acc in accounts}

        assert account.id in account_ids
        assert new_account.id in account_ids
        assert all(acc.archived_at is None for acc in accounts)

    @pytest.mark.parametrize(
        "status, expected_names",
        [
            (AccountStatus.ACTIVE, ["Cash", "Savings"]),
            (AccountStatus.ARCHIVED, ["Binance", "Old Wallet"]),
            (AccountStatus.ALL, ["Binance", "Cash", "Old Wallet", "Savings"]),
        ],
    )
    async def test_get_by_user_ordered_by_name(
        self,
        account_repository: AccountRepository,
        user: User,
        accounts_for_ordering,
        status: AccountStatus,
        expected_names: list[str],
    ):
        user_accounts = await account_repository.get_by_user(user.id, status=status)

        assert [account.name for account in user_accounts] == expected_names

    async def test_get_by_user_pagination_does_not_repeat_or_skip(
        self,
        account_repository: AccountRepository,
        user: User,
        accounts_for_ordering,
    ):
        page_size = 2

        first_page = await account_repository.get_by_user(
            user.id, status=AccountStatus.ALL, limit=page_size, offset=0
        )
        second_page = await account_repository.get_by_user(
            user.id, status=AccountStatus.ALL, limit=page_size, offset=page_size
        )
        all_accounts = await account_repository.get_by_user(user.id, status=AccountStatus.ALL)

        returned_names = [account.name for account in first_page + second_page]

        assert returned_names == [account.name for account in all_accounts]

    async def test_get_by_user_pagination_limit(
        self,
        account_repository: AccountRepository,
        user: User,
        accounts_for_ordering,
    ):
        limit = 2

        user_accounts = await account_repository.get_by_user(
            user.id, status=AccountStatus.ALL, limit=limit
        )

        assert len(user_accounts) == limit

    async def test_get_by_user_pagination_offset(
        self,
        account_repository: AccountRepository,
        user: User,
        accounts_for_ordering,
    ):
        offset = 2

        user_accounts = await account_repository.get_by_user(
            user.id, status=AccountStatus.ALL, offset=offset
        )

        assert [account.name for account in user_accounts] == ["Old Wallet", "Savings"]

    async def test_get_by_user_default_excludes_archived_accounts(
        self,
        account_repository: AccountRepository,
        account: Account,
        archived_account: Account,
    ):
        accounts = await account_repository.get_by_user(account.user_id)

        assert len(accounts) == 1
        assert accounts[0].id == account.id
        assert accounts[0].archived_at is None

    async def test_get_by_user_returns_empty_list(
        self,
        account_repository: AccountRepository,
        user: User,
    ):
        accounts = await account_repository.get_by_user(user.id)

        assert accounts == []

    async def test_get_by_user_default_returns_only_own_accounts(
        self,
        test_session: AsyncSession,
        account_repository: AccountRepository,
        account: Account,
        uah_currency: Currency,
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
                name="Other User Account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        accounts = await account_repository.get_by_user(account.user_id)

        assert len(accounts) == 1
        assert accounts[0].id == account.id
        assert other_account.id not in {acc.id for acc in accounts}

    async def test_get_by_user_status_archived_returns_only_archived_accounts(
        self,
        account_repository: AccountRepository,
        account: Account,
        archived_account: Account,
    ):
        accounts = await account_repository.get_by_user(
            account.user_id,
            status=AccountStatus.ARCHIVED,
        )

        assert len(accounts) == 1
        assert accounts[0].id == archived_account.id
        assert accounts[0].archived_at is not None

    async def test_get_by_user_status_all_returns_active_and_archived_accounts(
        self,
        account_repository: AccountRepository,
        account: Account,
        archived_account: Account,
    ):
        accounts = await account_repository.get_by_user(
            account.user_id,
            status=AccountStatus.ALL,
        )

        assert len(accounts) == 2

        account_ids = {acc.id for acc in accounts}

        assert account.id in account_ids
        assert archived_account.id in account_ids

    async def test_get_by_user_status_all_returns_only_own_accounts(
        self,
        test_session: AsyncSession,
        account_repository: AccountRepository,
        account: Account,
        archived_account: Account,
        uah_currency: Currency,
    ):
        other_user_repository = UserRepository(test_session)
        other_user = await other_user_repository.add(
            User(
                email="other@test.com",
                username="other",
                hashed_password="hashed",
            )
        )

        other_active_account = await account_repository.add(
            Account(
                name="Other Active Account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
            )
        )

        other_archived_account = await account_repository.add(
            Account(
                name="Other Archived Account",
                type=AccountType.BANK,
                currency_code=uah_currency.code,
                user_id=other_user.id,
                archived_at=datetime(2020, 1, 1, tzinfo=UTC),
            )
        )

        accounts = await account_repository.get_by_user(
            account.user_id,
            status=AccountStatus.ALL,
        )

        assert len(accounts) == 2

        account_ids = {acc.id for acc in accounts}

        assert account.id in account_ids
        assert archived_account.id in account_ids
        assert other_active_account.id not in account_ids
        assert other_archived_account.id not in account_ids


class TestGetByUserAndName:
    async def test_get_by_user_and_name(
        self,
        account_repository: AccountRepository,
        account: Account,
    ):
        found_account = await account_repository.get_by_user_and_name(account.user_id, account.name)

        assert found_account.id == account.id
        assert found_account.name == account.name
        assert found_account.user_id == account.user_id

    async def test_get_by_user_and_name_finds_archived(
        self,
        account_repository: AccountRepository,
        user: User,
        archived_account: Account,
    ):
        found_account = await account_repository.get_by_user_and_name(
            user.id, archived_account.name
        )

        assert found_account.id == archived_account.id
        assert found_account.archived_at is not None

    async def test_get_by_user_and_name_not_found(
        self,
        account_repository: AccountRepository,
        user: User,
    ):
        found_account = await account_repository.get_by_user_and_name(user.id, "wrong name")

        assert found_account is None


class TestArchive:
    async def test_archive(
        self,
        account_repository: AccountRepository,
        account: Account,
    ):
        await account_repository.archive(account)

        archived = await account_repository.get_by_id(account.id)

        assert archived.id == account.id
        assert archived.name == account.name
        assert archived.archived_at is not None


class TestRestore:
    async def test_restore(
        self,
        account_repository: AccountRepository,
        archived_account: Account,
    ):
        await account_repository.restore(archived_account)

        restored = await account_repository.get_by_id(archived_account.id)

        assert restored.id == archived_account.id
        assert restored.name == archived_account.name
        assert restored.archived_at is None


class TestUpdate:
    async def test_update(
        self,
        account_repository: AccountRepository,
        account: Account,
    ):
        account.name = "Renamed Account"

        updated_account = await account_repository.update(account)

        assert updated_account.id == account.id
        assert updated_account.name == account.name

        found_account = await account_repository.get_by_id(account.id)
        assert found_account.name == account.name

    async def test_update_does_not_change_currency(
        self,
        account_repository: AccountRepository,
        account: Account,
    ):
        original_currency = account.currency_code

        account.name = "Renamed Account"
        await account_repository.update(account)

        found_account = await account_repository.get_by_id(account.id)

        assert found_account.currency_code == original_currency
