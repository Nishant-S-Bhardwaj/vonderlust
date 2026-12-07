import logging

from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql, sqlite

log = logging.getLogger(__name__)


def make_engine(url):
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    options = {"future": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
        if ":memory:" in url or url in ("sqlite://", "sqlite+pysqlite://"):
            from sqlalchemy.pool import StaticPool
            options["poolclass"] = StaticPool
    else:
        options.update(pool_pre_ping=True, pool_size=5, max_overflow=5, pool_recycle=1800)
    return create_engine(url, **options)


def init_schema(engine, metadata, lock_id, after=None):
    """Create tables (and run ``after(conn)``, e.g. seeding) in one locked transaction.

    On PostgreSQL an advisory lock stops replicas' init containers racing each other.
    This is create-if-missing only; use Alembic once the schema starts changing.
    """
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": lock_id})
        metadata.create_all(conn)
        if after is not None:
            after(conn)
    log.info("schema ready")


def upsert(conn, table, values, index_elements, update=None, where=None):
    """INSERT ... ON CONFLICT for PostgreSQL and SQLite."""
    dialect = postgresql if conn.dialect.name == "postgresql" else sqlite
    stmt = dialect.insert(table).values(**values)
    if update:
        stmt = stmt.on_conflict_do_update(
            index_elements=index_elements,
            set_={key: getattr(stmt.excluded, key) for key in update},
            where=where(stmt.excluded) if where is not None else None,
        )
    else:
        stmt = stmt.on_conflict_do_nothing(index_elements=index_elements)
    return conn.execute(stmt)


def ping(engine):
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
