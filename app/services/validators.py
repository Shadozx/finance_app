from collections.abc import Sequence, Set
from decimal import Decimal

import structlog

from app.core.error_codes import ErrorCode, FieldErrorCode
from app.core.exceptions import (
    AuthenticationException,
    FieldError,
    NotAllowedActionException,
    NotFoundException,
    ValidationException,
)
from app.models import (
    USABLE_CATEGORY_TYPES,
    Account,
    Budget,
    Category,
    Currency,
    Transaction,
    TransactionTemplate,
    TransactionType,
    User,
)
from app.repositories import (
    AccountRepository,
    BudgetRepository,
    CategoryRepository,
    CurrencyRepository,
    TransactionRepository,
    TransactionTemplateRepository,
    UserRepository,
)
from app.schemas import TransactionSplitCreate, TransactionTemplateSplitCreate

logger = structlog.get_logger()

CATEGORY_NOT_FOUND_MESSAGE = "Category not found"
CATEGORY_ARCHIVED_MESSAGE = "Archived category is not allowed to use"
CATEGORY_TYPE_MISMATCH_MESSAGE = "Category type is not compatible with this operation"
USER_NO_LONGER_EXISTS_MESSAGE = "User no longer exists"


async def validate_category(
    category_repository: CategoryRepository,
    user_id: int,
    category_id: int | None,
    allow_archived: bool = False,
    *,
    loc: tuple[str | int, ...] | None,
    expected_type: TransactionType | None = None,
) -> Category | None:
    """
    Validate category exists, is owned by user, and satisfies the requested checks.

    Args:
        category_repository: Repository to fetch category
        user_id: User who should own the category
        category_id: Category to validate (None = skip validation)
        loc: Body field path, or None for a path resource or stored data.
        allow_archived: Skip the archived check. Editing an existing
            transaction must stay possible even if its category was
            archived later; only attaching a transaction TO an archived
            category is forbidden.
        expected_type: Required transaction direction. ANY categories are allowed;
            None skips only the type check for an unchanged historical assignment.

    Returns:
        Validated Category instance, or None if category_id is None

    Raises:
        NotFoundException: Category doesn't exist, or belongs to another user.
            Both cases answer the same way on purpose — the status code must
            not reveal which ids exist. The real reason goes to the log.
        NotAllowedActionException: Category is archived or has the opposite type
    """

    if category_id is None:
        return None

    existing_category = await category_repository.get_by_id(category_id)

    if not existing_category:
        raise NotFoundException(CATEGORY_NOT_FOUND_MESSAGE, loc=loc)

    if existing_category.user_id != user_id:
        logger.warning("category_permission_denied", user_id=user_id, category_id=category_id)

        raise NotFoundException(CATEGORY_NOT_FOUND_MESSAGE, loc=loc)

    if not allow_archived and existing_category.archived_at:
        raise NotAllowedActionException(CATEGORY_ARCHIVED_MESSAGE, code=ErrorCode.ARCHIVED, loc=loc)

    if (
        expected_type is not None
        and existing_category.type not in USABLE_CATEGORY_TYPES[expected_type]
    ):
        raise NotAllowedActionException(
            CATEGORY_TYPE_MISMATCH_MESSAGE,
            code=ErrorCode.TYPE_MISMATCH,
            loc=loc,
        )

    return existing_category


async def validate_split_categories(
    category_repository: CategoryRepository,
    user_id: int,
    splits: Sequence[TransactionSplitCreate | TransactionTemplateSplitCreate],
    *,
    expected_type: TransactionType,
    archived_allowed_ids: Set[int] = frozenset(),
    type_exempt_ids: Set[int] = frozenset(),
) -> None:
    """Report every split row of the first failing check: existence, archive, then type.

    Update callers may allow archived categories or skip type checks for old assignments.
    """
    indices_by_category: dict[int, list[int]] = {}
    for index, split in enumerate(splits):
        if split.category_id is not None:
            indices_by_category.setdefault(split.category_id, []).append(index)

    if not indices_by_category:
        return

    categories = await category_repository.get_by_ids(set(indices_by_category))
    categories_by_id = {category.id: category for category in categories}

    not_found_indices: list[int] = []
    archived_indices: list[int] = []
    type_mismatch_indices: list[int] = []

    for category_id, indices in indices_by_category.items():
        category = categories_by_id.get(category_id)
        if category is None:
            not_found_indices.extend(indices)
        elif category.user_id != user_id:
            logger.warning("category_permission_denied", user_id=user_id, category_id=category_id)
            not_found_indices.extend(indices)
        elif category.archived_at and category_id not in archived_allowed_ids:
            archived_indices.extend(indices)
        elif (
            category_id not in type_exempt_ids
            and category.type not in USABLE_CATEGORY_TYPES[expected_type]
        ):
            type_mismatch_indices.extend(indices)

    if not_found_indices:
        code = ErrorCode.NOT_FOUND
        message = CATEGORY_NOT_FOUND_MESSAGE
        invalid_indices = not_found_indices
    elif archived_indices:
        code = ErrorCode.ARCHIVED
        message = CATEGORY_ARCHIVED_MESSAGE
        invalid_indices = archived_indices
    elif type_mismatch_indices:
        code = ErrorCode.TYPE_MISMATCH
        message = CATEGORY_TYPE_MISMATCH_MESSAGE
        invalid_indices = type_mismatch_indices
    else:
        return

    errors = [
        FieldError(loc=("splits", index, "category_id"), code=code, detail=message)
        for index in sorted(invalid_indices)
    ]
    if code == ErrorCode.NOT_FOUND:
        raise NotFoundException(message, errors=errors)
    raise NotAllowedActionException(message, code=code, errors=errors)


async def validate_currency(
    currency_repository: CurrencyRepository,
    currency_code: str,
    allow_inactive: bool = False,
    *,
    loc: tuple[str | int, ...] | None,
) -> Currency:
    """
    Validate currency exists and is active.

    Args:
        currency_repository: Repository to fetch currency
        currency_code: Currency code to validate
        loc: Body field path, or None for a path resource or stored data.
        allow_inactive: Skip the active check. Editing an existing
            transaction must stay possible even if its currency was
            deactivated later; only attaching a transaction TO an
            inactive currency is forbidden.

    Returns:
        Validated Currency instance

    Raises:
        NotFoundException: Currency doesn't exist
        NotAllowedActionException: Currency is inactive
    """

    existing_currency = await currency_repository.get_by_code(currency_code)

    if not existing_currency:
        raise NotFoundException("Currency not found", loc=loc)

    if not allow_inactive and not existing_currency.is_active:
        raise NotAllowedActionException("Currency is not active", code=ErrorCode.INACTIVE, loc=loc)

    return existing_currency


def currency_step(currency: Currency) -> Decimal:
    """The smallest amount the currency has: 0.01 for two decimal places, 1 for none."""

    return Decimal(1).scaleb(-currency.decimal_places)


# An amount from the request, the currency it is in, and its body field path
CurrencyAmount = tuple[Decimal, Currency, tuple[str | int, ...]]


def decimal_places_detail(currency: Currency) -> str:
    """Error text for an amount with more decimal places than its currency has.

    The field is not named: the error loc already does that.
    """
    if currency.decimal_places == 0:
        return f"{currency.code} amounts must be whole"

    return f"{currency.code} amounts cannot have more than {currency.decimal_places} decimal places"


def validate_decimal_places(amounts: Sequence[CurrencyAmount]) -> None:
    """
    Check that every amount fits the decimal places of its own currency.

    The schema has already bounded each amount by the storage scale; this check
    narrows it to the currency, which the schema does not know. One request may
    carry amounts in two currencies (a transfer, a transaction settled on an
    account in another currency): they are passed together, so the client learns
    about every invalid amount from a single response.

    Args:
        amounts: Amounts with their currency and body field path

    Raises:
        ValidationException: One error per amount with more decimal places than its currency has
    """
    errors = [
        FieldError(
            loc=loc,
            code=FieldErrorCode.DECIMAL_MAX_PLACES,
            detail=decimal_places_detail(currency),
        )
        for amount, currency, loc in amounts
        if amount != amount.quantize(currency_step(currency))
    ]

    if errors:
        raise ValidationException(errors=errors)


def amounts_with_splits(
    amount: Decimal,
    splits: Sequence[TransactionSplitCreate | TransactionTemplateSplitCreate] | None,
    currency: Currency,
) -> list[CurrencyAmount]:
    """The amount of a transaction or template and of each split, all in its currency."""

    return [
        (amount, currency, ("amount",)),
        *(
            (split.amount, currency, ("splits", index, "amount"))
            for index, split in enumerate(splits or ())
        ),
    ]


async def validate_transaction(
    transaction_repository: TransactionRepository, user_id: int, transaction_id: int
) -> Transaction:
    """
    Validate transaction exists and is owned by user.

    Args:
        transaction_repository: Repository to fetch transaction
        user_id: User who should own the transaction
        transaction_id: Transaction to validate

    Returns:
        Validated Transaction instance

    Raises:
        NotFoundException: Transaction doesn't exist, or belongs to another user.
            Both cases answer the same way on purpose — the status code must
            not reveal which ids exist. The real reason goes to the log.
    """

    existing_transaction = await transaction_repository.get_by_id(transaction_id)

    if not existing_transaction:
        raise NotFoundException("Transaction not found")

    if existing_transaction.user_id != user_id:
        logger.warning(
            "transaction_permission_denied", user_id=user_id, transaction_id=transaction_id
        )

        raise NotFoundException("Transaction not found")

    return existing_transaction


async def validate_template(
    transaction_template_repository: TransactionTemplateRepository,
    user_id: int,
    transaction_template_id: int,
) -> TransactionTemplate:
    """
    Validate transaction template exists and is owned by user.

    Args:
        transaction_template_repository: Repository to fetch template
        user_id: User who should own the template
        transaction_template_id: Template to validate

    Returns:
        Validated TransactionTemplate instance

    Raises:
        NotFoundException: Template doesn't exist, or belongs to another user.
            Both cases answer the same way on purpose — the status code must
            not reveal which ids exist. The real reason goes to the log.
    """

    existing_transaction_template = await transaction_template_repository.get_by_id(
        transaction_template_id
    )

    if not existing_transaction_template:
        raise NotFoundException("Transaction template not found")

    if existing_transaction_template.user_id != user_id:
        logger.warning(
            "transaction_template_permission_denied",
            user_id=user_id,
            transaction_template_id=transaction_template_id,
        )

        raise NotFoundException("Transaction template not found")

    return existing_transaction_template


async def validate_budget(
    budget_repository: BudgetRepository, user_id: int, budget_id: int
) -> Budget:
    """
    Validate budget exists and is owned by user.

    Args:
        budget_repository: Repository to fetch budget
        user_id: User who should own the budget
        budget_id: Budget to validate

    Returns:
        Validated Budget instance

    Raises:
        NotFoundException: Budget doesn't exist, or belongs to another user.
            Both cases answer the same way on purpose — the status code must
            not reveal which ids exist. The real reason goes to the log.
    """

    existing_budget = await budget_repository.get_by_id(budget_id)

    if not existing_budget:
        raise NotFoundException("Budget not found")

    if existing_budget.user_id != user_id:
        logger.warning("budget_permission_denied", user_id=user_id, budget_id=budget_id)

        raise NotFoundException("Budget not found")

    return existing_budget


async def validate_user(
    user_repository: UserRepository,
    user_id: int,
) -> User:
    """
    Validate that the user from the token still exists.

    Args:
        user_repository: Repository to fetch user
        user_id: User id taken from the JWT token

    Returns:
        Validated User instance

    Raises:
        AuthenticationException: User no longer exists. 401, not 404 —
            the token is valid but points to a deleted user, so the
            correct action is to re-login, not "resource not found".
    """
    user = await user_repository.get_by_id(user_id)
    if user is None:
        raise AuthenticationException(USER_NO_LONGER_EXISTS_MESSAGE)
    return user


async def validate_account(
    account_repository: AccountRepository,
    user_id: int,
    account_id: int,
    allow_archived: bool = False,
    *,
    loc: tuple[str | int, ...] | None,
) -> Account:
    """
    Validate account exists, is owned by user, and (optionally) not archived.

    Args:
        account_repository: Repository to fetch account
        user_id: User who should own the account
        account_id: Account to validate
        loc: Body field path, or None for a path resource or stored data.
        allow_archived: Skip the archived check. Editing an existing
            transaction must stay possible even if its account was
            archived later; only attaching a transaction TO an archived
            account is forbidden.

    Returns:
        Validated Account instance

    Raises:
        NotFoundException: Account doesn't exist, or belongs to another user.
            Both cases answer the same way on purpose — the status code must
            not reveal which ids exist. The real reason goes to the log.
        NotAllowedActionException: Account is archived and allow_archived is False
    """
    existing_account = await account_repository.get_by_id(account_id)

    if not existing_account:
        raise NotFoundException("Account not found", loc=loc)

    if existing_account.user_id != user_id:
        logger.warning("account_permission_denied", user_id=user_id, account_id=account_id)

        raise NotFoundException("Account not found", loc=loc)

    if not allow_archived and existing_account.archived_at:
        raise NotAllowedActionException(
            "Archived account is not allowed to use", code=ErrorCode.ARCHIVED, loc=loc
        )

    return existing_account


def resolve_settled_amount(
    account: Account,
    currency_code: str,
    amount: Decimal,
    settled_amount: Decimal | None,
) -> Decimal:
    """
    Resolve how much was moved on the account, in the account currency.

    Same currency: settled equals amount, nothing to state.
    Different currency: the caller must say what the account was charged —
        the system has no exchange rates to work it out.

    Returns:
        Amount in the account currency

    Raises:
        ValidationException: Settled amount is missing or redundant
    """
    if account.currency_code == currency_code:
        if settled_amount is not None:
            raise ValidationException(
                errors=[
                    FieldError(
                        loc=("settled_amount",),
                        code=FieldErrorCode.NOT_ALLOWED,
                        detail="Amount charged to the account is only needed when currencies differ",
                    )
                ],
            )
        return amount

    if settled_amount is None:
        raise ValidationException(
            errors=[
                FieldError(
                    loc=("settled_amount",),
                    code=FieldErrorCode.MISSING,
                    detail="Amount charged to the account is required, in the account currency",
                )
            ],
        )

    return settled_amount


def resolve_splits(
    amount: Decimal,
    settled_amount: Decimal,
    splits: list[TransactionSplitCreate],
    *,
    settled_currency: Currency,
) -> list[Decimal]:
    """Distribute settled_amount across splits proportionally to their amount.

    Uses the largest remainder method in steps of the account currency, so the
    parts of an account without a fractional part stay whole:
    every part is first rounded down to a whole number of steps, then the steps
    still missing up to settled_amount go one each to the parts that lost the
    most in rounding. There are fewer of them than splits, so no part moves by
    more than one step. On equal losses the later split takes the step.
    Losses are compared as exact remainders of split.amount * settled_amount
    divided by amount * step, not through a rate: equal splits then tie exactly
    instead of differing by noise in the last digits of Decimal precision.
    The parts add up to settled_amount exactly, as long as settled_amount itself
    has already been checked against the account currency. A split too small
    for one step settles as zero.
    Returns settled amounts in the same order as the input splits.
    Assumes amount > 0 — the schema rejects splits on a zero-amount transaction.
    """
    step = currency_step(settled_currency)
    divisor = amount * step

    divisions = [divmod(split.amount * settled_amount, divisor) for split in splits]
    steps = [whole_steps for whole_steps, _ in divisions]

    missing_steps = int(settled_amount / step - sum(steps))
    by_loss = sorted(
        range(len(splits)),
        key=lambda index: (divisions[index][1], index),
        reverse=True,
    )
    for index in by_loss[:missing_steps]:
        steps[index] += 1

    return [whole_steps * step for whole_steps in steps]
