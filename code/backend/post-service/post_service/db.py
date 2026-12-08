"""Post-service schema. Run ``python -m post_service.db migrate`` before starting."""
import logging
import sys

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
    inspect,
    insert,
    select,
)

from vonderlust_common.config import configure_logging, env
from vonderlust_common.db import init_schema, make_engine

log = logging.getLogger(__name__)
metadata = MetaData()

posts = Table(
    "posts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(30), nullable=False),
    Column("location", String(80), nullable=False, server_default=""),
    Column("caption", Text, nullable=False, server_default=""),
    Column("media_key", String(255), nullable=True),
    Column("media_type", String(16), nullable=True),
    Column("media_content_type", String(80), nullable=True),
    Column("likes", Integer, nullable=False, server_default="0"),
    # Kept for compatibility with existing rows; new posts are published immediately.
    Column("status", String(16), nullable=False, server_default="published"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_posts_status_id", "status", "id"),
    Index("ix_posts_username", "username"),
)

SEED_POSTS = [
    {
        "username": "adventure_with_aarav",
        "location": "Himachal Pradesh",
        "caption": "A sunrise trek through the Himalayas.",
        "likes": 2783,
    },
    {
        "username": "meera.goes",
        "location": "South Goa",
        "caption": "A quiet weekend by the beach with hidden cafes and a beautiful sunrise.",
        "likes": 1924,
    },
]


def seed(conn):
    if conn.execute(select(func.count()).select_from(posts)).scalar_one():
        return
    for item in SEED_POSTS:
        conn.execute(insert(posts).values(status="published", **item))
    log.info("seeded demo posts")


def _ensure_media_columns(conn):
    existing_columns = {column["name"] for column in inspect(conn).get_columns(posts.name)}
    preparer = conn.dialect.identifier_preparer
    table_name = preparer.quote(posts.name)

    for column in (posts.c.media_key, posts.c.media_type, posts.c.media_content_type):
        if column.name in existing_columns:
            continue
        column_name = preparer.quote(column.name)
        column_type = column.type.compile(dialect=conn.dialect)
        conn.exec_driver_sql(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
        )
        existing_columns.add(column.name)


def migrate(engine, with_seed=True):
    def initialize(conn):
        # create_all does not add columns to an existing table.
        _ensure_media_columns(conn)
        if with_seed:
            seed(conn)

    init_schema(engine, metadata, lock_id=71001, after=initialize)


def main(argv):
    configure_logging("post-service")
    if len(argv) < 2 or argv[1] != "migrate":
        print("usage: python -m post_service.db migrate [--no-seed]")
        return 2
    engine = make_engine(env("DATABASE_URL", "sqlite:///posts.db"))
    migrate(engine, with_seed="--no-seed" not in argv and env("SEED_DEMO_DATA", "true") == "true")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
