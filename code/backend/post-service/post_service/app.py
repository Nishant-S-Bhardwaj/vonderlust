"""Post service HTTP API (behind the gateway at /api)."""
import logging
import re

from flask import Flask, jsonify, request
from flask_cors import CORS

from vonderlust_common import events
from vonderlust_common.cache import Cache
from vonderlust_common.config import client_ip, configure_logging, env, env_int, env_list
from vonderlust_common.db import make_engine, ping

from .lifecycle import after_status_change, publish_best_effort
from .repository import PostRepository

log = logging.getLogger(__name__)

USERNAME_RE = re.compile(r"^[a-z0-9._]{3,30}$")
MEDIA_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_MEDIA_PER_POST = 10

STORIES = [
    {"name": "aarav.trails", "place": "Manali", "image": "https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?w=120&h=120&fit=crop"},
    {"name": "meera.goes", "place": "Goa", "image": "https://images.unsplash.com/photo-1507525428034-b723cf961d3e?w=120&h=120&fit=crop"},
    {"name": "rohan.roams", "place": "Spiti", "image": "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?w=120&h=120&fit=crop"},
    {"name": "kavya.escape", "place": "Rishikesh", "image": "https://images.unsplash.com/photo-1500534314209-a25ddb2bd429?w=120&h=120&fit=crop"},
]

FEED_TTL = 30
SEARCH_TTL = 60
POST_TTL = 30
STORIES_TTL = 300


def create_app(engine=None, cache=None, publisher=None):
    configure_logging("post-service")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    origins = env_list("CORS_ORIGINS")
    if origins:
        CORS(app, origins=origins)

    engine = engine or make_engine(env("DATABASE_URL", "sqlite:///posts.db"))
    cache = cache or Cache.from_url(env("REDIS_URL"), prefix="posts")
    if publisher is None and env("RABBITMQ_URL"):
        publisher = events.EventPublisher(env("RABBITMQ_URL"), source="post-service")
    repo = PostRepository(engine, env("MEDIA_URL_TEMPLATE", "/api/media/{id}/content"))
    post_rate_limit = env_int("POST_RATE_LIMIT_PER_HOUR", 30)

    app.extensions["repo"] = repo
    app.extensions["cache"] = cache

    def error(message, status):
        return jsonify({"error": message}), status

    def feed_version():
        return cache.version("feed")

    # ---------- health ----------

    @app.get("/healthz")
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "service": "post-service"})

    @app.get("/readyz")
    def ready():
        checks = {}
        try:
            ping(engine)
            checks["database"] = "ok"
        except Exception:  # noqa: BLE001
            checks["database"] = "down"
        checks["redis"] = "ok" if cache.ping() else "degraded"
        checks["rabbitmq"] = "ok" if publisher is not None and publisher.ping() else "degraded"
        status = 200 if checks["database"] == "ok" else 503
        return jsonify({"status": "ok" if status == 200 else "down", "checks": checks}), status

    # ---------- reads (cached) ----------

    @app.get("/api/stories")
    def stories():
        return jsonify(cache.get_or_set("stories", STORIES_TTL, lambda: {"stories": STORIES}))

    @app.get("/api/posts")
    def list_posts():
        limit = min(max(request.args.get("limit", 20, type=int), 1), 50)
        before = request.args.get("cursor", type=int)
        username = request.args.get("username", "").strip().lower()
        if username:
            if not USERNAME_RE.match(username):
                return error("Invalid username", 400)
            key = f"user:v{feed_version()}:{username}"
            return jsonify(cache.get_or_set(key, FEED_TTL, lambda: {"posts": repo.by_user(username)}))
        key = f"feed:v{feed_version()}:{before or 0}:{limit}"
        return jsonify(cache.get_or_set(key, FEED_TTL, lambda: repo.feed(limit, before)))

    @app.get("/api/search")
    def search():
        query = " ".join(request.args.get("q", "").split()).lower()[:80]
        if not query:
            return jsonify({"query": "", **repo.feed(50)})
        key = f"search:v{feed_version()}:{query}"
        return jsonify(cache.get_or_set(key, SEARCH_TTL, lambda: {"query": query, "posts": repo.search(query)}))

    @app.get("/api/posts/<int:post_id>")
    def get_post(post_id):
        post = cache.get_json(f"post:{post_id}")
        if post is None:
            post = repo.get(post_id)
            if post is None:
                return error("Post not found", 404)
            # Don't cache in-progress posts: the creator polls them for status changes.
            if post["status"] != "processing":
                cache.set_json(f"post:{post_id}", post, POST_TTL)
        return jsonify(post)

    # ---------- writes ----------

    @app.post("/api/posts")
    def create_post():
        if not cache.allow(f"create-post:{client_ip(request)}", post_rate_limit, 3600):
            return error("Too many posts, try again later", 429)
        body = request.get_json(silent=True) or {}
        username = str(body.get("username", "")).strip().lower()
        location = " ".join(str(body.get("location", "")).split())
        caption = str(body.get("caption", "")).strip()
        media_ids = body.get("mediaIds")

        if not USERNAME_RE.match(username):
            return error("Username must be 3-30 characters: a-z, 0-9, dot or underscore", 400)
        if len(location) > 80:
            return error("Location must be 80 characters or fewer", 400)
        if len(caption) > 2200:
            return error("Caption must be 2,200 characters or fewer", 400)
        if (
            not isinstance(media_ids, list)
            or not 1 <= len(media_ids) <= MAX_MEDIA_PER_POST
            or len(set(media_ids)) != len(media_ids)
            or not all(isinstance(m, str) and MEDIA_ID_RE.match(m) for m in media_ids)
        ):
            return error(f"Attach between 1 and {MAX_MEDIA_PER_POST} uploaded photos or videos", 400)

        post_id = repo.create(username, location, caption, media_ids)
        # Media may already be validated (events can arrive before the post exists).
        after_status_change(cache, publisher, post_id, repo.recompute_status(post_id))
        publish_best_effort(publisher, events.POST_CREATED, {"postId": post_id, "username": username, "mediaIds": media_ids})
        return jsonify(repo.get(post_id)), 202

    @app.post("/api/posts/<int:post_id>/like")
    def like(post_id):
        return _change_likes(post_id, 1)

    @app.delete("/api/posts/<int:post_id>/like")
    def unlike(post_id):
        return _change_likes(post_id, -1)

    def _change_likes(post_id, delta):
        if not cache.allow(f"like:{client_ip(request)}", 120, 60):
            return error("Slow down", 429)
        likes = repo.change_likes(post_id, delta)
        if likes is None:
            return error("Post not found", 404)
        # Feed pages are cached briefly (FEED_TTL) and may show a slightly older
        # count; the single-post cache is dropped so it is exact.
        cache.delete(f"post:{post_id}")
        return jsonify({"id": post_id, "likes": likes})

    @app.errorhandler(413)
    def too_large(_error):
        return error("Request body too large", 413)

    return app
