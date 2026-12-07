"""Media-service schema. Run ``python -m media_service.db migrate`` before starting."""
import sys

from sqlalchemy import BigInteger, Column, DateTime, Index, MetaData, String, Table, func

from vonderlust_common.config import configure_logging, env
from vonderlust_common.db import init_schema, make_engine

metadata = MetaData()

media = Table(
    "media",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("object_key", String(300), nullable=False, unique=True),
    Column("kind", String(8), nullable=False),  # image | video
    Column("content_type", String(64), nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    # pending (URL issued) -> uploaded (object in S3) -> ready | rejected (worker checked it)
    Column("status", String(16), nullable=False, server_default="pending"),
    Column("reject_reason", String(200), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_media_status_created", "status", "created_at"),
)


def migrate(engine):
    init_schema(engine, metadata, lock_id=71002)


def main(argv):
    configure_logging("media-service")
    if len(argv) < 2 or argv[1] != "migrate":
        print("usage: python -m media_service.db migrate")
        return 2
    migrate(make_engine(env("DATABASE_URL", "sqlite:///media.db")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
