import structlog

from app.core import UnitOfWork
from app.core.error_codes import ErrorCode
from app.core.exceptions import NotAllowedActionException
from app.models import Account, Currency, Transaction, TransactionKind, TransactionSplit
from app.repositories import (
    AccountRepository,
    CategoryRepository,
    CurrencyRepository,
    TransactionRepository,
    TransactionSplitRepository,
)
from app.schemas import (
    CursorPage,
    TransactionCreate,
    TransactionFilters,
    TransactionListItem,
    TransactionPosition,
    TransactionResponse,
    TransactionSplitResponse,
    TransactionUpdate,
)
from app.services import validators

logger = structlog.get_logger()


class TransactionService:
    def __init__(
        self,
        transaction_repository: TransactionRepository,
        transaction_split_repository: TransactionSplitRepository,
        account_repository: AccountRepository,
        category_repository: CategoryRepository,
        currency_repository: CurrencyRepository,
        unit_of_work: UnitOfWork,
    ):
        self.transaction_repository = transaction_repository
        self.transaction_split_repository = transaction_split_repository
        self.account_repository = account_repository
        self.category_repository = category_repository
        self.currency_repository = currency_repository
        self.unit_of_work = unit_of_work

    async def create_transaction(
        self, data: TransactionCreate, user_id: int
    ) -> TransactionResponse:
        await validators.validate_category(
            self.category_repository,
            user_id,
            data.category_id,
            loc=("category_id",),
            expected_type=data.type,
        )

        if data.splits is not None:
            await validators.validate_split_categories(
                self.category_repository, user_id, data.splits, expected_type=data.type
            )

        currency = await validators.validate_currency(
            self.currency_repository, data.currency_code, loc=("currency_code",)
        )

        account = await validators.validate_account(
            self.account_repository, user_id, data.account_id, loc=("account_id",)
        )

        settled_amount = validators.resolve_settled_amount(
            account, data.currency_code, data.amount, data.settled_amount
        )

        account_currency = await self._validate_decimal_places(data, currency, account)

        new_transaction = Transaction(
            type=data.type,
            kind=TransactionKind.REGULAR,
            amount=data.amount,
            settled_amount=settled_amount,
            settled_currency_code=account.currency_code,
            description=data.description,
            account_id=data.account_id,
            user_id=user_id,
            category_id=data.category_id,
            currency_code=data.currency_code,
            date=data.date,
        )

        created_transaction = await self.transaction_repository.add(new_transaction)

        splits: list[TransactionSplit] = []

        if data.splits is not None:
            settled_amounts = validators.resolve_splits(
                data.amount, settled_amount, data.splits, settled_currency=account_currency
            )

            splits = [
                TransactionSplit(
                    transaction_id=created_transaction.id,
                    category_id=split.category_id,
                    amount=split.amount,
                    settled_amount=split_settled,
                    description=split.description,
                )
                for split, split_settled in zip(data.splits, settled_amounts, strict=True)
            ]

            await self.transaction_split_repository.add_all(splits)

        await self.unit_of_work.commit()

        logger.info(
            "transaction_create_success", user_id=user_id, transaction_id=created_transaction.id
        )

        return self._to_response(created_transaction, splits=splits)

    async def get_transaction(self, transaction_id: int, user_id: int) -> TransactionResponse:
        existing_transaction = await validators.validate_transaction(
            self.transaction_repository, user_id, transaction_id
        )

        counterpart_account_id = None

        if existing_transaction.transfer_group_id is not None:
            counterparts = await self.transaction_repository.get_counterpart_account_ids(
                [existing_transaction.transfer_group_id], user_id
            )
            counterpart_account_id = counterparts.get(existing_transaction.id)

        splits = await self.transaction_split_repository.get_by_transaction(transaction_id)

        return self._to_response(existing_transaction, counterpart_account_id, splits)

    async def get_user_transactions(
        self,
        user_id: int,
        filters: TransactionFilters,
        limit: int = 20,
        after: TransactionPosition | None = None,
    ) -> CursorPage[TransactionListItem]:
        rows = await self.transaction_repository.get_by_user(user_id, filters, limit + 1, after)

        has_more = len(rows) > limit
        transactions = rows[:limit]

        next_cursor = None

        if has_more:
            # From the last row of the page, not from rows[-1]: that one is the extra row, and a
            # cursor built from it would make the next page skip it
            last = transactions[-1]
            next_cursor = filters.cursor_after((last.date, last.id))

        group_ids = [
            transaction.transfer_group_id
            for transaction in transactions
            if transaction.transfer_group_id is not None
        ]

        counterparts: dict[int, int] = {}

        if group_ids:
            counterparts = await self.transaction_repository.get_counterpart_account_ids(
                group_ids, user_id
            )

        transaction_ids = [transaction.id for transaction in transactions]

        ids_with_splits: set[int] = set()

        if transaction_ids:
            ids_with_splits = (
                await self.transaction_split_repository.get_transaction_ids_with_splits(
                    transaction_ids
                )
            )

        return CursorPage(
            items=[
                self._to_list_item(
                    transaction,
                    counterparts.get(transaction.id),
                    transaction.id in ids_with_splits,
                )
                for transaction in transactions
            ],
            limit=limit,
            next_cursor=next_cursor,
        )

    async def update_transaction(
        self,
        transaction_id: int,
        data: TransactionUpdate,
        user_id: int,
    ) -> TransactionResponse:
        existing_transaction = await validators.validate_transaction(
            self.transaction_repository, user_id, transaction_id
        )

        if existing_transaction.kind == TransactionKind.TRANSFER:
            raise NotAllowedActionException(
                "Transfer cannot be edited one side at a time",
                code=ErrorCode.PARTIAL_UPDATE_NOT_ALLOWED,
            )

        type_changed = data.type != existing_transaction.type
        category_changed = data.category_id != existing_transaction.category_id
        currency_changed = data.currency_code != existing_transaction.currency_code
        account_changed = data.account_id != existing_transaction.account_id

        await validators.validate_category(
            self.category_repository,
            user_id,
            data.category_id,
            allow_archived=not category_changed,
            loc=("category_id",),
            expected_type=data.type if category_changed or type_changed else None,
        )

        old_splits = await self.transaction_split_repository.get_by_transaction(transaction_id)

        if data.splits is not None:
            old_category_ids = {
                split.category_id for split in old_splits if split.category_id is not None
            }
            # A category already used by this transaction stays allowed even if archived later;
            # attaching a new archived one is not. Old assignments are checked for compatible
            # types only when the transaction direction changes.
            await validators.validate_split_categories(
                self.category_repository,
                user_id,
                data.splits,
                expected_type=data.type,
                archived_allowed_ids=old_category_ids,
                type_exempt_ids=old_category_ids if not type_changed else frozenset(),
            )

        currency = await validators.validate_currency(
            self.currency_repository,
            data.currency_code,
            allow_inactive=not currency_changed,
            loc=("currency_code",),
        )

        account = await validators.validate_account(
            self.account_repository,
            user_id,
            data.account_id,
            allow_archived=not account_changed,
            loc=("account_id",),
        )

        settled_amount = validators.resolve_settled_amount(
            account, data.currency_code, data.amount, data.settled_amount
        )

        account_currency = await self._validate_decimal_places(data, currency, account)

        existing_transaction.category_id = data.category_id
        existing_transaction.currency_code = data.currency_code
        existing_transaction.date = data.date
        existing_transaction.description = data.description
        existing_transaction.type = data.type
        existing_transaction.amount = data.amount
        existing_transaction.account_id = data.account_id
        existing_transaction.settled_amount = settled_amount
        existing_transaction.settled_currency_code = account.currency_code

        updated_transaction = await self.transaction_repository.update(existing_transaction)

        splits: list[TransactionSplit] = []

        if old_splits:
            await self.transaction_split_repository.delete_by_transaction(transaction_id)

        if data.splits is not None:
            settled_amounts = validators.resolve_splits(
                data.amount, settled_amount, data.splits, settled_currency=account_currency
            )

            splits = [
                TransactionSplit(
                    transaction_id=transaction_id,
                    category_id=split.category_id,
                    amount=split.amount,
                    settled_amount=split_settled,
                    description=split.description,
                )
                for split, split_settled in zip(data.splits, settled_amounts, strict=True)
            ]

            await self.transaction_split_repository.add_all(splits)

        await self.unit_of_work.commit()

        logger.info(
            "transaction_update_success", user_id=user_id, transaction_id=updated_transaction.id
        )

        return self._to_response(updated_transaction, splits=splits)

    async def delete_transaction(
        self,
        transaction_id: int,
        user_id: int,
    ) -> None:
        existing_transaction = await validators.validate_transaction(
            self.transaction_repository, user_id, transaction_id
        )

        if (
            existing_transaction.kind == TransactionKind.TRANSFER
            and existing_transaction.transfer_group_id is not None
        ):
            await self.transaction_repository.delete_by_transfer_group(
                existing_transaction.transfer_group_id,
                user_id,
            )

            await self.unit_of_work.commit()

            logger.info(
                "transfer_delete_via_transaction_success",
                user_id=user_id,
                transaction_id=transaction_id,
                transfer_group_id=str(existing_transaction.transfer_group_id),
            )
        else:
            await self.transaction_repository.delete(existing_transaction)

            await self.unit_of_work.commit()

            logger.info(
                "transaction_delete_success", user_id=user_id, transaction_id=transaction_id
            )

    def _to_list_item(
        self,
        transaction: Transaction,
        counterpart_account_id: int | None = None,
        has_splits: bool = False,
    ) -> TransactionListItem:
        response = TransactionListItem.model_validate(transaction)
        response.counterpart_account_id = counterpart_account_id
        response.has_splits = has_splits

        return response

    async def _validate_decimal_places(
        self, data: TransactionCreate, currency: Currency, account: Account
    ) -> Currency:
        """Check every amount of the request against its own currency in one go.

        Runs after resolve_settled_amount: a settled amount that is still given here
        is in the account currency, which differs from the transaction currency.
        Same currency: the settled amount is the amount itself, checked once as amount.

        Returns:
            Account currency, the step the settled parts of the splits are rounded to
        """
        # The account currency comes from stored data, not the body: no active check, no loc
        account_currency = (
            currency
            if account.currency_code == currency.code
            else await validators.validate_currency(
                self.currency_repository, account.currency_code, allow_inactive=True, loc=None
            )
        )

        amounts = validators.amounts_with_splits(data.amount, data.splits, currency)

        if data.settled_amount is not None:
            amounts.append((data.settled_amount, account_currency, ("settled_amount",)))

        validators.validate_decimal_places(amounts)

        return account_currency

    def _to_response(
        self,
        transaction: Transaction,
        counterpart_account_id: int | None = None,
        splits: list[TransactionSplit] | None = None,
    ) -> TransactionResponse:
        response = TransactionResponse.model_validate(transaction)
        response.counterpart_account_id = counterpart_account_id
        response.splits = (
            [TransactionSplitResponse.model_validate(split) for split in splits] if splits else None
        )
        response.has_splits = bool(splits)

        return response
