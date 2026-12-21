import enum
import uuid
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sessionwarden import SessionRevocationReason
from sqlalchemy import Connection, Row, inspect, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.postgres import PostgresContainer

from alembic import command
from app.core import AMOUNT_SCALE, Base
from app.models import AccountType, CategoryType, TransactionKind, TransactionType
from tests.auth_defaults import INITIAL_PASSWORD_VERSION, INITIAL_REFRESH_GENERATION

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
MIGRATIONS_DATABASE = "migrations_test"
HEAD_REVISION = "head"
BASE_REVISION = "base"
VERSION_TABLE = "alembic_version"
CURRENCY_CODE = "UAH"

SEED_CURRENCIES_REVISION = "e916b5746c68"
TRANSACTION_KIND_REVISION = "c75ba8ee8757"
TRANSFER_KIND_REVISION = "1bb92b3f825f"
SETTLED_AMOUNT_REVISION = "ec935c6ee93e"
TIMESTAMPS_REVISION = "fb292ab1bb42"
PASSWORD_CHANGED_AT_REVISION = "d9da74d03578"
CATEGORY_TYPE_REVISION = "a42e8b91c630"
REFRESH_TOKEN_HASH_REVISION = "f90bd8d1e5b1"
SESSION_REVOCATION_REVISION = "8ba7b4d10ebb"
REFRESH_GENERATION_REVISION = "e15e6b228c4b"
PASSWORD_VERSION_REVISION = "e6dbc97b18b9"
USERNAME_CASE_REVISION = "3a435a909cd2"
CATEGORY_PARENT_REVISION = "744cae7a880f"
BUDGET_SUBCATEGORIES_REVISION = "2714efbb43ab"
ACCOUNT_TYPE_REVISION = "5daa694d6411"
CURRENCY_DECIMAL_PLACES_REVISION = "d3c5f5976f2b"
CURRENCY_SYMBOL_REVISION = "87ca5842ee8d"
ISO_CURRENCIES_REVISION = "c25fec9edd28"
CATEGORY_PARENT_OWNER_REVISION = "b273aa50f210"

USERNAME = "TestUser"
USERNAME_OTHER_CASE = USERNAME.lower()
OTHER_USER_EMAIL = "other_user@test.com"
# Differs from USERNAME not only in case, so the case-insensitive index lets both in
OTHER_USERNAME = "OtherUser"
OLD_USERNAME_CONSTRAINT = "users_username_key"
OWN_PARENT_CONSTRAINT = "check_category_not_own_parent"
PARENT_OWNER_CONSTRAINT = "fk_user_category_parent"
USER_CATEGORY_ID_CONSTRAINT = "uq_user_category_id"
OLD_PARENT_CONSTRAINT = "categories_parent_id_fkey"
CATEGORY_NAME = "Food"
OTHER_CATEGORY_NAME = "Transport"
USERNAME_INDEX = "uq_users_username_lower"
OLD_BUDGET_CONSTRAINT = "uq_budget_user_category_currency_period"
BUDGET_CONSTRAINT = "uq_budget_user_category_currency_period_subcategories"
BUDGET_AMOUNT = Decimal("5000.00")
BUDGET_START = date(2026, 1, 1)
BUDGET_END = date(2026, 1, 31)
CREDIT_LIMIT_CONSTRAINT = "check_account_credit_limit_non_negative"
CASH_CREDIT_LIMIT_CONSTRAINT = "check_account_cash_credit_limit_zero"
CREDIT_LIMIT = Decimal("5000.00")
NO_CREDIT_LIMIT = Decimal("0")
NEGATIVE_CREDIT_LIMIT = Decimal("-0.01")
SEEDED_CURRENCY_COUNT = 5
DECIMAL_PLACES_CONSTRAINT = "check_currency_decimal_places_range"
SEEDED_DECIMAL_PLACES = 2
NEW_CURRENCY_CODE = "JPY"
NEW_CURRENCY_DECIMAL_PLACES = 0
# The symbols the seed migration gave the reference currencies
SEEDED_SYMBOLS = {"EUR": "€", "GBP": "£", "PLN": "zł", "UAH": "₴", "USD": "$"}
# The symbol column as the initial migration created it
SYMBOL_LENGTH = 5
# ISO 4217 currencies with 0 or 2 minor units that are not funds
ISO_CURRENCY_COUNT = 148
# Listed by the standard but left out: three minor units, no minor units, a fund with
# four minor units, and funds whose two and zero minor units would otherwise qualify
EXCLUDED_CURRENCY_CODES = ("KWD", "XAU", "CLF", "USN", "UYI")
# Reserved by ISO 4217 for testing, so the migration never adds it
TEST_CURRENCY_CODE = "XTS"
# The names the seed migration gave the reference currencies
SEEDED_NAMES = {
    "EUR": "Euro",
    "GBP": "British Pound",
    "PLN": "Polish Zloty",
    "UAH": "Ukrainian Hryvnia",
    "USD": "US Dollar",
}
STANDARD_NAMES = {"GBP": "Pound Sterling", "PLN": "Zloty", "UAH": "Hryvnia"}

# Every user_sessions column that exists before the refresh generation is added
USER_SESSION_COLUMNS_BEFORE_REFRESH_GENERATION = (
    "id, user_id, refresh_token_hash, previous_refresh_token_hash, rotated_at, user_agent,"
    " created_at, last_used_at, expires_at, revoked_at, revoked_reason"
)

# Every users column that exists before the password version is added
USER_COLUMNS_BEFORE_PASSWORD_VERSION = (
    "id, username, email, hashed_password, created_at, password_changed_at"
)

# Every accounts column that exists before the type and the credit limit are added
ACCOUNT_COLUMNS_BEFORE_TYPE = (
    "id, name, currency_code, user_id, archived_at, created_at, updated_at"
)

# Every budgets column that exists before include_subcategories is added
BUDGET_COLUMNS_BEFORE_SUBCATEGORIES = (
    "id, name, amount, currency_code, user_id, category_id, start_date, end_date,"
    " created_at, updated_at"
)


def before(revision: str) -> str:
    """The revision right before the given one, in Alembic's relative syntax."""

    return f"{revision}-1"


def _upgrade(connection: Connection, config: Config, revision: str) -> None:
    config.attributes["connection"] = connection
    command.upgrade(config, revision)


def _downgrade(connection: Connection, config: Config, revision: str) -> None:
    config.attributes["connection"] = connection
    command.downgrade(config, revision)


def _check(connection: Connection, config: Config) -> None:
    config.attributes["connection"] = connection
    command.check(config)


def _table_names(connection: Connection) -> set[str]:
    return set(inspect(connection).get_table_names())


async def upgrade(engine: AsyncEngine, config: Config, revision: str = HEAD_REVISION) -> None:
    async with engine.connect() as connection:
        await connection.run_sync(_upgrade, config, revision)
        await connection.commit()


async def downgrade(engine: AsyncEngine, config: Config, revision: str = BASE_REVISION) -> None:
    async with engine.connect() as connection:
        await connection.run_sync(_downgrade, config, revision)
        await connection.commit()


async def check(engine: AsyncEngine, config: Config) -> None:
    async with engine.connect() as connection:
        await connection.run_sync(_check, config)


async def table_names(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return await connection.run_sync(_table_names)


async def insert(engine: AsyncEngine, statement: str, **parameters):
    """Raw SQL: at an old revision the models no longer describe the schema."""

    async with engine.begin() as connection:
        result = await connection.execute(text(statement), parameters)

        return result.scalar_one() if result.returns_rows else None


async def constraint_exists(engine: AsyncEngine, name: str) -> bool:
    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = :name)"),
            {"name": name},
        )

        return result.scalar_one()


async def fetch_row(engine: AsyncEngine, statement: str):
    async with engine.connect() as connection:
        result = await connection.execute(text(statement))

        return result.one()


async def fetch_currencies(engine: AsyncEngine) -> dict[str, Row]:
    """Currency rows with their name, activity and decimal places, keyed by code."""

    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT code, name, is_active, decimal_places FROM currencies")
        )

        return {row.code: row for row in result}


@pytest.fixture
def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


@pytest.fixture
async def migrations_engine(postgres_container: PostgresContainer) -> AsyncIterator[AsyncEngine]:
    container_url = make_url(postgres_container.get_connection_url().replace("psycopg2", "asyncpg"))

    admin_engine = create_async_engine(container_url, isolation_level="AUTOCOMMIT")

    async with admin_engine.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{MIGRATIONS_DATABASE}"'))
        await connection.execute(text(f'CREATE DATABASE "{MIGRATIONS_DATABASE}"'))

    await admin_engine.dispose()

    engine = create_async_engine(container_url.set(database=MIGRATIONS_DATABASE))

    yield engine

    await engine.dispose()


class TestMigrations:
    async def test_upgrade_head_creates_every_table_declared_by_models(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config)

        assert set(Base.metadata.tables) <= await table_names(migrations_engine)

    async def test_upgrade_head_leaves_no_difference_from_models(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config)

        await check(migrations_engine, alembic_config)

    async def test_downgrade_base_leaves_only_the_version_table(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config)
        await downgrade(migrations_engine, alembic_config)

        assert await table_names(migrations_engine) == {VERSION_TABLE}

    async def test_upgrade_head_runs_again_after_downgrade_base(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config)
        await downgrade(migrations_engine, alembic_config)
        await upgrade(migrations_engine, alembic_config)

        assert set(Base.metadata.tables) <= await table_names(migrations_engine)

    @pytest.mark.parametrize(
        "type_name, declared_enum",
        [
            ("accounttype", AccountType),
            ("categorytype", CategoryType),
            ("transactiontype", TransactionType),
            ("transactionkind", TransactionKind),
            ("sessionrevocationreason", SessionRevocationReason),
        ],
    )
    async def test_enum_labels_and_their_order_match_models(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        type_name: str,
        declared_enum: type[enum.Enum],
    ):
        """`alembic check` compares tables and columns, never enum labels.

        The order is part of the type: it decides how ORDER BY sorts such a column.
        """
        expected_labels = [member.name for member in declared_enum]
        await upgrade(migrations_engine, alembic_config)

        row = await fetch_row(
            migrations_engine,
            "SELECT array_agg(enumlabel::text ORDER BY enumsortorder) AS labels"
            " FROM pg_enum JOIN pg_type ON pg_type.oid = pg_enum.enumtypid"
            f" WHERE pg_type.typname = '{type_name}'",
        )

        assert row.labels == expected_labels


class TestDataMigrations:
    """Backfills run on rows that already exist, so an empty database proves nothing:
    each test seeds the old shape, applies one step, and reads what the step wrote."""

    async def insert_user(self, engine: AsyncEngine, email: str = "user@test.com") -> int:
        return await insert(
            engine,
            "INSERT INTO users (username, email, hashed_password, created_at)"
            " VALUES (:username, :email, :hashed_password, now()) RETURNING id",
            username=email.split("@")[0],
            email=email,
            hashed_password="hashed_password",
        )

    async def insert_user_named(
        self, engine: AsyncEngine, username: str, email: str | None = None
    ) -> int:
        return await insert(
            engine,
            "INSERT INTO users (username, email, hashed_password, created_at,"
            " password_changed_at, password_version)"
            " VALUES (:username, :email, :hashed_password, now(), now(), :password_version)"
            " RETURNING id",
            username=username,
            email=email or f"{username}@test.com",
            hashed_password="hashed_password",
            password_version=INITIAL_PASSWORD_VERSION,
        )

    async def insert_category_named(self, engine: AsyncEngine, user_id: int, name: str) -> int:
        return await insert(
            engine,
            "INSERT INTO categories (name, type, user_id, created_at, updated_at)"
            " VALUES (:name, 'ANY', :user_id, now(), now()) RETURNING id",
            name=name,
            user_id=user_id,
        )

    async def insert_budget(
        self,
        engine: AsyncEngine,
        user_id: int,
        category_id: int,
        *,
        include_subcategories: bool | None = None,
    ) -> int:
        """Leaves include_subcategories out of the statement when it is not given."""

        include_subcategories_column = (
            "" if include_subcategories is None else ", include_subcategories"
        )
        include_subcategories_value = (
            "" if include_subcategories is None else ", :include_subcategories"
        )

        return await insert(
            engine,
            "INSERT INTO budgets (amount, currency_code, user_id, category_id, start_date,"
            f" end_date, created_at, updated_at{include_subcategories_column})"
            " VALUES (:amount, :currency_code, :user_id, :category_id, :start_date,"
            f" :end_date, now(), now(){include_subcategories_value}) RETURNING id",
            amount=BUDGET_AMOUNT,
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id,
            start_date=BUDGET_START,
            end_date=BUDGET_END,
            include_subcategories=include_subcategories,
        )

    async def insert_category(self, engine: AsyncEngine, user_id: int) -> int:
        return await insert(
            engine,
            "INSERT INTO categories (name, user_id, archived_at, created_at)"
            " VALUES (:name, :user_id, NULL, now()) RETURNING id",
            name="General",
            user_id=user_id,
        )

    async def insert_account(self, engine: AsyncEngine, user_id: int) -> int:
        return await insert(
            engine,
            "INSERT INTO accounts (name, currency_code, user_id, archived_at, created_at)"
            " VALUES (:name, :currency_code, :user_id, NULL, now()) RETURNING id",
            name="Card",
            currency_code=CURRENCY_CODE,
            user_id=user_id,
        )

    async def insert_typed_account(
        self,
        engine: AsyncEngine,
        user_id: int,
        *,
        account_type: str | None,
        credit_limit: Decimal = NO_CREDIT_LIMIT,
    ) -> int:
        return await insert(
            engine,
            "INSERT INTO accounts (name, type, currency_code, credit_limit, user_id,"
            " created_at, updated_at)"
            " VALUES (:name, :type, :currency_code, :credit_limit, :user_id, now(), now())"
            " RETURNING id",
            name="Card",
            type=account_type,
            currency_code=CURRENCY_CODE,
            credit_limit=credit_limit,
            user_id=user_id,
        )

    async def insert_user_before_category_type(
        self, engine: AsyncEngine, email: str = "category_owner@test.com"
    ) -> int:
        return await insert(
            engine,
            "INSERT INTO users (username, email, hashed_password, created_at, password_changed_at)"
            " VALUES (:username, :email, :password, now(), now()) RETURNING id",
            username=email.split("@")[0],
            email=email,
            password="hashed_password",
        )

    async def insert_category_before_category_type(
        self, engine: AsyncEngine, user_id: int, name: str = "General"
    ) -> int:
        return await insert(
            engine,
            "INSERT INTO categories (name, user_id, created_at, updated_at)"
            " VALUES (:name, :user_id, now(), now()) RETURNING id",
            name=name,
            user_id=user_id,
        )

    async def insert_account_before_category_type(self, engine: AsyncEngine, user_id: int) -> int:
        return await insert(
            engine,
            "INSERT INTO accounts (name, currency_code, user_id, created_at, updated_at)"
            " VALUES (:name, :currency_code, :user_id, now(), now()) RETURNING id",
            name="Card",
            currency_code=CURRENCY_CODE,
            user_id=user_id,
        )

    async def insert_transaction(
        self,
        engine: AsyncEngine,
        *,
        user_id: int,
        category_id: int,
        account_id: int,
        transaction_type: str,
        kind: str,
        source: str,
    ) -> None:
        amount = Decimal("100.00")
        transaction_date = date(2026, 1, 1)
        transaction_id = await insert(
            engine,
            "INSERT INTO transactions"
            " (type, kind, amount, settled_amount, currency_code, settled_currency_code,"
            " user_id, category_id, account_id, date, created_at, updated_at)"
            " VALUES (:type, :kind, :amount, :amount, :currency_code, :currency_code,"
            " :user_id, :category_id, :account_id, :date, now(), now()) RETURNING id",
            type=transaction_type,
            kind=kind,
            amount=amount,
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id if source == "direct" else None,
            account_id=account_id,
            date=transaction_date,
        )
        if source == "split":
            await insert(
                engine,
                "INSERT INTO transaction_splits"
                " (transaction_id, category_id, amount, settled_amount, created_at, updated_at)"
                " VALUES (:transaction_id, :category_id, :amount, :amount, now(), now())",
                transaction_id=transaction_id,
                category_id=category_id,
                amount=amount,
            )

    async def test_seed_currencies_inserts_the_reference_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        expected_codes = ["EUR", "GBP", "PLN", "UAH", "USD"]

        await upgrade(migrations_engine, alembic_config, before(SEED_CURRENCIES_REVISION))
        await upgrade(migrations_engine, alembic_config, SEED_CURRENCIES_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT array_agg(code ORDER BY code) AS codes FROM currencies",
        )

        assert row.codes == expected_codes

    async def test_transaction_kind_backfills_existing_rows_as_regular(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        expected_kind = "REGULAR"

        await upgrade(migrations_engine, alembic_config, before(TRANSACTION_KIND_REVISION))

        user_id = await self.insert_user(migrations_engine)
        category_id = await self.insert_category(migrations_engine, user_id)

        await insert(
            migrations_engine,
            "INSERT INTO transactions (type, amount, currency_code, user_id, category_id, date)"
            " VALUES ('EXPENSE', :amount, :currency_code, :user_id, :category_id, :date)",
            amount=Decimal("100.00"),
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id,
            date=date(2026, 1, 1),
        )

        await upgrade(migrations_engine, alembic_config, TRANSACTION_KIND_REVISION)

        row = await fetch_row(migrations_engine, "SELECT kind::text AS kind FROM transactions")

        assert row.kind == expected_kind

    async def test_settled_amount_backfills_from_the_original_amount(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(SETTLED_AMOUNT_REVISION))

        user_id = await self.insert_user(migrations_engine)
        category_id = await self.insert_category(migrations_engine, user_id)
        account_id = await self.insert_account(migrations_engine, user_id)

        await insert(
            migrations_engine,
            "INSERT INTO transactions"
            " (type, kind, amount, currency_code, user_id, category_id, account_id, date)"
            " VALUES ('EXPENSE', 'REGULAR', :amount, :currency_code, :user_id, :category_id,"
            " :account_id, :date)",
            amount=Decimal("100.00"),
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id,
            account_id=account_id,
            date=date(2026, 1, 1),
        )

        await upgrade(migrations_engine, alembic_config, SETTLED_AMOUNT_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT settled_amount = amount"
            " AND settled_currency_code = currency_code AS copied FROM transactions",
        )

        assert row.copied is True

    async def test_timestamps_backfill_updated_at_from_created_at(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(TIMESTAMPS_REVISION))

        user_id = await self.insert_user(migrations_engine)

        await self.insert_category(migrations_engine, user_id)

        await upgrade(migrations_engine, alembic_config, TIMESTAMPS_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT updated_at = created_at AS derived FROM categories",
        )

        assert row.derived is True

    async def test_timestamps_stamp_rows_that_have_nothing_to_derive_them_from(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(TIMESTAMPS_REVISION))

        user_id = await self.insert_user(migrations_engine)
        category_id = await self.insert_category(migrations_engine, user_id)
        account_id = await self.insert_account(migrations_engine, user_id)

        await insert(
            migrations_engine,
            "INSERT INTO transactions"
            " (type, kind, amount, settled_amount, currency_code, settled_currency_code,"
            " user_id, category_id, account_id, date)"
            " VALUES ('EXPENSE', 'REGULAR', :amount, :amount, :currency_code, :currency_code,"
            " :user_id, :category_id, :account_id, :date)",
            amount=Decimal("100.00"),
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id,
            account_id=account_id,
            date=date(2026, 1, 1),
        )

        await insert(
            migrations_engine,
            "INSERT INTO budgets"
            " (name, amount, currency_code, user_id, category_id, start_date, end_date)"
            " VALUES (:name, :amount, :currency_code, :user_id, :category_id, :start, :end)",
            name="Food",
            amount=Decimal("5000.00"),
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )

        await upgrade(migrations_engine, alembic_config, TIMESTAMPS_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM transactions WHERE created_at IS NULL"
            " OR updated_at IS NULL)"
            " + (SELECT count(*) FROM budgets WHERE created_at IS NULL OR updated_at IS NULL)"
            " AS unstamped",
        )

        assert row.unstamped == 0

    async def test_transfer_revision_adds_the_transfer_kind_label(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        expected_labels = ["ADJUSTMENT", "REGULAR", "TRANSFER"]

        await upgrade(migrations_engine, alembic_config, TRANSFER_KIND_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT array_agg(enumlabel::text ORDER BY enumlabel) AS labels"
            " FROM pg_enum JOIN pg_type ON pg_type.oid = pg_enum.enumtypid"
            " WHERE pg_type.typname = 'transactionkind'",
        )

        assert row.labels == expected_labels

    async def test_refresh_token_hash_removes_existing_sessions(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(REFRESH_TOKEN_HASH_REVISION))
        user_id = await self.insert_user_before_category_type(migrations_engine)
        session_id = uuid.uuid4()
        await insert(
            migrations_engine,
            "INSERT INTO user_sessions (id, user_id, created_at, last_used_at, expires_at)"
            " VALUES (:session_id, :user_id, now(), now(), now() + INTERVAL '30 days')",
            session_id=session_id,
            user_id=user_id,
        )
        seeded_session = await fetch_row(migrations_engine, "SELECT id FROM user_sessions")
        assert seeded_session.id == session_id

        await upgrade(migrations_engine, alembic_config, REFRESH_TOKEN_HASH_REVISION)

        row = await fetch_row(
            migrations_engine, "SELECT EXISTS (SELECT 1 FROM user_sessions) AS has_sessions"
        )
        assert row.has_sessions is False
        remaining_user = await fetch_row(migrations_engine, "SELECT id FROM users")
        assert remaining_user.id == user_id

    async def test_session_revocation_reason_backfills_logout_only_for_revoked_sessions(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(SESSION_REVOCATION_REVISION))
        user_id = await self.insert_user_before_category_type(migrations_engine)
        revoked_session_id = uuid.uuid4()
        active_session_id = uuid.uuid4()
        refresh_token_hash = "a" * 64
        await insert(
            migrations_engine,
            "INSERT INTO user_sessions"
            " (id, user_id, refresh_token_hash, created_at, last_used_at, expires_at, revoked_at)"
            " VALUES (:session_id, :user_id, :refresh_token_hash,"
            " now(), now(), now() + INTERVAL '30 days', now())",
            session_id=revoked_session_id,
            user_id=user_id,
            refresh_token_hash=refresh_token_hash,
        )
        seeded_session = await fetch_row(
            migrations_engine, "SELECT id, revoked_at FROM user_sessions"
        )
        assert seeded_session.id == revoked_session_id
        assert seeded_session.revoked_at is not None

        await insert(
            migrations_engine,
            "INSERT INTO user_sessions"
            " (id, user_id, refresh_token_hash, created_at, last_used_at, expires_at)"
            " VALUES (:session_id, :user_id, :refresh_token_hash,"
            " now(), now(), now() + INTERVAL '30 days')",
            session_id=active_session_id,
            user_id=user_id,
            refresh_token_hash=refresh_token_hash,
        )

        await upgrade(migrations_engine, alembic_config, SESSION_REVOCATION_REVISION)

        async with migrations_engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT id, revoked_at, revoked_reason, refresh_token_hash,"
                    " previous_refresh_token_hash, rotated_at FROM user_sessions"
                )
            )
            sessions = {row.id: row for row in result}

        assert {session_id: row.revoked_reason for session_id, row in sessions.items()} == {
            revoked_session_id: SessionRevocationReason.LOGOUT.value,
            active_session_id: None,
        }
        row = sessions[revoked_session_id]
        assert row.revoked_at == seeded_session.revoked_at
        assert row.refresh_token_hash == refresh_token_hash
        assert row.previous_refresh_token_hash is None
        assert row.rotated_at is None

    async def test_refresh_generation_backfills_the_initial_value_and_keeps_other_columns(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(REFRESH_GENERATION_REVISION))
        user_id = await self.insert_user_before_category_type(migrations_engine)
        await insert(
            migrations_engine,
            "INSERT INTO user_sessions"
            " (id, user_id, refresh_token_hash, previous_refresh_token_hash, rotated_at,"
            " created_at, last_used_at, expires_at)"
            " VALUES (:session_id, :user_id, :refresh_token_hash, :previous_refresh_token_hash,"
            " now(), now(), now(), now() + INTERVAL '30 days')",
            session_id=uuid.uuid4(),
            user_id=user_id,
            refresh_token_hash="a" * 64,
            previous_refresh_token_hash="b" * 64,
        )
        select_columns = f"SELECT {USER_SESSION_COLUMNS_BEFORE_REFRESH_GENERATION}"
        seeded_session = await fetch_row(migrations_engine, f"{select_columns} FROM user_sessions")

        await upgrade(migrations_engine, alembic_config, REFRESH_GENERATION_REVISION)

        migrated_session = await fetch_row(
            migrations_engine, f"{select_columns}, refresh_generation FROM user_sessions"
        )
        assert migrated_session.refresh_generation == INITIAL_REFRESH_GENERATION
        assert tuple(migrated_session)[:-1] == tuple(seeded_session)

    async def test_password_version_backfills_the_initial_value_and_keeps_other_columns(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(PASSWORD_VERSION_REVISION))
        await self.insert_user_before_category_type(migrations_engine)
        select_columns = f"SELECT {USER_COLUMNS_BEFORE_PASSWORD_VERSION}"
        seeded_user = await fetch_row(migrations_engine, f"{select_columns} FROM users")

        await upgrade(migrations_engine, alembic_config, PASSWORD_VERSION_REVISION)

        migrated_user = await fetch_row(
            migrations_engine, f"{select_columns}, password_version FROM users"
        )
        assert migrated_user.password_version == INITIAL_PASSWORD_VERSION
        assert tuple(migrated_user)[:-1] == tuple(seeded_user)

    async def test_password_changed_at_backfills_from_created_at(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(PASSWORD_CHANGED_AT_REVISION))

        await self.insert_user(migrations_engine)

        await upgrade(migrations_engine, alembic_config, PASSWORD_CHANGED_AT_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT password_changed_at = created_at AS derived FROM users",
        )

        assert row.derived is True

    @pytest.mark.parametrize(
        "direct_types, split_types, expected_type",
        [
            pytest.param([], [], "ANY", id="no-history"),
            pytest.param(["EXPENSE"], [], "EXPENSE", id="expense"),
            pytest.param(["INCOME"], [], "INCOME", id="income"),
            pytest.param(["EXPENSE", "INCOME"], [], "ANY", id="mixed-direct"),
            pytest.param([], ["EXPENSE"], "EXPENSE", id="split-expense"),
            pytest.param([], ["INCOME"], "INCOME", id="split-income"),
            pytest.param(["EXPENSE"], ["INCOME"], "ANY", id="mixed-sources"),
        ],
    )
    async def test_category_type_backfills_from_regular_history(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        direct_types: list[str],
        split_types: list[str],
        expected_type: str,
    ):
        await upgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))

        user_id = await self.insert_user_before_category_type(migrations_engine)
        category_id = await self.insert_category_before_category_type(migrations_engine, user_id)
        account_id = await self.insert_account_before_category_type(migrations_engine, user_id)

        for transaction_type in direct_types:
            await self.insert_transaction(
                migrations_engine,
                user_id=user_id,
                category_id=category_id,
                account_id=account_id,
                transaction_type=transaction_type,
                kind="REGULAR",
                source="direct",
            )
        for transaction_type in split_types:
            await self.insert_transaction(
                migrations_engine,
                user_id=user_id,
                category_id=category_id,
                account_id=account_id,
                transaction_type=transaction_type,
                kind="REGULAR",
                source="split",
            )

        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)

        row = await fetch_row(migrations_engine, "SELECT type::text AS type FROM categories")

        assert row.type == expected_type

    @pytest.mark.parametrize("kind", ["ADJUSTMENT", "TRANSFER"])
    @pytest.mark.parametrize("source", ["direct", "split"])
    async def test_category_type_ignores_service_operations(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        kind: str,
        source: str,
    ):
        expected_type = "ANY"
        transaction_type = "EXPENSE"

        await upgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))

        user_id = await self.insert_user_before_category_type(migrations_engine)
        category_id = await self.insert_category_before_category_type(migrations_engine, user_id)
        account_id = await self.insert_account_before_category_type(migrations_engine, user_id)
        await self.insert_transaction(
            migrations_engine,
            user_id=user_id,
            category_id=category_id,
            account_id=account_id,
            transaction_type=transaction_type,
            kind=kind,
            source=source,
        )

        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)

        row = await fetch_row(migrations_engine, "SELECT type::text AS type FROM categories")

        assert row.type == expected_type

    @pytest.mark.parametrize("source", ["direct", "split"])
    async def test_category_type_ignores_templates(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        source: str,
    ):
        expected_type = "ANY"
        amount = Decimal("100.00")

        await upgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))

        user_id = await self.insert_user_before_category_type(migrations_engine)
        category_id = await self.insert_category_before_category_type(migrations_engine, user_id)
        template_id = await insert(
            migrations_engine,
            "INSERT INTO transaction_templates"
            " (name, type, amount, currency_code, user_id, category_id, created_at, updated_at)"
            " VALUES (:name, 'EXPENSE', :amount, :currency_code, :user_id, :category_id,"
            " now(), now()) RETURNING id",
            name="Regular purchase",
            amount=amount,
            currency_code=CURRENCY_CODE,
            user_id=user_id,
            category_id=category_id if source == "direct" else None,
        )
        if source == "split":
            await insert(
                migrations_engine,
                "INSERT INTO transaction_template_splits"
                " (transaction_template_id, category_id, amount, created_at, updated_at)"
                " VALUES (:template_id, :category_id, :amount, now(), now())",
                template_id=template_id,
                category_id=category_id,
                amount=amount,
            )

        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)

        row = await fetch_row(migrations_engine, "SELECT type::text AS type FROM categories")

        assert row.type == expected_type

    @pytest.mark.parametrize("source", ["direct", "split"])
    async def test_category_type_ignores_other_users_history(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        source: str,
    ):
        expected_type = "ANY"
        transaction_type = "EXPENSE"
        other_email = "other_user@test.com"

        await upgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))

        owner_id = await self.insert_user_before_category_type(migrations_engine)
        category_id = await self.insert_category_before_category_type(migrations_engine, owner_id)
        other_user_id = await self.insert_user_before_category_type(
            migrations_engine, email=other_email
        )
        account_id = await self.insert_account_before_category_type(
            migrations_engine, other_user_id
        )
        await self.insert_transaction(
            migrations_engine,
            user_id=other_user_id,
            category_id=category_id,
            account_id=account_id,
            transaction_type=transaction_type,
            kind="REGULAR",
            source=source,
        )

        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)

        row = await fetch_row(migrations_engine, "SELECT type::text AS type FROM categories")

        assert row.type == expected_type

    async def test_category_type_restores_each_category_from_history_after_downgrade(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))

        user_id = await self.insert_user_before_category_type(migrations_engine)
        expense_category_id = await self.insert_category_before_category_type(
            migrations_engine, user_id
        )
        income_category_id = await self.insert_category_before_category_type(
            migrations_engine, user_id, name="Salary"
        )
        account_id = await self.insert_account_before_category_type(migrations_engine, user_id)
        await self.insert_transaction(
            migrations_engine,
            user_id=user_id,
            category_id=expense_category_id,
            account_id=account_id,
            transaction_type="EXPENSE",
            kind="REGULAR",
            source="direct",
        )
        await self.insert_transaction(
            migrations_engine,
            user_id=user_id,
            category_id=income_category_id,
            account_id=account_id,
            transaction_type="INCOME",
            kind="REGULAR",
            source="split",
        )
        expected_ids = [expense_category_id, income_category_id]
        expected_types = ["EXPENSE", "INCOME"]
        category_query = (
            "SELECT array_agg(id ORDER BY id) AS ids,"
            " array_agg(type::text ORDER BY id) AS types FROM categories"
        )

        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)
        first_result = await fetch_row(migrations_engine, category_query)

        assert first_result.ids == expected_ids
        assert first_result.types == expected_types

        await downgrade(migrations_engine, alembic_config, before(CATEGORY_TYPE_REVISION))
        await upgrade(migrations_engine, alembic_config, CATEGORY_TYPE_REVISION)
        repeated_result = await fetch_row(migrations_engine, category_query)

        assert repeated_result.ids == expected_ids
        assert repeated_result.types == expected_types

    async def test_username_case_upgrade_case_insensitive_duplicate_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(USERNAME_CASE_REVISION))
        await self.insert_user_named(migrations_engine, USERNAME)
        await self.insert_user_named(migrations_engine, USERNAME_OTHER_CASE)

        with pytest.raises(IntegrityError, match=USERNAME_INDEX):
            await upgrade(migrations_engine, alembic_config, USERNAME_CASE_REVISION)

        assert await constraint_exists(migrations_engine, OLD_USERNAME_CONSTRAINT)

    async def test_username_case_upgrade_keeps_existing_usernames(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(USERNAME_CASE_REVISION))
        await self.insert_user_named(migrations_engine, USERNAME)

        await upgrade(migrations_engine, alembic_config, USERNAME_CASE_REVISION)

        row = await fetch_row(migrations_engine, "SELECT username FROM users")
        assert row.username == USERNAME

    async def test_username_case_downgrade_exact_duplicate_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, USERNAME_CASE_REVISION)
        await downgrade(migrations_engine, alembic_config, before(USERNAME_CASE_REVISION))
        await self.insert_user_named(migrations_engine, USERNAME_OTHER_CASE)

        with pytest.raises(IntegrityError, match=OLD_USERNAME_CONSTRAINT):
            await self.insert_user_named(
                migrations_engine, USERNAME_OTHER_CASE, email=OTHER_USER_EMAIL
            )

    async def test_username_case_downgrade_case_insensitive_duplicate_allowed(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        expected_usernames = [USERNAME, USERNAME_OTHER_CASE]
        await upgrade(migrations_engine, alembic_config, USERNAME_CASE_REVISION)
        await downgrade(migrations_engine, alembic_config, before(USERNAME_CASE_REVISION))

        await self.insert_user_named(migrations_engine, USERNAME)
        await self.insert_user_named(migrations_engine, USERNAME_OTHER_CASE)

        row = await fetch_row(
            migrations_engine,
            "SELECT array_agg(username) AS usernames FROM users",
        )
        assert sorted(row.usernames) == sorted(expected_usernames)

    async def test_username_case_downgrade_keeps_existing_usernames(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, USERNAME_CASE_REVISION)
        await self.insert_user_named(migrations_engine, USERNAME)

        await downgrade(migrations_engine, alembic_config, before(USERNAME_CASE_REVISION))

        row = await fetch_row(migrations_engine, "SELECT username FROM users")
        assert row.username == USERNAME

    async def test_category_parent_upgrade_leaves_existing_categories_top_level(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(CATEGORY_PARENT_REVISION))
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        await self.insert_category_named(migrations_engine, user_id, OTHER_CATEGORY_NAME)

        await upgrade(migrations_engine, alembic_config, CATEGORY_PARENT_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT count(*) AS categories, count(parent_id) AS with_parent FROM categories",
        )
        assert row.categories == 2
        assert row.with_parent == 0

    async def test_category_parent_upgrade_own_parent_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CATEGORY_PARENT_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)

        with pytest.raises(IntegrityError, match=OWN_PARENT_CONSTRAINT):
            await insert(
                migrations_engine,
                "UPDATE categories SET parent_id = id WHERE id = :category_id",
                category_id=category_id,
            )

    async def test_category_parent_downgrade_removes_parent_column_and_keeps_categories(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CATEGORY_PARENT_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)

        await downgrade(migrations_engine, alembic_config, before(CATEGORY_PARENT_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM categories) AS categories,"
            " (SELECT count(*) FROM information_schema.columns"
            "  WHERE table_name = 'categories' AND column_name = 'parent_id') AS parent_columns",
        )
        assert row.categories == 1
        assert row.parent_columns == 0
        assert not await constraint_exists(migrations_engine, OWN_PARENT_CONSTRAINT)

    async def test_budget_subcategories_upgrade_backfills_true_and_keeps_other_columns(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(BUDGET_SUBCATEGORIES_REVISION))
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        await self.insert_budget(migrations_engine, user_id, category_id)
        select_columns = f"SELECT {BUDGET_COLUMNS_BEFORE_SUBCATEGORIES}"
        seeded_budget = await fetch_row(migrations_engine, f"{select_columns} FROM budgets")

        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)

        migrated_budget = await fetch_row(
            migrations_engine, f"{select_columns}, include_subcategories FROM budgets"
        )
        assert migrated_budget.include_subcategories is True
        assert tuple(migrated_budget)[:-1] == tuple(seeded_budget)

    async def test_budget_subcategories_upgrade_null_include_subcategories_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)

        with pytest.raises(IntegrityError, match="include_subcategories"):
            await self.insert_budget(migrations_engine, user_id, category_id)

    async def test_budget_subcategories_upgrade_replaces_unique_constraint(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)

        assert not await constraint_exists(migrations_engine, OLD_BUDGET_CONSTRAINT)
        assert await constraint_exists(migrations_engine, BUDGET_CONSTRAINT)

    async def test_budget_subcategories_upgrade_true_and_false_budgets_allowed(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)

        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=True
        )
        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=False
        )

        row = await fetch_row(migrations_engine, "SELECT count(*) AS budgets FROM budgets")
        assert row.budgets == 2

    async def test_budget_subcategories_upgrade_same_include_subcategories_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=False
        )

        with pytest.raises(IntegrityError, match=BUDGET_CONSTRAINT):
            await self.insert_budget(
                migrations_engine, user_id, category_id, include_subcategories=False
            )

    async def test_budget_subcategories_downgrade_removes_column_and_restores_old_constraint(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=False
        )

        await downgrade(migrations_engine, alembic_config, before(BUDGET_SUBCATEGORIES_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM budgets) AS budgets,"
            " (SELECT count(*) FROM information_schema.columns"
            "  WHERE table_name = 'budgets' AND column_name = 'include_subcategories')"
            " AS include_subcategories_columns",
        )
        assert row.budgets == 1
        assert row.include_subcategories_columns == 0
        assert not await constraint_exists(migrations_engine, BUDGET_CONSTRAINT)
        assert await constraint_exists(migrations_engine, OLD_BUDGET_CONSTRAINT)

    async def test_budget_subcategories_downgrade_true_and_false_budgets_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, BUDGET_SUBCATEGORIES_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        category_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=True
        )
        await self.insert_budget(
            migrations_engine, user_id, category_id, include_subcategories=False
        )

        with pytest.raises(IntegrityError, match=OLD_BUDGET_CONSTRAINT):
            await downgrade(
                migrations_engine, alembic_config, before(BUDGET_SUBCATEGORIES_REVISION)
            )

        assert await constraint_exists(migrations_engine, BUDGET_CONSTRAINT)

    async def test_account_type_upgrade_backfills_bank_without_credit_limit_and_keeps_other_columns(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, before(ACCOUNT_TYPE_REVISION))
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        # The accounts table has not changed between the category type and this revision
        await self.insert_account_before_category_type(migrations_engine, user_id)
        select_columns = f"SELECT {ACCOUNT_COLUMNS_BEFORE_TYPE}"
        seeded_account = await fetch_row(migrations_engine, f"{select_columns} FROM accounts")

        await upgrade(migrations_engine, alembic_config, ACCOUNT_TYPE_REVISION)

        migrated_account = await fetch_row(
            migrations_engine, f"{select_columns}, type, credit_limit FROM accounts"
        )
        assert migrated_account.type == AccountType.BANK
        assert migrated_account.credit_limit == NO_CREDIT_LIMIT
        assert tuple(migrated_account)[:-2] == tuple(seeded_account)

    async def test_account_type_upgrade_null_type_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ACCOUNT_TYPE_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)

        with pytest.raises(IntegrityError, match='"type"'):
            await self.insert_typed_account(migrations_engine, user_id, account_type=None)

    @pytest.mark.parametrize(
        "account_type, credit_limit, constraint",
        [
            pytest.param(
                AccountType.BANK, NEGATIVE_CREDIT_LIMIT, CREDIT_LIMIT_CONSTRAINT, id="negative"
            ),
            pytest.param(
                AccountType.CASH, CREDIT_LIMIT, CASH_CREDIT_LIMIT_CONSTRAINT, id="cash_with_limit"
            ),
        ],
    )
    async def test_account_type_upgrade_credit_limit_check_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        account_type: AccountType,
        credit_limit: Decimal,
        constraint: str,
    ):
        await upgrade(migrations_engine, alembic_config, ACCOUNT_TYPE_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)

        with pytest.raises(IntegrityError, match=constraint):
            await self.insert_typed_account(
                migrations_engine,
                user_id,
                account_type=account_type.value,
                credit_limit=credit_limit,
            )

    async def test_account_type_downgrade_removes_columns_and_type_and_keeps_accounts(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ACCOUNT_TYPE_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        await self.insert_typed_account(
            migrations_engine,
            user_id,
            account_type=AccountType.BANK.value,
            credit_limit=CREDIT_LIMIT,
        )

        await downgrade(migrations_engine, alembic_config, before(ACCOUNT_TYPE_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM accounts) AS accounts,"
            " (SELECT count(*) FROM information_schema.columns"
            "  WHERE table_name = 'accounts' AND column_name IN ('type', 'credit_limit'))"
            " AS added_columns,"
            " (SELECT count(*) FROM pg_type WHERE typname = 'accounttype') AS account_types",
        )
        assert row.accounts == 1
        assert row.added_columns == 0
        assert row.account_types == 0
        assert not await constraint_exists(migrations_engine, CREDIT_LIMIT_CONSTRAINT)
        assert not await constraint_exists(migrations_engine, CASH_CREDIT_LIMIT_CONSTRAINT)

    async def test_currency_decimal_places_upgrade_sets_two_for_seeded_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_DECIMAL_PLACES_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT count(*) AS currencies,"
            f" count(*) FILTER (WHERE decimal_places = {SEEDED_DECIMAL_PLACES}) AS seeded_places"
            " FROM currencies",
        )
        assert row.currencies == SEEDED_CURRENCY_COUNT
        assert row.seeded_places == SEEDED_CURRENCY_COUNT

    @pytest.mark.parametrize(
        "decimal_places",
        [
            pytest.param(AMOUNT_SCALE + 1, id="over_storage_scale"),
            pytest.param(-1, id="negative"),
        ],
    )
    async def test_currency_decimal_places_upgrade_check_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
        decimal_places: int,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_DECIMAL_PLACES_REVISION)

        with pytest.raises(IntegrityError, match=DECIMAL_PLACES_CONSTRAINT):
            await insert(
                migrations_engine,
                "INSERT INTO currencies (code, symbol, name, is_active, decimal_places)"
                " VALUES (:code, :code, :code, true, :decimal_places)",
                code=NEW_CURRENCY_CODE,
                decimal_places=decimal_places,
            )

    async def test_currency_decimal_places_downgrade_removes_column_and_keeps_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_DECIMAL_PLACES_REVISION)

        await downgrade(migrations_engine, alembic_config, before(CURRENCY_DECIMAL_PLACES_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM currencies) AS currencies,"
            " (SELECT count(*) FROM information_schema.columns"
            "  WHERE table_name = 'currencies' AND column_name = 'decimal_places')"
            " AS decimal_places_columns",
        )
        assert row.currencies == SEEDED_CURRENCY_COUNT
        assert row.decimal_places_columns == 0
        assert not await constraint_exists(migrations_engine, DECIMAL_PLACES_CONSTRAINT)

    async def test_currency_symbol_upgrade_removes_column_and_keeps_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_SYMBOL_REVISION)

        row = await fetch_row(
            migrations_engine,
            "SELECT (SELECT count(*) FROM currencies) AS currencies,"
            " (SELECT count(*) FROM information_schema.columns"
            "  WHERE table_name = 'currencies' AND column_name = 'symbol')"
            " AS symbol_columns",
        )
        assert row.currencies == SEEDED_CURRENCY_COUNT
        assert row.symbol_columns == 0

    async def test_currency_symbol_downgrade_restores_seeded_symbols_and_codes_for_others(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_SYMBOL_REVISION)
        await insert(
            migrations_engine,
            "INSERT INTO currencies (code, name, is_active, decimal_places)"
            " VALUES (:code, :code, true, :decimal_places)",
            code=NEW_CURRENCY_CODE,
            decimal_places=NEW_CURRENCY_DECIMAL_PLACES,
        )

        await downgrade(migrations_engine, alembic_config, before(CURRENCY_SYMBOL_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT array_agg(code ORDER BY code) AS codes,"
            " array_agg(symbol ORDER BY code) AS symbols"
            " FROM currencies",
        )
        assert dict(zip(row.codes, row.symbols, strict=True)) == {
            **SEEDED_SYMBOLS,
            NEW_CURRENCY_CODE: NEW_CURRENCY_CODE,
        }

    async def test_currency_symbol_downgrade_restores_column_type(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CURRENCY_SYMBOL_REVISION)

        await downgrade(migrations_engine, alembic_config, before(CURRENCY_SYMBOL_REVISION))

        row = await fetch_row(
            migrations_engine,
            "SELECT character_maximum_length AS length, is_nullable = 'YES' AS nullable"
            " FROM information_schema.columns"
            " WHERE table_name = 'currencies' AND column_name = 'symbol'",
        )
        assert row.length == SYMBOL_LENGTH
        assert row.nullable is False

    async def test_iso_currencies_upgrade_adds_named_active_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ISO_CURRENCIES_REVISION)

        currencies = await fetch_currencies(migrations_engine)
        assert len(currencies) == ISO_CURRENCY_COUNT
        assert all(currency.name for currency in currencies.values())
        assert all(currency.is_active for currency in currencies.values())

    async def test_iso_currencies_upgrade_sets_decimal_places_from_standard(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ISO_CURRENCIES_REVISION)

        currencies = await fetch_currencies(migrations_engine)
        assert currencies[NEW_CURRENCY_CODE].decimal_places == NEW_CURRENCY_DECIMAL_PLACES
        assert currencies[CURRENCY_CODE].decimal_places == SEEDED_DECIMAL_PLACES

    async def test_iso_currencies_upgrade_skips_other_minor_units_and_funds(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ISO_CURRENCIES_REVISION)

        currencies = await fetch_currencies(migrations_engine)
        assert currencies.keys().isdisjoint(EXCLUDED_CURRENCY_CODES)

    async def test_iso_currencies_upgrade_renames_seeded_currencies_to_standard_names(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ISO_CURRENCIES_REVISION)

        currencies = await fetch_currencies(migrations_engine)
        assert {code: currencies[code].name for code in STANDARD_NAMES} == STANDARD_NAMES

    async def test_iso_currencies_downgrade_restores_seeded_names_and_keeps_other_currencies(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, ISO_CURRENCIES_REVISION)
        await insert(
            migrations_engine,
            "INSERT INTO currencies (code, name, is_active, decimal_places)"
            " VALUES (:code, :code, true, :decimal_places)",
            code=TEST_CURRENCY_CODE,
            decimal_places=SEEDED_DECIMAL_PLACES,
        )

        await downgrade(migrations_engine, alembic_config, before(ISO_CURRENCIES_REVISION))

        currencies = await fetch_currencies(migrations_engine)
        assert {code: currency.name for code, currency in currencies.items()} == {
            **SEEDED_NAMES,
            TEST_CURRENCY_CODE: TEST_CURRENCY_CODE,
        }

    async def test_category_parent_owner_upgrade_other_users_parent_raises_integrity_error(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CATEGORY_PARENT_OWNER_REVISION)
        user_id = await self.insert_user_named(migrations_engine, USERNAME)
        other_user_id = await self.insert_user_named(
            migrations_engine, OTHER_USERNAME, email=OTHER_USER_EMAIL
        )
        parent_id = await self.insert_category_named(migrations_engine, user_id, CATEGORY_NAME)
        category_id = await self.insert_category_named(
            migrations_engine, other_user_id, OTHER_CATEGORY_NAME
        )

        with pytest.raises(IntegrityError, match=PARENT_OWNER_CONSTRAINT):
            await insert(
                migrations_engine,
                "UPDATE categories SET parent_id = :parent_id WHERE id = :category_id",
                parent_id=parent_id,
                category_id=category_id,
            )

    async def test_category_parent_owner_downgrade_restores_single_column_key(
        self,
        migrations_engine: AsyncEngine,
        alembic_config: Config,
    ):
        await upgrade(migrations_engine, alembic_config, CATEGORY_PARENT_OWNER_REVISION)

        await downgrade(migrations_engine, alembic_config, before(CATEGORY_PARENT_OWNER_REVISION))

        assert not await constraint_exists(migrations_engine, PARENT_OWNER_CONSTRAINT)
        assert not await constraint_exists(migrations_engine, USER_CATEGORY_ID_CONSTRAINT)
        assert await constraint_exists(migrations_engine, OLD_PARENT_CONSTRAINT)
