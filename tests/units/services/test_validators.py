from datetime import UTC, datetime
from decimal import Decimal

import pytest
from structlog.testing import capture_logs

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.core.exceptions import (
    FieldError,
    NotAllowedActionException,
    NotFoundException,
    ValidationException,
)
from app.models import (
    Account,
    Budget,
    Category,
    CategoryType,
    Currency,
    Transaction,
    TransactionTemplate,
    TransactionType,
)
from app.repositories import (
    BudgetRepository,
    CategoryRepository,
    CurrencyRepository,
    TransactionRepository,
    TransactionTemplateRepository,
)
from app.schemas import TransactionSplitCreate
from app.services.validators import (
    resolve_settled_amount,
    resolve_splits,
    validate_budget,
    validate_category,
    validate_currency,
    validate_decimal_places,
    validate_split_categories,
    validate_template,
    validate_transaction,
)
from tests.units.services.helpers import assert_model_fields, make_category


class TestValidateCategory:
    @pytest.mark.parametrize(
        "category_type, expected_type",
        [
            (CategoryType.EXPENSE, TransactionType.EXPENSE),
            (CategoryType.INCOME, TransactionType.INCOME),
            (CategoryType.ANY, TransactionType.EXPENSE),
            (CategoryType.ANY, TransactionType.INCOME),
            (CategoryType.EXPENSE, None),
            (CategoryType.INCOME, None),
            (CategoryType.ANY, None),
        ],
    )
    async def test_validate_category_compatible_type_allowed(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        category_type: CategoryType,
        expected_type: TransactionType | None,
    ):
        """
        GIVEN: Category is compatible, or the type check is disabled
        WHEN: validate_category called with expected_type
        THEN: Returns the same category instance
        """
        existing_category.type = category_type
        category_repo_mock.get_by_id.return_value = existing_category

        result = await validate_category(
            category_repo_mock,
            existing_category.user_id,
            existing_category.id,
            loc=("category_id",),
            expected_type=expected_type,
        )

        assert result is existing_category
        category_repo_mock.get_by_id.assert_called_once_with(existing_category.id)

    @pytest.mark.parametrize(
        "category_type, expected_type",
        [
            (CategoryType.EXPENSE, TransactionType.INCOME),
            (CategoryType.INCOME, TransactionType.EXPENSE),
        ],
    )
    async def test_validate_category_opposite_type_not_allowed(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        category_type: CategoryType,
        expected_type: TransactionType,
    ):
        """
        GIVEN: Category has the opposite direction to the requested transaction
        WHEN: validate_category called with expected_type
        THEN: NotAllowedActionException raised
        """
        existing_category.type = category_type
        category_repo_mock.get_by_id.return_value = existing_category

        with pytest.raises(
            NotAllowedActionException,
            match="Category type is not compatible with this operation",
        ):
            await validate_category(
                category_repo_mock,
                existing_category.user_id,
                existing_category.id,
                loc=("category_id",),
                expected_type=expected_type,
            )

        category_repo_mock.get_by_id.assert_called_once_with(existing_category.id)

    async def test_validate_category_success(
        self, category_repo_mock: CategoryRepository, existing_category: Category
    ):
        """
        GIVEN: Category exists, owned by user, not archived
        WHEN: validate_category called
        THEN: Returns the same category instance
        """

        category_repo_mock.get_by_id.return_value = existing_category

        result = await validate_category(
            category_repo_mock,
            existing_category.user_id,
            existing_category.id,
            loc=("category_id",),
        )

        assert result is existing_category

        assert_model_fields(
            result,
            id=existing_category.id,
            name=existing_category.name,
            user_id=existing_category.user_id,
        )

        category_repo_mock.get_by_id.assert_called_once_with(existing_category.id)

    async def test_validate_category_without_category(
        self,
        category_repo_mock: CategoryRepository,
    ):
        """
        GIVEN: category_id is None
        WHEN: validate_category called
        THEN: Returns None, no repository call
        """

        category_repo_mock.get_by_id.return_value = None

        result = await validate_category(category_repo_mock, 1, None, loc=("category_id",))

        assert result is None

        category_repo_mock.get_by_id.assert_not_called()

    async def test_validate_category_not_found_category(
        self,
        category_repo_mock: CategoryRepository,
    ):
        """
        GIVEN: Category doesn't exist
        WHEN: validate_category called
        THEN: NotFoundException raised
        """

        wrong_category_id = 999
        category_repo_mock.get_by_id.return_value = None

        with pytest.raises(NotFoundException, match="Category not found"):
            await validate_category(category_repo_mock, 1, wrong_category_id, loc=("category_id",))

        category_repo_mock.get_by_id.assert_called_once_with(wrong_category_id)

    async def test_validate_category_wrong_owner(
        self, category_repo_mock: CategoryRepository, existing_category: Category
    ):
        """
        GIVEN: Category exists but owned by different user
        WHEN: validate_category called with wrong user_id
        THEN: NotFoundException raised — same answer as for a missing category,
            so the response cannot be used to probe which ids exist
        """

        category_repo_mock.get_by_id.return_value = existing_category

        wrong_user_id = existing_category.user_id + 1

        with pytest.raises(NotFoundException, match="Category not found"):
            await validate_category(
                category_repo_mock, wrong_user_id, existing_category.id, loc=("category_id",)
            )

        category_repo_mock.get_by_id.assert_called_once_with(existing_category.id)

    async def test_validate_category_wrong_owner_logs_permission_denied(
        self, category_repo_mock: CategoryRepository, existing_category: Category
    ):
        """
        GIVEN: Category exists but owned by different user
        WHEN: validate_category called with wrong user_id
        THEN: category_permission_denied written to the log — the log is the only
            place where "foreign" stays distinguishable from "missing"
        """

        category_repo_mock.get_by_id.return_value = existing_category

        wrong_user_id = existing_category.user_id + 1

        with capture_logs() as logs:
            with pytest.raises(NotFoundException):
                await validate_category(
                    category_repo_mock, wrong_user_id, existing_category.id, loc=("category_id",)
                )

        assert [log["event"] for log in logs] == ["category_permission_denied"]

    async def test_validate_category_not_found_logs_nothing(
        self,
        category_repo_mock: CategoryRepository,
    ):
        """
        GIVEN: Category doesn't exist
        WHEN: validate_category called
        THEN: Nothing written to the log — the event marks a foreign resource,
            not every failed lookup
        """

        wrong_category_id = 999
        category_repo_mock.get_by_id.return_value = None

        with capture_logs() as logs:
            with pytest.raises(NotFoundException):
                await validate_category(
                    category_repo_mock, 1, wrong_category_id, loc=("category_id",)
                )

        assert logs == []

    async def test_validate_category_archived_category(
        self, category_repo_mock: CategoryRepository, existing_category: Category
    ):
        """
        GIVEN: Category exists but is archived
        WHEN: validate_category called
        THEN: NotAllowedActionException raised
        """

        category_repo_mock.get_by_id.return_value = existing_category
        existing_category.archived_at = datetime.now(UTC)

        with pytest.raises(
            NotAllowedActionException, match="Archived category is not allowed to use"
        ):
            await validate_category(
                category_repo_mock,
                existing_category.user_id,
                existing_category.id,
                loc=("category_id",),
            )

        category_repo_mock.get_by_id.assert_called_once_with(existing_category.id)


class TestValidateSplitCategories:
    @pytest.fixture
    def splits(self, existing_category: Category) -> list[TransactionSplitCreate]:
        split_amount = Decimal("50.00")
        return [
            TransactionSplitCreate(category_id=existing_category.id, amount=split_amount),
            TransactionSplitCreate(category_id=None, amount=split_amount),
        ]

    @pytest.fixture
    def second_category(self, existing_category: Category) -> Category:
        return make_category(id=existing_category.id + 1, user_id=existing_category.user_id)

    async def test_validate_split_categories_success(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [second_category, existing_category]

        result = await validate_split_categories(
            category_repo_mock,
            existing_category.user_id,
            splits,
            expected_type=TransactionType.EXPENSE,
        )

        assert result is None
        category_repo_mock.get_by_ids.assert_called_once_with(
            {existing_category.id, second_category.id}
        )
        category_repo_mock.get_by_id.assert_not_called()

    async def test_validate_split_categories_without_splits(
        self, category_repo_mock: CategoryRepository, existing_category: Category
    ):
        result = await validate_split_categories(
            category_repo_mock,
            existing_category.user_id,
            [],
            expected_type=TransactionType.EXPENSE,
        )

        assert result is None
        category_repo_mock.get_by_ids.assert_not_called()

    async def test_validate_split_categories_without_categories(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        splits[0].category_id = None

        result = await validate_split_categories(
            category_repo_mock,
            existing_category.user_id,
            splits,
            expected_type=TransactionType.EXPENSE,
        )

        assert result is None
        category_repo_mock.get_by_ids.assert_not_called()

    async def test_validate_split_categories_two_archived_categories(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        archived_at = datetime.now(UTC)
        existing_category.archived_at = archived_at
        second_category.archived_at = archived_at
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [second_category, existing_category]
        detail = "Archived category is not allowed to use"

        with pytest.raises(NotAllowedActionException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.ARCHIVED
        assert exc_info.value.errors == [
            FieldError(("splits", 0, "category_id"), ErrorCode.ARCHIVED, detail),
            FieldError(("splits", 1, "category_id"), ErrorCode.ARCHIVED, detail),
        ]

    async def test_validate_split_categories_repeated_category_reports_both_rows(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        existing_category.archived_at = datetime.now(UTC)
        splits[1].category_id = existing_category.id
        category_repo_mock.get_by_ids.return_value = [existing_category]
        detail = "Archived category is not allowed to use"

        with pytest.raises(NotAllowedActionException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.ARCHIVED
        assert exc_info.value.errors == [
            FieldError(("splits", 0, "category_id"), ErrorCode.ARCHIVED, detail),
            FieldError(("splits", 1, "category_id"), ErrorCode.ARCHIVED, detail),
        ]
        category_repo_mock.get_by_ids.assert_called_once_with({existing_category.id})

    async def test_validate_split_categories_not_found_before_archived_and_type(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        missing_category_id = second_category.id + 1
        existing_category.archived_at = datetime.now(UTC)
        second_category.type = CategoryType.INCOME
        splits[1].category_id = missing_category_id
        splits.append(splits[0].model_copy(update={"category_id": second_category.id}))
        category_repo_mock.get_by_ids.return_value = [existing_category, second_category]
        detail = "Category not found"

        with pytest.raises(NotFoundException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.NOT_FOUND
        assert exc_info.value.errors == [
            FieldError(("splits", 1, "category_id"), ErrorCode.NOT_FOUND, detail)
        ]

    async def test_validate_split_categories_missing_and_foreign_categories(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        missing_category_id = second_category.id + 1
        second_category.user_id = existing_category.user_id + 1
        splits[0].category_id = missing_category_id
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [second_category]
        detail = "Category not found"

        with capture_logs() as logs:
            with pytest.raises(NotFoundException, match=detail) as exc_info:
                await validate_split_categories(
                    category_repo_mock,
                    existing_category.user_id,
                    splits,
                    expected_type=TransactionType.EXPENSE,
                )

        assert exc_info.value.code == ErrorCode.NOT_FOUND
        assert exc_info.value.errors == [
            FieldError(("splits", 0, "category_id"), ErrorCode.NOT_FOUND, detail),
            FieldError(("splits", 1, "category_id"), ErrorCode.NOT_FOUND, detail),
        ]
        assert [log["event"] for log in logs] == ["category_permission_denied"]
        assert logs[0]["user_id"] == existing_category.user_id
        assert logs[0]["category_id"] == second_category.id

    async def test_validate_split_categories_foreign_archived_category_not_found(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        second_category.user_id = existing_category.user_id + 1
        second_category.archived_at = datetime.now(UTC)
        second_category.type = CategoryType.INCOME
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [existing_category, second_category]
        detail = "Category not found"

        with pytest.raises(NotFoundException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.NOT_FOUND
        assert exc_info.value.errors == [
            FieldError(("splits", 1, "category_id"), ErrorCode.NOT_FOUND, detail)
        ]

    async def test_validate_split_categories_archived_before_type_mismatch(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        existing_category.type = CategoryType.INCOME
        second_category.archived_at = datetime.now(UTC)
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [existing_category, second_category]
        detail = "Archived category is not allowed to use"

        with pytest.raises(NotAllowedActionException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.ARCHIVED
        assert exc_info.value.errors == [
            FieldError(("splits", 1, "category_id"), ErrorCode.ARCHIVED, detail)
        ]

    async def test_validate_split_categories_archived_allowed_ids(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        existing_category.archived_at = datetime.now(UTC)
        category_repo_mock.get_by_ids.return_value = [existing_category]

        result = await validate_split_categories(
            category_repo_mock,
            existing_category.user_id,
            splits,
            expected_type=TransactionType.EXPENSE,
            archived_allowed_ids={existing_category.id},
        )

        assert result is None

    async def test_validate_split_categories_two_incompatible_categories(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        existing_category.type = CategoryType.INCOME
        second_category.type = CategoryType.INCOME
        splits[1].category_id = second_category.id
        category_repo_mock.get_by_ids.return_value = [second_category, existing_category]
        detail = "Category type is not compatible with this operation"

        with pytest.raises(NotAllowedActionException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.TYPE_MISMATCH
        assert exc_info.value.errors == [
            FieldError(("splits", 0, "category_id"), ErrorCode.TYPE_MISMATCH, detail),
            FieldError(("splits", 1, "category_id"), ErrorCode.TYPE_MISMATCH, detail),
        ]

    async def test_validate_split_categories_type_exempt_ids(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        existing_category.type = CategoryType.INCOME
        category_repo_mock.get_by_ids.return_value = [existing_category]

        result = await validate_split_categories(
            category_repo_mock,
            existing_category.user_id,
            splits,
            expected_type=TransactionType.EXPENSE,
            type_exempt_ids={existing_category.id},
        )

        assert result is None

    async def test_validate_split_categories_errors_sorted_by_row_index(
        self,
        category_repo_mock: CategoryRepository,
        existing_category: Category,
        second_category: Category,
        splits: list[TransactionSplitCreate],
    ):
        archived_at = datetime.now(UTC)
        existing_category.archived_at = archived_at
        second_category.archived_at = archived_at
        splits[1].category_id = second_category.id
        splits.append(splits[0].model_copy())
        category_repo_mock.get_by_ids.return_value = [second_category, existing_category]
        detail = "Archived category is not allowed to use"

        with pytest.raises(NotAllowedActionException, match=detail) as exc_info:
            await validate_split_categories(
                category_repo_mock,
                existing_category.user_id,
                splits,
                expected_type=TransactionType.EXPENSE,
            )

        assert exc_info.value.code == ErrorCode.ARCHIVED
        assert exc_info.value.errors == [
            FieldError(("splits", 0, "category_id"), ErrorCode.ARCHIVED, detail),
            FieldError(("splits", 1, "category_id"), ErrorCode.ARCHIVED, detail),
            FieldError(("splits", 2, "category_id"), ErrorCode.ARCHIVED, detail),
        ]


class TestValidateCurrency:
    async def test_validate_currency_success(
        self, currency_repo_mock: CurrencyRepository, existing_currency: Currency
    ):
        """
        GIVEN: Currency exists and is active
        WHEN: validate_currency called
        THEN: Returns the same currency instance
        """
        currency_repo_mock.get_by_code.return_value = existing_currency

        result = await validate_currency(
            currency_repo_mock, existing_currency.code, loc=("currency_code",)
        )

        assert result is existing_currency

        assert_model_fields(
            result,
            code=existing_currency.code,
            name=existing_currency.name,
            is_active=existing_currency.is_active,
        )

        currency_repo_mock.get_by_code.assert_called_once_with(existing_currency.code)

    async def test_validate_currency_not_found(
        self,
        currency_repo_mock: CurrencyRepository,
    ):
        """
        GIVEN: Currency doesn't exist
        WHEN: validate_currency called
        THEN: NotFoundException raised
        """

        currency_repo_mock.get_by_code.return_value = None

        wrong_currency_code = "UAH"

        with pytest.raises(NotFoundException, match="Currency not found"):
            await validate_currency(currency_repo_mock, wrong_currency_code, loc=("currency_code",))

        currency_repo_mock.get_by_code.assert_called_once_with(wrong_currency_code)

    async def test_validate_currency_inactive(
        self, currency_repo_mock: CurrencyRepository, existing_currency: Currency
    ):
        """
        GIVEN: Currency is inactive
        WHEN: validate_currency called
        THEN: NotAllowedActionException raised
        """

        existing_currency.is_active = False
        currency_repo_mock.get_by_code.return_value = existing_currency

        with pytest.raises(NotAllowedActionException, match="Currency is not active"):
            await validate_currency(
                currency_repo_mock, existing_currency.code, loc=("currency_code",)
            )

        currency_repo_mock.get_by_code.assert_called_once_with(existing_currency.code)


class TestValidateDecimalPlaces:
    @pytest.mark.parametrize(
        "amount",
        [
            pytest.param(Decimal("0.5"), id="positive"),
            pytest.param(Decimal("-0.5"), id="negative"),
        ],
    )
    def test_validate_decimal_places_fraction_in_whole_currency_raises_validation_error(
        self, yen_currency: Currency, amount: Decimal
    ):
        """
        GIVEN: A currency without a fractional part and an amount with one
        WHEN: validate_decimal_places called
        THEN: ValidationException raised for that amount's field
        """
        loc = ("amount",)

        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            validate_decimal_places([(amount, yen_currency, loc)])

        assert [(error.loc, error.code) for error in exc_info.value.errors] == [
            (loc, FieldErrorCode.DECIMAL_MAX_PLACES)
        ]

    @pytest.mark.parametrize(
        "amount",
        [
            pytest.param(Decimal("5"), id="positive"),
            pytest.param(Decimal("-5"), id="negative"),
            pytest.param(Decimal("5.00"), id="zero_fraction"),
        ],
    )
    def test_validate_decimal_places_whole_amount_in_whole_currency_success(
        self, yen_currency: Currency, amount: Decimal
    ):
        """
        GIVEN: A currency without a fractional part and a whole amount
        WHEN: validate_decimal_places called
        THEN: Nothing raised
        """
        validate_decimal_places([(amount, yen_currency, ("amount",))])

    def test_validate_decimal_places_cents_in_two_place_currency_success(
        self, existing_currency: Currency
    ):
        """
        GIVEN: A currency with two decimal places and an amount of a few cents
        WHEN: validate_decimal_places called
        THEN: Nothing raised
        """
        validate_decimal_places([(Decimal("0.05"), existing_currency, ("amount",))])

    def test_validate_decimal_places_two_fractions_raises_one_error_per_amount(
        self, yen_currency: Currency
    ):
        """
        GIVEN: Two amounts with a fractional part and a whole one between them
        WHEN: validate_decimal_places called
        THEN: One ValidationException lists both fractional amounts, in input order
        """
        first_loc = ("splits", 0, "amount")
        whole_loc = ("splits", 1, "amount")
        last_loc = ("splits", 2, "amount")

        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            validate_decimal_places(
                [
                    (Decimal("100.50"), yen_currency, first_loc),
                    (Decimal("200"), yen_currency, whole_loc),
                    (Decimal("299.50"), yen_currency, last_loc),
                ]
            )

        assert [(error.loc, error.code) for error in exc_info.value.errors] == [
            (first_loc, FieldErrorCode.DECIMAL_MAX_PLACES),
            (last_loc, FieldErrorCode.DECIMAL_MAX_PLACES),
        ]

    def test_validate_decimal_places_two_currencies_raises_one_error_per_currency(
        self, existing_currency: Currency, yen_currency: Currency
    ):
        """
        GIVEN: One request with a fractional amount in each of two currencies
        WHEN: validate_decimal_places called once with both
        THEN: One ValidationException lists both, each measured by and naming its own currency
        """
        amount_loc = ("amount",)
        settled_loc = ("settled_amount",)

        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            validate_decimal_places(
                [
                    (Decimal("0.005"), existing_currency, amount_loc),
                    (Decimal("0.5"), yen_currency, settled_loc),
                ]
            )

        assert [(error.loc, error.detail) for error in exc_info.value.errors] == [
            (
                amount_loc,
                f"{existing_currency.code} amounts cannot have more than "
                f"{existing_currency.decimal_places} decimal places",
            ),
            (settled_loc, f"{yen_currency.code} amounts must be whole"),
        ]

    def test_validate_decimal_places_same_fraction_raises_error_only_for_whole_currency(
        self, existing_currency: Currency, yen_currency: Currency
    ):
        """
        GIVEN: The same fractional amount in a two-place currency and in one without a fraction
        WHEN: validate_decimal_places called once with both
        THEN: Only the amount in the currency without a fraction is reported
        """
        amount = Decimal("0.5")
        yen_loc = ("to_amount",)

        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            validate_decimal_places(
                [(amount, existing_currency, ("from_amount",)), (amount, yen_currency, yen_loc)]
            )

        assert [error.loc for error in exc_info.value.errors] == [yen_loc]


class TestValidateTransaction:
    async def test_validate_transaction_success(
        self, transaction_repo_mock: TransactionRepository, existing_transaction: Transaction
    ):
        """
        GIVEN: Transaction exists, owned by user
        WHEN: validate_transaction called
        THEN: Returns the same transaction instance
        """

        transaction_repo_mock.get_by_id.return_value = existing_transaction

        result = await validate_transaction(
            transaction_repo_mock, existing_transaction.user_id, existing_transaction.id
        )

        assert result is existing_transaction

        assert_model_fields(
            result,
            id=existing_transaction.id,
            amount=existing_transaction.amount,
            description=existing_transaction.description,
            user_id=existing_transaction.user_id,
            currency_code=existing_transaction.currency_code,
        )

        transaction_repo_mock.get_by_id.assert_called_once_with(existing_transaction.id)

    async def test_validate_transaction_not_found(
        self, transaction_repo_mock: TransactionRepository, existing_transaction: Transaction
    ):
        """
        GIVEN: Transaction doesn't exist
        WHEN: validate_transaction called
        THEN: NotFoundException raised
        """

        transaction_repo_mock.get_by_id.return_value = None

        wrong_transaction_id = 999

        with pytest.raises(NotFoundException, match="Transaction not found"):
            await validate_transaction(transaction_repo_mock, 1, wrong_transaction_id)

        transaction_repo_mock.get_by_id.assert_called_once_with(wrong_transaction_id)

    async def test_validate_transaction_wrong_owner(
        self, transaction_repo_mock: TransactionRepository, existing_transaction: Transaction
    ):
        """
        GIVEN: Transaction exists but owned by different user
        WHEN: validate_transaction called with wrong user_id
        THEN: NotFoundException raised — same answer as for a missing transaction,
            so the response cannot be used to probe which ids exist
        """

        transaction_repo_mock.get_by_id.return_value = existing_transaction

        wrong_user_id = existing_transaction.user_id + 1

        with pytest.raises(NotFoundException, match="Transaction not found"):
            await validate_transaction(
                transaction_repo_mock, wrong_user_id, existing_transaction.id
            )

        transaction_repo_mock.get_by_id.assert_called_once_with(existing_transaction.id)


class TestValidateTemplate:
    async def test_validate_template_success(
        self,
        transaction_template_repo_mock: TransactionTemplateRepository,
        existing_template: TransactionTemplate,
    ):
        """
        GIVEN: Transaction template exists, owned by user
        WHEN: validate_template called
        THEN: Returns the same transaction instance
        """

        transaction_template_repo_mock.get_by_id.return_value = existing_template

        result = await validate_template(
            transaction_template_repo_mock, existing_template.user_id, existing_template.id
        )

        assert result is existing_template

        assert_model_fields(
            result,
            id=existing_template.id,
            name=existing_template.name,
            amount=existing_template.amount,
            description=existing_template.description,
            user_id=existing_template.user_id,
            currency_code=existing_template.currency_code,
        )

        transaction_template_repo_mock.get_by_id.assert_called_once_with(existing_template.id)

    async def test_validate_template_not_found(
        self,
        transaction_template_repo_mock: TransactionTemplateRepository,
    ):
        """
        GIVEN: Transaction template doesn't exist
        WHEN: validate_template called
        THEN: NotFoundException raised
        """

        transaction_template_repo_mock.get_by_id.return_value = None

        wrong_template_id = 999

        with pytest.raises(NotFoundException, match="Transaction template not found"):
            await validate_template(transaction_template_repo_mock, 1, wrong_template_id)

        transaction_template_repo_mock.get_by_id.assert_called_once_with(wrong_template_id)

    async def test_validate_template_wrong_owner(
        self,
        transaction_template_repo_mock: TransactionTemplateRepository,
        existing_template: TransactionTemplate,
    ):
        """
        GIVEN: Transaction template exists but owned by different user
        WHEN: validate_template called with wrong user_id
        THEN: NotFoundException raised — same answer as for a missing template,
            so the response cannot be used to probe which ids exist
        """

        transaction_template_repo_mock.get_by_id.return_value = existing_template

        wrong_user_id = existing_template.user_id + 1

        with pytest.raises(NotFoundException, match="Transaction template not found"):
            await validate_template(
                transaction_template_repo_mock, wrong_user_id, existing_template.id
            )

        transaction_template_repo_mock.get_by_id.assert_called_once_with(existing_template.id)


class TestValidateBudget:
    async def test_validate_budget_success(
        self, budget_repo_mock: BudgetRepository, existing_budget: Budget
    ):
        """
        GIVEN: Budget exists, owned by user
        WHEN: validate_budget called
        THEN: Returns the same budget instance
        """

        budget_repo_mock.get_by_id.return_value = existing_budget

        result = await validate_budget(
            budget_repo_mock, existing_budget.user_id, existing_budget.id
        )

        assert result is existing_budget

        assert_model_fields(
            result,
            id=existing_budget.id,
            name=existing_budget.name,
            amount=existing_budget.amount,
            user_id=existing_budget.user_id,
            currency_code=existing_budget.currency_code,
            category_id=existing_budget.category_id,
        )

        budget_repo_mock.get_by_id.assert_called_once_with(existing_budget.id)

    async def test_validate_budget_not_found(
        self,
        budget_repo_mock: BudgetRepository,
    ):
        """
        GIVEN: Budget doesn't exist
        WHEN: validate_budget called
        THEN: NotFoundException raised
        """

        budget_repo_mock.get_by_id.return_value = None

        wrong_budget_id = 999

        with pytest.raises(NotFoundException, match="Budget not found"):
            await validate_budget(budget_repo_mock, 1, wrong_budget_id)

        budget_repo_mock.get_by_id.assert_called_once_with(wrong_budget_id)

    async def test_validate_budget_wrong_owner(
        self, budget_repo_mock: BudgetRepository, existing_budget: Budget
    ):
        """
        GIVEN: Budget exists but owned by different user
        WHEN: validate_budget called with wrong user_id
        THEN: NotFoundException raised — same answer as for a missing budget,
            so the response cannot be used to probe which ids exist
        """

        budget_repo_mock.get_by_id.return_value = existing_budget

        wrong_user_id = existing_budget.user_id + 1

        with pytest.raises(NotFoundException, match="Budget not found"):
            await validate_budget(budget_repo_mock, wrong_user_id, existing_budget.id)

        budget_repo_mock.get_by_id.assert_called_once_with(existing_budget.id)


class TestResolveSettledAmount:
    def test_resolve_settled_amount_success(
        self,
        existing_account: Account,
    ):
        """
        GIVEN: Transaction currency matches the account, settled amount not given
        WHEN: resolve_settled_amount called
        THEN: Returns the transaction amount
        """
        expected = Decimal("200.00")

        result = resolve_settled_amount(
            existing_account,
            existing_account.currency_code,
            expected,
            None,
        )

        assert result == expected

    def test_resolve_settled_amount_different_currency_success(
        self,
        existing_account: Account,
        existing_usd_currency: Currency,
    ):
        """
        GIVEN: Transaction currency differs from the account, settled amount given
        WHEN: resolve_settled_amount called
        THEN: Returns the settled amount, not the transaction amount
        """
        expected = Decimal("1050.00")

        result = resolve_settled_amount(
            existing_account,
            existing_usd_currency.code,
            Decimal("20.00"),
            expected,
        )

        assert result == expected

    def test_resolve_settled_amount_same_currency_with_settled_amount(
        self,
        existing_account: Account,
    ):
        """
        GIVEN: Transaction currency matches the account, but settled amount is given
        WHEN: resolve_settled_amount called
        THEN: ValidationException raised
        """
        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            resolve_settled_amount(
                existing_account,
                existing_account.currency_code,
                Decimal("200.00"),
                Decimal("1050.00"),
            )

        assert exc_info.value.errors[0].detail == (
            "Amount charged to the account is only needed when currencies differ"
        )

    def test_resolve_settled_amount_different_currency_without_settled_amount(
        self,
        existing_account: Account,
        existing_usd_currency: Currency,
    ):
        """
        GIVEN: Transaction currency differs from the account, settled amount not given
        WHEN: resolve_settled_amount called
        THEN: ValidationException raised
        """
        with pytest.raises(ValidationException, match="Request validation failed") as exc_info:
            resolve_settled_amount(
                existing_account, existing_usd_currency.code, Decimal("20.00"), None
            )

        assert exc_info.value.errors[0].detail == (
            "Amount charged to the account is required, in the account currency"
        )


class TestResolveSplits:
    def test_resolve_splits_same_currency(self, existing_currency: Currency):
        """
        GIVEN: Transaction and account share a currency, so settled equals amount
        WHEN: resolve_splits called
        THEN: Each split keeps its own amount
        """
        splits = [
            TransactionSplitCreate(category_id=7, amount=Decimal("800.00")),
            TransactionSplitCreate(category_id=12, amount=Decimal("200.00")),
        ]

        result = resolve_splits(
            Decimal("1000.00"), Decimal("1000.00"), splits, settled_currency=existing_currency
        )

        assert result == [Decimal("800.00"), Decimal("200.00")]

    def test_resolve_splits_different_currency(self, existing_currency: Currency):
        """
        GIVEN: 24.00 spent abroad, charged as 1000.00, split 15 / 9
        WHEN: resolve_splits called
        THEN: Parts scale by the operation rate, dividing evenly
        """
        splits = [
            TransactionSplitCreate(category_id=7, amount=Decimal("15.00")),
            TransactionSplitCreate(category_id=12, amount=Decimal("9.00")),
        ]

        result = resolve_splits(
            Decimal("24.00"), Decimal("1000.00"), splits, settled_currency=existing_currency
        )

        assert result == [Decimal("625.00"), Decimal("375.00")]

    def test_resolve_splits_uneven_division_later_part_takes_cent(
        self, existing_currency: Currency
    ):
        """
        GIVEN: 24.00 spent abroad, charged as 1000.00, split 2 / 20 / 2
        WHEN: resolve_splits called
        THEN: Every part loses the same in rounding, so the leftover cent goes to the later one
        and equal input parts get different settled amounts
        """
        splits = [
            TransactionSplitCreate(category_id=7, amount=Decimal("2.00")),
            TransactionSplitCreate(category_id=12, amount=Decimal("20.00")),
            TransactionSplitCreate(category_id=15, amount=Decimal("2.00")),
        ]

        result = resolve_splits(
            Decimal("24.00"), Decimal("1000.00"), splits, settled_currency=existing_currency
        )

        assert result == [Decimal("83.33"), Decimal("833.33"), Decimal("83.34")]
        assert result[0] != result[2]

    def test_resolve_splits_sum_matches_settled_amount(self, existing_currency: Currency):
        """
        GIVEN: An amount that does not divide evenly across seven splits
        WHEN: resolve_splits called
        THEN: The parts add up to settled_amount exactly
        """
        splits = [
            TransactionSplitCreate(category_id=i, amount=Decimal("1.00")) for i in range(1, 8)
        ]

        result = resolve_splits(
            Decimal("7.00"), Decimal("100.00"), splits, settled_currency=existing_currency
        )

        assert sum(result) == Decimal("100.00")

    def test_resolve_splits_three_equal_parts_later_part_takes_cent(
        self, existing_currency: Currency
    ):
        """
        GIVEN: 10.00 split into three equal parts, settled in the same currency
        WHEN: resolve_splits called
        THEN: Parts add up exactly; equal parts lose the same in rounding, so the
        leftover cent goes to the later one
        """
        splits = [
            TransactionSplitCreate(category_id=7, amount=Decimal("1.00")),
            TransactionSplitCreate(category_id=12, amount=Decimal("1.00")),
            TransactionSplitCreate(category_id=15, amount=Decimal("1.00")),
        ]

        result = resolve_splits(
            Decimal("3.00"), Decimal("10.00"), splits, settled_currency=existing_currency
        )

        assert result == [Decimal("3.33"), Decimal("3.33"), Decimal("3.34")]

    def test_resolve_splits_whole_currency_returns_whole_parts(self, yen_currency: Currency):
        """
        GIVEN: 10.00 spent abroad, charged as 1000 yen, split into three equal parts
        WHEN: resolve_splits called for an account in yen
        THEN: Every part is whole and the parts add up to the settled amount
        """
        settled_amount = Decimal("1000")
        splits = [
            TransactionSplitCreate(category_id=7, amount=Decimal("3.33")),
            TransactionSplitCreate(category_id=12, amount=Decimal("3.33")),
            TransactionSplitCreate(category_id=15, amount=Decimal("3.34")),
        ]

        result = resolve_splits(
            Decimal("10.00"), settled_amount, splits, settled_currency=yen_currency
        )

        assert result == [Decimal("333"), Decimal("333"), Decimal("334")]
        assert sum(result) == settled_amount

    def test_resolve_splits_many_equal_parts_spread_cents(self, existing_currency: Currency):
        """
        GIVEN: 24.00 spent abroad, charged as 1000.00, split into twelve parts of 2.00
        WHEN: resolve_splits called
        THEN: The four leftover cents go one each to the last four parts, so no part
        differs from another by more than a cent
        """
        split_amount = Decimal("2.00")
        split_count = 12
        settled_amount = Decimal("1000.00")
        rounded_down_part = Decimal("83.33")
        rounded_up_part = Decimal("83.34")
        leftover_cents = 4
        splits = [
            TransactionSplitCreate(category_id=i, amount=split_amount)
            for i in range(1, split_count + 1)
        ]

        result = resolve_splits(
            split_amount * split_count, settled_amount, splits, settled_currency=existing_currency
        )

        assert result == (
            [rounded_down_part] * (split_count - leftover_cents)
            + [rounded_up_part] * leftover_cents
        )
        assert sum(result) == settled_amount

    def test_resolve_splits_whole_currency_part_below_step_is_zero(self, yen_currency: Currency):
        """
        GIVEN: 4.00 spent abroad, charged as 2 yen, split into four parts of 1.00
        WHEN: resolve_splits called for an account in yen
        THEN: Each part is worth half a yen; the two yen go to the last two parts
        and the first two settle as zero
        """
        split_amount = Decimal("1.00")
        split_count = 4
        settled_amount = Decimal("2")
        splits = [
            TransactionSplitCreate(category_id=i, amount=split_amount)
            for i in range(1, split_count + 1)
        ]

        result = resolve_splits(
            split_amount * split_count, settled_amount, splits, settled_currency=yen_currency
        )

        assert result == [Decimal("0"), Decimal("0"), Decimal("1"), Decimal("1")]
        assert sum(result) == settled_amount

    def test_resolve_splits_large_amounts_compare_exact_remainders(
        self, existing_currency: Currency
    ):
        """
        GIVEN: Amounts of thirteen digits, so the product of a split and settled_amount
        has more digits than the default Decimal precision of 28
        WHEN: resolve_splits called
        THEN: The cent goes to the first split, whose exact remainder is slightly larger;
        rounded at the default precision, both remainders would tie and the cent would go
        to the later split
        """
        amount = Decimal("1640138256330.49")
        settled_amount = Decimal("5204192910635.37")
        first_split_amount = Decimal("489982505358.82")
        second_split_amount = Decimal("1150155750971.67")
        first_settled_part = Decimal("1554724713530.44")
        second_settled_part = Decimal("3649468197104.93")
        splits = [
            TransactionSplitCreate(category_id=7, amount=first_split_amount),
            TransactionSplitCreate(category_id=12, amount=second_split_amount),
        ]

        result = resolve_splits(amount, settled_amount, splits, settled_currency=existing_currency)

        assert result == [first_settled_part, second_settled_part]
