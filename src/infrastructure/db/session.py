from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from src.infrastructure.config import settings
from src.infrastructure.db.models import Base  # noqa: F401

_NON_PROD_ENVS = frozenset({"local", "development", "test"})


def is_sqlite_url(database_url: str) -> bool:
    return database_url.strip().lower().startswith("sqlite")


def validate_database_startup_config(
    *,
    env: str | None = None,
    database_url: str | None = None,
) -> None:
    effective_env = (env if env is not None else settings.AAISE_ENV or "development").strip().lower()
    effective_url = (database_url if database_url is not None else settings.DATABASE_URL or "").strip()
    if effective_env not in _NON_PROD_ENVS and is_sqlite_url(effective_url):
        raise RuntimeError(
            f"Startup refused (fail-closed): SQLite DATABASE_URL is not allowed in AAISE_ENV='{effective_env}'. "
            "Configure a PostgreSQL DATABASE_URL (e.g. postgresql+psycopg://...)."
        )


def build_engine_kwargs(database_url: str) -> dict[str, Any]:
    if is_sqlite_url(database_url):
        return {
            "connect_args": {"check_same_thread": False, "timeout": 30.0},
            "echo": settings.DEBUG,
        }
    return {
        "pool_pre_ping": True,
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_recycle": settings.DB_POOL_RECYCLE,
        "echo": settings.DEBUG,
    }


is_sqlite = is_sqlite_url(settings.DATABASE_URL)

engine = create_engine(
    settings.DATABASE_URL,
    **build_engine_kwargs(settings.DATABASE_URL),
)


if is_sqlite:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def check_database_connection() -> bool:
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            return result.scalar() == 1
    except Exception:  # noqa: BLE001 - connectivity check returns False on any DB error
        return False
