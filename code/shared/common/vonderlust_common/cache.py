"""Redis cache with graceful degradation.

If Redis is down the services keep working, just without caching or rate limits.
"""
import json
import logging
import time

import redis

log = logging.getLogger(__name__)


class Cache:
    def __init__(self, client, prefix="vl"):
        self.client = client
        self.prefix = prefix
        self._down_until = 0.0

    @classmethod
    def from_url(cls, url, prefix="vl"):
        if not url:
            log.warning("REDIS_URL not set: caching and rate limiting are disabled")
            return cls(None, prefix)
        client = redis.Redis.from_url(
            url,
            socket_timeout=0.5,
            socket_connect_timeout=0.5,
            health_check_interval=30,
            decode_responses=True,
        )
        return cls(client, prefix)

    def _key(self, key):
        return f"{self.prefix}:{key}"

    def _run(self, fn, default=None):
        if self.client is None or time.monotonic() < self._down_until:
            return default
        try:
            return fn(self.client)
        except redis.RedisError as error:
            # Back off for a few seconds so a dead Redis doesn't add latency to every request.
            self._down_until = time.monotonic() + 5
            log.warning("redis unavailable, bypassing cache: %s", error)
            return default

    def get_json(self, key):
        raw = self._run(lambda r: r.get(self._key(key)))
        return None if raw is None else json.loads(raw)

    def set_json(self, key, value, ttl):
        self._run(lambda r: r.set(self._key(key), json.dumps(value), ex=ttl))

    def delete(self, *keys):
        if keys:
            self._run(lambda r: r.delete(*[self._key(k) for k in keys]))

    def get_or_set(self, key, ttl, producer):
        cached = self.get_json(key)
        if cached is not None:
            return cached
        value = producer()
        self.set_json(key, value, ttl)
        return value

    def version(self, namespace):
        """Namespace version used to invalidate a whole group of keys at once."""
        return self._run(lambda r: r.get(self._key(f"ver:{namespace}")), "0") or "0"

    def bump(self, namespace):
        self._run(lambda r: r.incr(self._key(f"ver:{namespace}")))

    def allow(self, bucket, limit, window_seconds):
        """Fixed-window rate limit. Returns True when the call is allowed."""
        window = int(time.time() // window_seconds)
        key = self._key(f"rl:{bucket}:{window}")

        def check(r):
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds + 1)
            count, _ = pipe.execute()
            return count <= limit

        return self._run(check, True)

    def ping(self):
        if self.client is None:
            return False
        try:
            return bool(self.client.ping())
        except redis.RedisError:
            return False
