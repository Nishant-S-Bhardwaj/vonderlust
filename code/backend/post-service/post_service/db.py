"""Post-service schema. Run ``python -m post_service.db migrate`` before starting."""
import logging
import sys

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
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
    # processing -> published | failed
    Column("status", String(16), nullable=False, server_default="processing"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_posts_status_id", "status", "id"),
    Index("ix_posts_username", "username"),
)

post_media = Table(
    "post_media",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("post_id", Integer, ForeignKey("posts.id", ondelete="CASCADE"), nullable=False),
    Column("position", Integer, nullable=False),
    # Either an uploaded media id (owned by media-service) or an external URL (seed data).
    Column("media_id", String(32), nullable=True),
    Column("external_url", String(500), nullable=True),
    Column("kind", String(8), nullable=True),
    UniqueConstraint("post_id", "position"),
    Index("ix_post_media_media_id", "media_id"),
)

# Local read model of media state, filled from media.* events. Kept separate from
# post_media so an event that arrives before the post is created is not lost.
media_status = Table(
    "media_status",
    metadata,
    Column("media_id", String(32), primary_key=True),
    Column("status", String(16), nullable=False),  # pending | ready | rejected
    Column("kind", String(8), nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

STATUS_RANK = {"pending": 0, "ready": 1, "rejected": 1}

SEED_POSTS = [
    {
        "username": "adventure_with_aarav",
        "location": "Himachal Pradesh",
        "caption": "A sunrise trek through the Himalayas.",
        "likes": 2783,
        "media": "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?w=900&h=900&fit=crop",
    },
    {
        "username": "meera.goes",
        "location": "South Goa",
        "caption": "A quiet weekend by the beach with hidden cafes and a beautiful sunrise.",
        "likes": 1924,
        "media": "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?w=900&h=900&fit=crop",
    },
]


def seed(conn):
    if conn.execute(select(func.count()).select_from(posts)).scalar_one():
        return
    for item in SEED_POSTS:
        values = {k: v for k, v in item.items() if k != "media"}
        post_id = conn.execute(insert(posts).values(status="published", **values)).inserted_primary_key[0]
        conn.execute(insert(post_media).values(
            post_id=post_id, position=0, external_url=item["media"], kind="image",
        ))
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
