"""RabbitMQ messaging: one durable topic exchange, quorum queues, delayed retries and DLQs.

Topology for a consumer queue ``q`` bound to some routing keys:

    vonderlust.events (topic) --routing key--> q
    q          --handler error--> q.retry  (TTL, then dead-letters back into q)
    q.retry    --after MAX_RETRIES--> q.dlq (inspect / replay by hand)
"""
import json
import logging
import threading
import time
from datetime import datetime, timezone
from uuid import uuid4

import pika
from pika.exceptions import AMQPError

log = logging.getLogger(__name__)

EXCHANGE = "vonderlust.events"
MAX_RETRIES = 5
RETRY_DELAY_MS = 10_000

# Routing keys
MEDIA_UPLOADED = "media.uploaded"
MEDIA_READY = "media.ready"
MEDIA_REJECTED = "media.rejected"
POST_CREATED = "post.created"
POST_PUBLISHED = "post.published"


def envelope(event_type, data, source):
    return {
        "id": uuid4().hex,
        "type": event_type,
        "source": source,
        "occurredAt": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }


def _params(url):
    params = pika.URLParameters(url)
    params.heartbeat = 30
    params.blocked_connection_timeout = 30
    params.connection_attempts = 3
    params.retry_delay = 1
    return params


class EventPublisher:
    """Thread-safe publisher with publisher confirms and lazy reconnect."""

    def __init__(self, url, source):
        self.url = url
        self.source = source
        self._lock = threading.Lock()
        self._connection = None
        self._channel = None

    def _connect(self):
        self._connection = pika.BlockingConnection(_params(self.url))
        self._channel = self._connection.channel()
        self._channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
        self._channel.confirm_delivery()

    def _close(self):
        try:
            if self._connection and self._connection.is_open:
                self._connection.close()
        except AMQPError:
            pass
        self._connection = self._channel = None

    def publish(self, event_type, data):
        """Publish and wait for the broker to confirm. Raises on failure."""
        message = envelope(event_type, data, self.source)
        body = json.dumps(message).encode()
        props = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=pika.DeliveryMode.Persistent,
            message_id=message["id"],
            type=event_type,
        )
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._channel is None or self._channel.is_closed:
                        self._connect()
                    self._channel.basic_publish(EXCHANGE, event_type, body, props, mandatory=False)
                    return message
                except AMQPError as error:
                    self._close()
                    if attempt == 2:
                        raise
                    log.warning("publish failed (%s), reconnecting", error)

    def ping(self):
        # An idle connection may have been dropped by the broker (missed heartbeats
        # while no request was running), so try a fresh connection once.
        with self._lock:
            for _ in (1, 2):
                try:
                    if self._channel is None or self._channel.is_closed:
                        self._connect()
                    self._connection.process_data_events(time_limit=0)
                    return True
                except AMQPError:
                    self._close()
            return False


def declare_consumer_queue(channel, queue, routing_keys):
    channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
    channel.queue_declare(f"{queue}.dlq", durable=True, arguments={"x-queue-type": "quorum"})
    channel.queue_declare(
        f"{queue}.retry",
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-message-ttl": RETRY_DELAY_MS,
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": queue,
        },
    )
    channel.queue_declare(
        queue,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": "",
            "x-dead-letter-routing-key": f"{queue}.dlq",
        },
    )
    for key in routing_keys:
        channel.queue_bind(queue, EXCHANGE, routing_key=key)


def run_consumer(url, queue, routing_keys, handler, prefetch=10, stop=None):
    """Consume forever, reconnecting with backoff. ``handler(event_dict)`` must be idempotent."""
    backoff = 1
    while stop is None or not stop.is_set():
        try:
            connection = pika.BlockingConnection(_params(url))
            channel = connection.channel()
            declare_consumer_queue(channel, queue, routing_keys)
            channel.basic_qos(prefetch_count=prefetch)
            backoff = 1
            log.info("consuming %s bound to %s", queue, ", ".join(routing_keys))

            for method, props, body in channel.consume(queue, inactivity_timeout=1):
                if stop is not None and stop.is_set():
                    break
                if method is None:
                    continue
                _handle_delivery(channel, queue, method, props, body, handler)
            connection.close()
        except AMQPError as error:
            log.warning("rabbitmq connection lost (%s); retrying in %ss", error, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)


def _handle_delivery(channel, queue, method, props, body, handler):
    try:
        event = json.loads(body)
    except ValueError:
        log.error("dropping malformed message to %s.dlq", queue)
        channel.basic_nack(method.delivery_tag, requeue=False)
        return

    try:
        handler(event)
    except Exception:  # noqa: BLE001 - any handler failure goes through retry
        headers = dict(props.headers or {})
        retries = int(headers.get("x-retries", 0)) + 1
        headers["x-retries"] = retries
        target = f"{queue}.retry" if retries <= MAX_RETRIES else f"{queue}.dlq"
        log.exception("handler failed for %s (attempt %s), sending to %s", event.get("type"), retries, target)
        channel.basic_publish(
            "",
            target,
            body,
            pika.BasicProperties(
                content_type="application/json",
                delivery_mode=pika.DeliveryMode.Persistent,
                message_id=props.message_id,
                type=props.type,
                headers=headers,
            ),
        )
    channel.basic_ack(method.delivery_tag)


class RecordingPublisher:
    """In-memory publisher for tests."""

    def __init__(self, fail=False):
        self.events = []
        self.fail = fail

    def publish(self, event_type, data):
        if self.fail:
            raise AMQPError("broker unavailable")
        message = envelope(event_type, data, "test")
        self.events.append(message)
        return message

    def ping(self):
        return not self.fail
