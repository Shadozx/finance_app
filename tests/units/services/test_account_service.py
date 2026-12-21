from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pytest_mock import MockerFixture

from app.core import UnitOfWork
from app.core.error_codes import FieldErrorCode
from app.core.exceptions import (
    NotAllowedActionException,
    NotFoundException,
    ValidationException,
    ValueExistsException,
)
from app.models import Account, AccountType, Currency, TransactionKind, TransactionType
from app.repositories import AccountRepository, CurrencyRepository, TransactionRepository
from app.schemas import (
    AccountCreate,
    AccountReconcile,
    AccountResponse,
    AccountStatus,
    AccountUpdate,
    InitialBalanceKind,
)
from app.schemas.validators import MAX_AMOUNT
from app.services import AccountService, validators
from tests.units.services.helpers import as_persisted, assert_model_fields, make_account

NO_CREDIT_LIMIT = Decimal("0")
CREDIT_LIMIT = Decimal("5000.00")


def to_response(account: Account, balance: Decimal) -> AccountResponse:
    return AccountResponse(
        id=account.id,
        name=account.name,
        type=account.type,
        currency_code=account.currency_code,
        credit_limit=account.credit_limit,
        balance=balance,
        archived_at=account.archived_at,
        created_at=account.created_at,
        updated_at=account.updated_at,
        user_id=account.user_id,
    )


class TestCreateAccount:
    @pytest.fixture
    def data(self, existing_currency: Currency):
        return AccountCreate(
            name="Cash",
            type=AccountType.CASH,
            currency_code=existing_currency.code,
        )

    async def test_create_account_success(
        self,
        mocker: MockerFixture,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        account_repo_mock.add.side_effect = as_persisted

        validate_currency_spy = mocker.spy(validators, "validate_currency")

        result = await account_service.create_account(data, user_id)

        call_args = account_repo_mock.add.call_args[0][0]

        assert result == to_response(call_args, Decimal("0"))

        assert_model_fields(
            call_args,
            name=data.name,
            currency_code=data.currency_code,
            user_id=user_id,
        )

        validate_currency_spy.assert_called_once_with(
            account_service.currency_repository,
            data.currency_code,
            loc=("currency_code",),
        )

        account_repo_mock.get_by_user_and_name.assert_called_once_with(
            user_id,
            data.name,
        )

        account_repo_mock.add.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()

        transaction_repo_mock.get_balance.assert_not_called()

    async def test_create_account_with_positive_existing_balance(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1
        data.initial_balance = Decimal("5000.00")
        data.initial_balance_kind = InitialBalanceKind.EXISTING

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None

        account_repo_mock.add.side_effect = as_persisted

        result = await account_service.create_account(data, user_id)

        assert result.balance == Decimal("5000.00")

        account_call_args = account_repo_mock.add.call_args[0][0]
        transaction_call_args = transaction_repo_mock.add.call_args[0][0]
        assert_model_fields(
            transaction_call_args,
            type=TransactionType.INCOME,
            kind=TransactionKind.ADJUSTMENT,
            amount=Decimal("5000.00"),
            currency_code=data.currency_code,
            account_id=account_call_args.id,
            user_id=user_id,
        )

        unit_of_work_mock.commit.assert_awaited_once()

    async def test_create_account_with_positive_received_balance(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1
        data.initial_balance = Decimal("5000.00")
        data.initial_balance_kind = InitialBalanceKind.RECEIVED

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None

        account_repo_mock.add.side_effect = as_persisted

        await account_service.create_account(data, user_id)

        call_args = transaction_repo_mock.add.call_args[0][0]
        assert_model_fields(
            call_args,
            type=TransactionType.INCOME,
            kind=TransactionKind.REGULAR,
            amount=Decimal("5000.00"),
        )

    async def test_create_account_with_negative_balance_creates_expense(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1
        data.initial_balance = Decimal("-2000.00")
        data.initial_balance_kind = InitialBalanceKind.EXISTING

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None

        account_repo_mock.add.side_effect = as_persisted

        result = await account_service.create_account(data, user_id)

        assert result.balance == Decimal("-2000.00")

        call_args = transaction_repo_mock.add.call_args[0][0]
        assert_model_fields(
            call_args,
            type=TransactionType.EXPENSE,
            kind=TransactionKind.ADJUSTMENT,
            amount=Decimal("2000.00"),
        )

    async def test_create_account_with_zero_balance_creates_no_transaction(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1
        data.initial_balance = Decimal("0")

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None

        account_repo_mock.add.side_effect = as_persisted

        result = await account_service.create_account(data, user_id)

        assert result.balance == Decimal("0")

        transaction_repo_mock.add.assert_not_called()
        unit_of_work_mock.commit.assert_awaited_once()

    async def test_create_account_duplicate_name(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        data.name = existing_account.name
        user_id = existing_account.user_id

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = existing_account

        with pytest.raises(ValueExistsException, match="Account with this name exists"):
            await account_service.create_account(data, user_id)

        account_repo_mock.add.assert_not_called()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_create_account_unknown_currency(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        data: AccountCreate,
    ):
        user_id = 1

        account_repo_mock.get_by_user_and_name.return_value = None
        currency_repo_mock.get_by_code.return_value = None

        with pytest.raises(NotFoundException, match="Currency not found"):
            await account_service.create_account(data, user_id)

        account_repo_mock.add.assert_not_called()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_create_account_inactive_currency(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        user_id = 1
        account_repo_mock.get_by_user_and_name.return_value = None
        existing_currency.is_active = False

        currency_repo_mock.get_by_code.return_value = existing_currency

        with pytest.raises(NotAllowedActionException, match="Currency is not active"):
            await account_service.create_account(data, user_id)

        account_repo_mock.add.assert_not_called()
        unit_of_work_mock.commit.assert_not_awaited()

    async def test_create_account_balance_transaction_fails_nothing_committed(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        currency_repo_mock: CurrencyRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
        existing_currency: Currency,
        data: AccountCreate,
    ):
        """Both sides belong to one operation: if the second fails, the first must not be committed."""
        user_id = existing_account.user_id

        data.initial_balance = Decimal("5000.00")
        data.initial_balance_kind = InitialBalanceKind.EXISTING

        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None

        account_repo_mock.add.side_effect = as_persisted

        transaction_repo_mock.add.side_effect = RuntimeError("db error")

        with pytest.raises(RuntimeError):
            await account_service.create_account(data, user_id)

        account_repo_mock.add.assert_called_once()
        transaction_repo_mock.add.assert_called_once()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_create_account_passes_type_and_credit_limit(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        currency_repo_mock: CurrencyRepository,
        existing_currency: Currency,
    ):
        user_id = 1
        data = AccountCreate(
            name="Credit card",
            type=AccountType.BANK,
            currency_code=existing_currency.code,
            credit_limit=CREDIT_LIMIT,
        )
        currency_repo_mock.get_by_code.return_value = existing_currency
        account_repo_mock.get_by_user_and_name.return_value = None
        account_repo_mock.add.side_effect = as_persisted

        result = await account_service.create_account(data, user_id)

        assert_model_fields(
            account_repo_mock.add.call_args[0][0],
            type=data.type,
            credit_limit=data.credit_limit,
            user_id=user_id,
        )
        assert result.type == data.type
        assert result.credit_limit == data.credit_limit


class TestGetAccount:
    async def test_get_account_success(
        self,
        mocker: MockerFixture,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("150")

        validate_account_spy = mocker.spy(validators, "validate_account")

        result = await account_service.get_account(
            existing_account.id,
            existing_account.user_id,
        )

        assert result == to_response(existing_account, Decimal("150"))

        validate_account_spy.assert_called_once_with(
            account_service.account_repository,
            existing_account.user_id,
            existing_account.id,
            allow_archived=True,
            loc=None,
        )

        transaction_repo_mock.get_balance.assert_called_once_with(existing_account.id)

    async def test_get_account_not_found(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
    ):
        account_repo_mock.get_by_id.return_value = None

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.get_account(999, 1)

    async def test_get_account_wrong_owner(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
    ):
        wrong_user_id = existing_account.user_id + 1

        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.get_account(existing_account.id, wrong_user_id)

    async def test_get_account_archived_allowed(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        existing_account.archived_at = datetime.now(UTC)

        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("150")

        result = await account_service.get_account(
            existing_account.id,
            existing_account.user_id,
        )

        assert result.id == existing_account.id
        assert result.archived_at is not None


class TestGetUserAccounts:
    async def test_get_user_accounts_success(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_currency: Currency,
    ):
        user_id = 1
        limit = 2
        offset = 0
        balances = {1: Decimal("0"), 2: Decimal("150")}
        transaction_repo_mock.get_balances_by_account.return_value = balances

        user_accounts = [
            make_account(
                id=1,
                name="Monobank",
                type=AccountType.BANK,
                currency_code=existing_currency.code,
                user_id=user_id,
            ),
            make_account(
                id=2,
                name="Cash",
                currency_code=existing_currency.code,
                user_id=user_id,
            ),
        ]

        account_repo_mock.get_by_user.return_value = user_accounts

        result = await account_service.get_user_accounts(user_id, limit=limit, offset=offset)

        assert result.items == [
            to_response(a, balance=balances.get(a.id, Decimal("0"))) for a in user_accounts
        ]

        account_repo_mock.get_by_user.assert_called_once_with(
            user_id,
            AccountStatus.ACTIVE,
            limit + 1,
            offset,
        )

        transaction_repo_mock.get_balances_by_account.assert_called_once_with(user_id)

    async def test_get_user_accounts_empty(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1
        limit = 2
        offset = 0

        account_repo_mock.get_by_user.return_value = []
        transaction_repo_mock.get_balances_by_account.return_value = {}

        result = await account_service.get_user_accounts(user_id, limit=limit, offset=offset)

        assert result.items == []

        account_repo_mock.get_by_user.assert_called_once_with(
            user_id,
            AccountStatus.ACTIVE,
            limit + 1,
            offset,
        )

    async def test_get_user_accounts_passes_status(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
    ):
        user_id = 1
        limit = 2
        offset = 0

        account_repo_mock.get_by_user.return_value = []
        transaction_repo_mock.get_balances_by_account.return_value = {}

        await account_service.get_user_accounts(user_id, AccountStatus.ALL, limit, offset)

        account_repo_mock.get_by_user.assert_called_once_with(
            user_id,
            AccountStatus.ALL,
            limit + 1,
            offset,
        )

    async def test_get_user_accounts_reports_more_when_extra_row_returned(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_currency: Currency,
    ):
        user_id = 1
        limit = 2
        offset = 4

        rows = [
            make_account(
                id=index,
                name=f"Account {index}",
                currency_code=existing_currency.code,
                user_id=user_id,
            )
            for index in range(1, limit + 2)
        ]

        account_repo_mock.get_by_user.return_value = rows
        transaction_repo_mock.get_balances_by_account.return_value = {}

        result = await account_service.get_user_accounts(
            user_id, AccountStatus.ACTIVE, limit, offset
        )

        assert result.has_more is True
        assert len(result.items) == limit

        account_repo_mock.get_by_user.assert_called_once_with(
            user_id,
            AccountStatus.ACTIVE,
            limit + 1,
            offset,
        )

    async def test_get_user_accounts_reports_no_more_on_last_page(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_currency: Currency,
    ):
        user_id = 1
        limit = 3

        rows = [
            make_account(
                id=index,
                name=f"Account {index}",
                currency_code=existing_currency.code,
                user_id=user_id,
            )
            for index in range(1, limit)
        ]

        account_repo_mock.get_by_user.return_value = rows
        transaction_repo_mock.get_balances_by_account.return_value = {}

        result = await account_service.get_user_accounts(user_id, AccountStatus.ACTIVE, limit, 0)

        assert result.has_more is False
        assert result.items == [to_response(row, balance=Decimal("0")) for row in rows]

    async def test_get_user_accounts_reports_no_more_when_rows_match_limit(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_currency: Currency,
    ):
        user_id = 1
        limit = 2

        rows = [
            make_account(
                id=index,
                name=f"Account {index}",
                currency_code=existing_currency.code,
                user_id=user_id,
            )
            for index in range(1, limit + 1)
        ]

        account_repo_mock.get_by_user.return_value = rows
        transaction_repo_mock.get_balances_by_account.return_value = {}

        result = await account_service.get_user_accounts(user_id, AccountStatus.ACTIVE, limit, 0)

        assert result.has_more is False
        assert len(result.items) == limit


class TestUpdateAccount:
    @pytest.fixture(autouse=True)
    def account_currency(
        self, currency_repo_mock: CurrencyRepository, existing_currency: Currency
    ) -> Currency:
        """The amount is checked against the account currency, which is read from the repository."""
        currency_repo_mock.get_by_code.return_value = existing_currency

        return existing_currency

    @pytest.fixture
    def data(self):
        return AccountUpdate(
            name="Renamed Account", type=AccountType.BANK, credit_limit=NO_CREDIT_LIMIT
        )

    async def test_update_account_success(
        self,
        mocker: MockerFixture,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
        data: AccountUpdate,
    ):
        user_id = existing_account.user_id
        balance = Decimal("150")

        account_repo_mock.get_by_id.return_value = existing_account
        account_repo_mock.get_by_user_and_name.return_value = None
        transaction_repo_mock.get_balance.return_value = balance

        account_repo_mock.update.side_effect = as_persisted

        validate_account_spy = mocker.spy(validators, "validate_account")

        result = await account_service.update_account(
            existing_account.id,
            data,
            user_id,
        )

        call_args = account_repo_mock.update.call_args[0][0]

        assert result == to_response(call_args, balance)

        assert_model_fields(
            call_args,
            name=data.name,
            user_id=user_id,
        )

        validate_account_spy.assert_called_once_with(
            account_service.account_repository,
            user_id,
            existing_account.id,
            allow_archived=True,
            loc=None,
        )

        account_repo_mock.update.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()

        transaction_repo_mock.get_balance.assert_called_once_with(
            existing_account.id,
        )

    async def test_update_account_does_not_change_currency(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
        data: AccountUpdate,
    ):
        original_currency = existing_account.currency_code

        account_repo_mock.get_by_id.return_value = existing_account
        account_repo_mock.get_by_user_and_name.return_value = None
        account_repo_mock.update.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        await account_service.update_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        call_args = account_repo_mock.update.call_args[0][0]

        assert call_args.currency_code == original_currency

    async def test_update_account_archived_allowed(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
        data: AccountUpdate,
    ):
        existing_account.archived_at = datetime.now(UTC)

        account_repo_mock.get_by_id.return_value = existing_account
        account_repo_mock.get_by_user_and_name.return_value = None
        account_repo_mock.update.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        result = await account_service.update_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.name == data.name

        account_repo_mock.update.assert_called_once()

    async def test_update_account_not_found(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        data: AccountUpdate,
    ):
        account_repo_mock.get_by_id.return_value = None

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.update_account(999, data, 1)

        account_repo_mock.update.assert_not_called()

    async def test_update_account_wrong_owner(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
        data: AccountUpdate,
    ):
        wrong_user_id = existing_account.user_id + 1

        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.update_account(
                existing_account.id,
                data,
                wrong_user_id,
            )

        account_repo_mock.update.assert_not_called()

    async def test_update_account_duplicate_name(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
        existing_currency: Currency,
        data: AccountUpdate,
    ):
        account_repo_mock.get_by_id.return_value = existing_account

        duplicate = make_account(
            id=existing_account.id + 1,
            name=data.name,
            currency_code=existing_currency.code,
            user_id=existing_account.user_id,
        )
        account_repo_mock.get_by_user_and_name.return_value = duplicate

        with pytest.raises(ValueExistsException, match="Account with this name exists"):
            await account_service.update_account(
                existing_account.id,
                data,
                existing_account.user_id,
            )

        account_repo_mock.update.assert_not_called()

    async def test_update_account_same_name_allowed(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
        data: AccountUpdate,
    ):
        data.name = existing_account.name

        account_repo_mock.get_by_id.return_value = existing_account
        account_repo_mock.get_by_user_and_name.return_value = existing_account
        account_repo_mock.update.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        result = await account_service.update_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.name == existing_account.name

        account_repo_mock.update.assert_called_once()

    async def test_update_account_changes_type_and_credit_limit(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        data = AccountUpdate(
            name=existing_account.name, type=AccountType.OTHER, credit_limit=CREDIT_LIMIT
        )
        account_repo_mock.get_by_id.return_value = existing_account
        account_repo_mock.get_by_user_and_name.return_value = existing_account
        account_repo_mock.update.side_effect = as_persisted
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        result = await account_service.update_account(
            existing_account.id, data, existing_account.user_id
        )

        assert_model_fields(
            account_repo_mock.update.call_args[0][0],
            type=data.type,
            credit_limit=data.credit_limit,
        )
        assert result.type == data.type
        assert result.credit_limit == data.credit_limit


class TestArchiveAccount:
    async def test_archive_account_success(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account

        await account_service.archive_account(
            existing_account.id,
            existing_account.user_id,
        )

        account_repo_mock.archive.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()

    async def test_archive_account_not_found(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        unit_of_work_mock: UnitOfWork,
    ):
        account_repo_mock.get_by_id.return_value = None

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.archive_account(999, 1)

        account_repo_mock.archive.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_archive_account_wrong_owner(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
    ):
        wrong_user_id = existing_account.user_id + 1

        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.archive_account(existing_account.id, wrong_user_id)

        account_repo_mock.archive.assert_not_called()

    async def test_archive_account_already_archived(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
    ):
        existing_account.archived_at = datetime.now(UTC)

        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotAllowedActionException, match="Account is archived"):
            await account_service.archive_account(
                existing_account.id,
                existing_account.user_id,
            )

        account_repo_mock.archive.assert_not_called()


class TestRestoreAccount:
    async def test_restore_account_success(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        existing_account.archived_at = datetime.now(UTC)

        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("0")

        result = await account_service.restore_account(
            existing_account.id,
            existing_account.user_id,
        )

        assert result == to_response(existing_account, Decimal("0"))

        call_args = account_repo_mock.restore.call_args[0][0]
        assert_model_fields(
            call_args,
            name=existing_account.name,
            currency_code=existing_account.currency_code,
            user_id=existing_account.user_id,
        )
        account_repo_mock.restore.assert_called_once()

        unit_of_work_mock.commit.assert_awaited_once()

        transaction_repo_mock.get_balance.assert_called_once_with(
            existing_account.id,
        )

    async def test_restore_account_not_found(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        unit_of_work_mock: UnitOfWork,
    ):
        account_repo_mock.get_by_id.return_value = None

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.restore_account(999, 1)

        account_repo_mock.restore.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_restore_account_wrong_owner(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
    ):
        existing_account.archived_at = datetime.now(UTC)
        wrong_user_id = existing_account.user_id + 1

        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.restore_account(existing_account.id, wrong_user_id)

        account_repo_mock.restore.assert_not_called()

    async def test_restore_account_not_archived(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account

        with pytest.raises(NotAllowedActionException, match="Account is not archived"):
            await account_service.restore_account(
                existing_account.id,
                existing_account.user_id,
            )

        account_repo_mock.restore.assert_not_called()


class TestReconcileAccount:
    @pytest.fixture(autouse=True)
    def account_currency(
        self, currency_repo_mock: CurrencyRepository, existing_currency: Currency
    ) -> Currency:
        """The amount is checked against the account currency, which is read from the repository."""
        currency_repo_mock.get_by_code.return_value = existing_currency

        return existing_currency

    async def test_reconcile_account_positive_difference(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("4700.00")

        data = AccountReconcile(actual_balance=Decimal("5000.00"))

        result = await account_service.reconcile_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.adjusted is True
        assert result.difference == Decimal("300.00")
        assert result.account.balance == Decimal("5000.00")

        call_args = transaction_repo_mock.add.call_args[0][0]
        assert_model_fields(
            call_args,
            type=TransactionType.INCOME,
            kind=TransactionKind.ADJUSTMENT,
            amount=Decimal("300.00"),
            currency_code=existing_account.currency_code,
            account_id=existing_account.id,
            user_id=existing_account.user_id,
            category_id=None,
        )

        unit_of_work_mock.commit.assert_awaited_once()

    async def test_reconcile_account_negative_difference(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("5000.00")

        data = AccountReconcile(actual_balance=Decimal("4700.00"))

        result = await account_service.reconcile_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.adjusted is True
        assert result.difference == Decimal("-300.00")
        assert result.account.balance == Decimal("4700.00")

        call_args = transaction_repo_mock.add.call_args[0][0]
        assert_model_fields(
            call_args,
            type=TransactionType.EXPENSE,
            kind=TransactionKind.ADJUSTMENT,
            amount=Decimal("300.00"),
        )

    async def test_reconcile_account_no_difference_creates_nothing(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("5000.00")

        data = AccountReconcile(actual_balance=Decimal("5000.00"))

        result = await account_service.reconcile_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.adjusted is False
        assert result.difference == Decimal("0")
        assert result.account.balance == Decimal("5000.00")

        transaction_repo_mock.add.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_reconcile_account_to_zero(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = Decimal("500.00")

        data = AccountReconcile(actual_balance=Decimal("0"))

        result = await account_service.reconcile_account(
            existing_account.id,
            data,
            existing_account.user_id,
        )

        assert result.adjusted is True
        assert result.difference == Decimal("-500.00")
        assert result.account.balance == Decimal("0")

    async def test_reconcile_account_archived_fails(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        existing_account.archived_at = datetime.now(UTC)

        account_repo_mock.get_by_id.return_value = existing_account

        data = AccountReconcile(actual_balance=Decimal("5000.00"))

        with pytest.raises(
            NotAllowedActionException, match="Archived account is not allowed to use"
        ):
            await account_service.reconcile_account(
                existing_account.id,
                data,
                existing_account.user_id,
            )

        transaction_repo_mock.add.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()

    async def test_reconcile_account_not_found(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
    ):
        account_repo_mock.get_by_id.return_value = None

        data = AccountReconcile(actual_balance=Decimal("5000.00"))

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.reconcile_account(999, data, 1)

        transaction_repo_mock.add.assert_not_called()

    async def test_reconcile_account_wrong_owner(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        existing_account: Account,
    ):
        wrong_user_id = existing_account.user_id + 1

        account_repo_mock.get_by_id.return_value = existing_account

        data = AccountReconcile(actual_balance=Decimal("5000.00"))

        with pytest.raises(NotFoundException, match="Account not found"):
            await account_service.reconcile_account(
                existing_account.id,
                data,
                wrong_user_id,
            )

        transaction_repo_mock.add.assert_not_called()

    async def test_reconcile_account_difference_over_max_fails(
        self,
        account_service: AccountService,
        account_repo_mock: AccountRepository,
        transaction_repo_mock: TransactionRepository,
        unit_of_work_mock: UnitOfWork,
        existing_account: Account,
    ):
        """Both balances fit the column, but the adjustment amount between them does not."""
        account_repo_mock.get_by_id.return_value = existing_account
        transaction_repo_mock.get_balance.return_value = -MAX_AMOUNT

        data = AccountReconcile(actual_balance=MAX_AMOUNT)

        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            await account_service.reconcile_account(
                existing_account.id,
                data,
                existing_account.user_id,
            )

        assert exc_info.value.errors[0].loc == ("actual_balance",)
        assert exc_info.value.errors[0].code == FieldErrorCode.LESS_THAN_EQUAL

        transaction_repo_mock.add.assert_not_called()

        unit_of_work_mock.commit.assert_not_awaited()
