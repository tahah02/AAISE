from datetime import UTC, datetime

from sqlalchemy.dialects import mysql, postgresql, sqlite

from src.infrastructure.db.models import LONG_TEXT, UTCDateTime
from src.infrastructure.db.models import Base as ModelsBase
from src.infrastructure.db.session import Base as SessionBase
from src.infrastructure.db.session import build_engine_kwargs, is_sqlite_url


def test_unified_declarative_base():
    assert SessionBase is ModelsBase
    assert len(SessionBase.metadata.tables) == 28


def test_long_text_dialect_compilation():
    assert str(LONG_TEXT.compile(dialect=sqlite.dialect())).upper() == "TEXT"
    assert str(LONG_TEXT.compile(dialect=postgresql.dialect())).upper() == "TEXT"
    assert str(LONG_TEXT.compile(dialect=mysql.dialect())).upper() == "LONGTEXT"


def test_utc_datetime_normalizes_naive_and_aware_values():
    col = UTCDateTime()
    naive = datetime(2026, 12, 11, 10, 30, 0)
    bound = col.process_bind_param(naive, dialect=None)
    assert bound is not None and bound.tzinfo == UTC

    result = col.process_result_value(naive, dialect=None)
    assert result is not None and result.tzinfo == UTC
    assert col.process_bind_param(None, dialect=None) is None
    assert col.process_result_value(None, dialect=None) is None


def test_engine_kwargs_adapt_per_database_dialect():
    assert is_sqlite_url("sqlite:///./data/aaise.db") is True
    assert is_sqlite_url("postgresql+psycopg://u:p@localhost:5432/aaise") is False
    assert is_sqlite_url("mysql+pymysql://u:p@localhost:3306/aaise") is False

    sqlite_kw = build_engine_kwargs("sqlite:///./data/aaise.db")
    assert "connect_args" in sqlite_kw
    assert "pool_pre_ping" not in sqlite_kw

    pg_kw = build_engine_kwargs("postgresql+psycopg://u:p@localhost:5432/aaise")
    assert pg_kw["pool_pre_ping"] is True
    assert pg_kw["pool_size"] >= 1
    assert pg_kw["pool_recycle"] > 0
    assert "connect_args" not in pg_kw

    mysql_kw = build_engine_kwargs("mysql+pymysql://u:p@localhost:3306/aaise?charset=utf8mb4")
    assert mysql_kw["pool_pre_ping"] is True


def test_validate_database_startup_config_blocks_sqlite_in_production():
    import pytest

    from src.infrastructure.db.session import validate_database_startup_config

    # Local/dev/test allow SQLite POC default
    validate_database_startup_config(env="local", database_url="sqlite:///./data/aaise.db")
    validate_database_startup_config(env="development", database_url="sqlite:///./data/aaise.db")
    validate_database_startup_config(env="test", database_url="sqlite:///./data/aaise.db")

    # Staging/production reject SQLite (fail-closed) and accept PostgreSQL
    with pytest.raises(RuntimeError, match="SQLite DATABASE_URL is not allowed"):
        validate_database_startup_config(env="production", database_url="sqlite:///./data/aaise.db")
    with pytest.raises(RuntimeError, match="SQLite DATABASE_URL is not allowed"):
        validate_database_startup_config(env="staging", database_url="sqlite:///./data/aaise.db")

    validate_database_startup_config(
        env="production",
        database_url="postgresql+psycopg://aaise:secret@pg.internal:5432/aaise",
    )
