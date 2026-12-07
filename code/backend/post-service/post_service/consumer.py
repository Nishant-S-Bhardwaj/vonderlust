"""Consumes media.ready / media.rejected and publishes or fails posts.

Run: python -m post_service.consumer
"""
import logging
import signal
import threading

from vonderlust_common import events
from vonderlust_common.cache import Cache
from vonderlust_common.config import configure_logging, env, env_int
from vonderlust_common.db import make_engine

from .lifecycle import handle_media_event
from .repository import PostRepository

QUEUE = "post-service.media-events"
log = logging.getLogger(__name__)


def main():
    configure_logging("post-consumer")
    engine = make_engine(env("DATABASE_URL", "sqlite:///posts.db"))
    repo = PostRepository(engine, env("MEDIA_URL_TEMPLATE", "/api/media/{id}/content"))
    cache = Cache.from_url(env("REDIS_URL"), prefix="posts")
    publisher = events.EventPublisher(env("RABBITMQ_URL"), source="post-service")

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    events.run_consumer(
        env("RABBITMQ_URL"),
        QUEUE,
        [events.MEDIA_READY, events.MEDIA_REJECTED],
        lambda event: handle_media_event(repo, cache, publisher, event),
        prefetch=env_int("CONSUMER_PREFETCH", 20),
        stop=stop,
    )
    log.info("consumer stopped")


if __name__ == "__main__":
    main()
