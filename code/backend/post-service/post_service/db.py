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


def migrate(engine, with_seed=True):
    init_schema(engine, metadata, lock_id=71001, after=seed if with_seed else None)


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
