"""Validates uploaded media and announces the result.

Consumes media.uploaded -> checks the file signature from S3 -> media.ready | media.rejected.
Run: python -m media_service.worker
"""
import logging
import signal
import threading

from sqlalchemy import func, select, update

from vonderlust_common import events
from vonderlust_common.cache import Cache
from vonderlust_common.config import configure_logging, env, env_int
from vonderlust_common.db import make_engine

from .db import media
from .storage import Storage
from .validation import SNIFF_BYTES, matches

QUEUE = "media-worker.uploaded"
log = logging.getLogger(__name__)


class MediaProcessor:
    def __init__(self, engine, storage, publisher, cache=None):
        self.engine = engine
        self.storage = storage
        self.publisher = publisher
        self.cache = cache

    def _set(self, media_id, status, reason=None):
        with self.engine.begin() as conn:
            conn.execute(update(media).where(media.c.id == media_id).values(
                status=status, reject_reason=reason, updated_at=func.now(),
            ))
        if self.cache is not None:
            self.cache.delete(f"url:{media_id}")

    def _announce(self, row, status, reason=None):
        if status == "ready":
            self.publisher.publish(events.MEDIA_READY, {
                "mediaId": row["id"], "kind": row["kind"], "contentType": row["content_type"], "key": row["object_key"],
            })
        else:
            self.publisher.publish(events.MEDIA_REJECTED, {"mediaId": row["id"], "reason": reason})

    def handle(self, event):
        media_id = (event.get("data") or {}).get("mediaId")
        with self.engine.connect() as conn:
            row = conn.execute(select(media).where(media.c.id == media_id)).mappings().first()
        if row is None:
            log.warning("media %s not found; dropping event", media_id)
            return

        # Redelivery after a crash between DB update and publish: just re-announce.
        if row["status"] in ("ready", "rejected"):
            self._announce(row, row["status"], row["reject_reason"])
            return

        head = self.storage.read_head(row["object_key"], SNIFF_BYTES)
        if head is None:
            ok, reason = False, "object missing from storage"
        else:
            ok, reason = matches(row["content_type"], head)

        if ok:
            self._set(media_id, "ready")
            log.info("media %s ready (%s)", media_id, row["content_type"])
        else:
            if head is not None:
                self.storage.delete(row["object_key"])
            self._set(media_id, "rejected", reason)
            log.info("media %s rejected: %s", media_id, reason)
        self._announce(row, "ready" if ok else "rejected", reason)


def main():
    configure_logging("media-worker")
    storage = Storage.from_env()
    if storage is None:
        raise SystemExit("S3_BUCKET is required for the media worker")
    processor = MediaProcessor(
        make_engine(env("DATABASE_URL", "sqlite:///media.db")),
        storage,
        events.EventPublisher(env("RABBITMQ_URL"), source="media-worker"),
        Cache.from_url(env("REDIS_URL"), prefix="media"),
    )
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    events.run_consumer(
        env("RABBITMQ_URL"), QUEUE, [events.MEDIA_UPLOADED], processor.handle,
        prefetch=env_int("CONSUMER_PREFETCH", 4), stop=stop,
    )


if __name__ == "__main__":
    main()
