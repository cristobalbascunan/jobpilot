from collections.abc import Iterator
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import JSON, DateTime, MetaData, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.core.config import get_settings

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JsonType = JSON()


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC in and out; SQLite itself forgets the timezone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime")
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _configure_sqlite(connection, _record) -> None:
    # WAL lets the window keep reading while a collection writes.
    for pragma in ("journal_mode=WAL", "foreign_keys=ON", "busy_timeout=30000"):
        connection.execute(f"PRAGMA {pragma}")


def upgrade(engine) -> None:
    """Create what is missing: new tables, and new columns in the tables of an older version."""
    Base.metadata.create_all(engine)
    known = inspect(engine)
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            present = {column["name"] for column in known.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                if not column.nullable and column.server_default is None:
                    raise RuntimeError(f"{table.name}.{column.name} needs a server_default to be added")
                definition = column.type.compile(engine.dialect)
                if column.server_default is not None:
                    definition += f" DEFAULT '{column.server_default.arg}' NOT NULL"
                connection.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {definition}"))


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    url = get_settings().database_url
    engine = create_engine(url)
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _configure_sqlite)
    return sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session
