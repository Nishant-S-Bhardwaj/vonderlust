"""Post service HTTP API (behind the gateway at /api)."""
import logging
import re
from io import BytesIO

from flask import Flask, Request, Response, jsonify, request, stream_with_context
from flask_cors import CORS

from vonderlust_common.cache import Cache
from vonderlust_common.config import client_ip, configure_logging, env, env_int, env_list
from vonderlust_common.db import make_engine, ping

from .repository import PostRepository
from .s3_media import InvalidMediaKey, InvalidMediaRange, S3MediaStore

USERNAME_RE = re.compile(r"^[a-z0-9._]{3,30}$")
log = logging.getLogger(__name__)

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


class MemoryOnlyRequest(Request):
    def _get_file_stream(
        self,
        total_content_length,
        content_type,
        filename=None,
        content_length=None,
    ):
        return BytesIO()


def _post_body():
    if request.mimetype == "multipart/form-data":
        return request.form
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _validated_post_fields(body, partial=False):
    fields = {}
    if not partial or "username" in body:
        username = str(body.get("username", "")).strip().lower()
        if not USERNAME_RE.match(username):
            return None, "Username must be 3-30 characters: a-z, 0-9, dot or underscore"
        fields["username"] = username
    if not partial or "location" in body:
        location = " ".join(str(body.get("location", "")).split())
        if len(location) > 80:
            return None, "Location must be 80 characters or fewer"
        fields["location"] = location
    if not partial or "caption" in body:
        caption = str(body.get("caption", "")).strip()
        if len(caption) > 2200:
            return None, "Caption must be 2,200 characters or fewer"
        fields["caption"] = caption
    return fields, None


def _remove_media_value(body):
    value = body.get("remove_media", False)
    if value is True or (isinstance(value, str) and value.lower() in {"true", "1"}):
        return True
    if value is False or value is None or value == "" or value == 0:
        return False
    if isinstance(value, str) and value.lower() in {"false", "0"}:
        return False
    raise ValueError("remove_media must be a boolean")


def create_app(engine=None, cache=None, media_store=None):
    configure_logging("post-service")
    app = Flask(__name__)
    app.request_class = MemoryOnlyRequest
    app.config["MAX_CONTENT_LENGTH"] = env_int("MAX_UPLOAD_BYTES", 100 * 1024 * 1024)
    origins = env_list("CORS_ORIGINS")
    if origins:
        CORS(app, origins=origins)

    engine = engine or make_engine(env("DATABASE_URL", "sqlite:///posts.db"))
    cache = cache or Cache.from_url(env("REDIS_URL"), prefix="posts")
    bucket = env("AWS_S3_BUCKET")
    if media_store is None and bucket:
        media_store = S3MediaStore(
            bucket=bucket,
            region=env("AWS_REGION"),
            prefix=env("AWS_S3_PREFIX", ""),
            presigned_url_ttl=env_int("AWS_S3_PRESIGNED_URL_TTL", 300),
        )
    repo = PostRepository(engine)
    post_rate_limit = env_int("POST_RATE_LIMIT_PER_HOUR", 30)

    app.extensions["repo"] = repo
    app.extensions["cache"] = cache
    app.extensions["media_store"] = media_store

    def error(message, status):
        return jsonify({"error": message}), status

    def feed_version():
        return cache.version("feed")

    def invalidate_post(post_id):
        cache.bump("feed")
        cache.delete(f"post:{post_id}")

    def cleanup_uploaded_object(key):
        try:
            media_store.delete_object(key)
        except Exception:
            log.exception("failed to clean up uploaded S3 object %s", key)

    def stream_media(key):
        if media_store is None:
            return error("Media storage is not configured", 503)
        try:
            result = media_store.get_object_stream(key, request.headers.get("Range"))
        except InvalidMediaKey:
            return error("Media not found", 404)
        except InvalidMediaRange:
            return Response(status=416, headers={"Accept-Ranges": "bytes"})
        if result is None:
            return error("Media not found", 404)

        body = result["Body"]

        def chunks():
            try:
                while True:
                    chunk = body.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()

        headers = {"Accept-Ranges": "bytes"}
        if "ContentLength" in result:
            headers["Content-Length"] = str(result["ContentLength"])
        if "ContentRange" in result:
            headers["Content-Range"] = result["ContentRange"]
        if "ETag" in result:
            headers["ETag"] = result["ETag"]
        status = 206 if "ContentRange" in result else 200
        return Response(
            stream_with_context(chunks()),
            status=status,
            content_type=result.get("ContentType", "application/octet-stream"),
            headers=headers,
        )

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
            cache.set_json(f"post:{post_id}", post, POST_TTL)
        return jsonify(post)

    # ---------- writes ----------

    @app.post("/api/posts")
    def create_post():
        if not cache.allow(f"create-post:{client_ip(request)}", post_rate_limit, 3600):
            return error("Too many posts, try again later", 429)
        body = _post_body()
        fields, validation_error = _validated_post_fields(body)
        if validation_error:
            return error(validation_error, 400)

        media_file = request.files.get("media")
        media = None
        if media_file is not None:
            if media_store is None:
                return error("Media storage is not configured", 503)
            try:
                media = media_store.put_object(
                    media_file.stream,
                    media_file.filename,
                    media_file.mimetype,
                )
            except ValueError as validation_error:
                return error(str(validation_error), 400)

        try:
            post_id = repo.create(**fields, **(media or {}))
        except Exception:
            if media is not None:
                cleanup_uploaded_object(media["media_key"])
            raise

        invalidate_post(post_id)
        post = repo.get(post_id)
        return jsonify(post), 201

    @app.put("/api/posts/<int:post_id>")
    def update_post(post_id):
        post = repo.get(post_id)
        if post is None:
            return error("Post not found", 404)

        body = _post_body()
        allowed_fields = {"username", "location", "caption", "remove_media"}
        unsupported_fields = set(body) - allowed_fields
        if unsupported_fields:
            return error("Unsupported post fields", 400)
        fields, validation_error = _validated_post_fields(body, partial=True)
        if validation_error:
            return error(validation_error, 400)

        try:
            remove_media = _remove_media_value(body)
        except ValueError as validation_error:
            return error(str(validation_error), 400)
        media_file = request.files.get("media")
        if media_file is not None and remove_media:
            return error("Upload a replacement or remove media, not both", 400)
        if (media_file is not None or remove_media) and media_store is None:
            return error("Media storage is not configured", 503)

        old_key = post["mediaKey"]
        new_media = None
        if media_file is not None:
            try:
                new_media = media_store.update_object(
                    old_key,
                    media_file.stream,
                    media_file.filename,
                    media_file.mimetype,
                    delete_old=False,
                )
            except ValueError as validation_error:
                return error(str(validation_error), 400)
            fields.update(new_media)
        elif remove_media:
            fields.update(media_key=None, media_type=None, media_content_type=None)
        if not fields:
            return jsonify(post)

        try:
            updated = repo.update_post(post_id, **fields)
        except Exception:
            if new_media is not None:
                cleanup_uploaded_object(new_media["media_key"])
            raise
        if updated is None:
            if new_media is not None:
                cleanup_uploaded_object(new_media["media_key"])
            return error("Post not found", 404)

        invalidate_post(post_id)
        if new_media is not None:
            media_store.modify_object_tags(
                new_media["media_key"],
                {
                    "media_kind": new_media["media_type"],
                    "post_id": str(post_id),
                    "status": updated["status"],
                },
            )
            if old_key:
                media_store.delete_object(old_key)
        elif remove_media and old_key:
            media_store.delete_object(old_key)
        return jsonify(updated)

    @app.patch("/api/posts/<int:post_id>/media-tags")
    def modify_post_media_tags(post_id):
        post = repo.get(post_id)
        if post is None:
            return error("Post not found", 404)
        if not post["mediaKey"]:
            return error("Post has no media", 404)
        if media_store is None:
            return error("Media storage is not configured", 503)
        tags = request.get_json(silent=True)
        if not isinstance(tags, dict):
            return error("A JSON tag object is required", 400)
        try:
            media_store.modify_object_tags(post["mediaKey"], tags)
        except ValueError as validation_error:
            return error(str(validation_error), 400)
        invalidate_post(post_id)
        return jsonify({"id": post_id, "mediaKey": post["mediaKey"], "tags": tags})

    @app.delete("/api/posts/<int:post_id>")
    def delete_post(post_id):
        post = repo.get(post_id)
        if post is None:
            return error("Post not found", 404)
        if post["mediaKey"] and media_store is None:
            return error("Media storage is not configured", 503)

        deleted = repo.delete_post(post_id)
        if deleted is None:
            return error("Post not found", 404)
        invalidate_post(post_id)
        if deleted["mediaKey"]:
            media_store.delete_object(deleted["mediaKey"])
        return jsonify(deleted)

    @app.get("/api/posts/<int:post_id>/video")
    def get_post_video(post_id):
        post = repo.get(post_id)
        if post is None or post["mediaType"] != "video" or not post["mediaKey"]:
            return error("Video not found", 404)
        return stream_media(post["mediaKey"])

    @app.get("/api/media/<path:key>")
    def get_media(key):
        return stream_media(key)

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
        invalidate_post(post_id)
        return jsonify({"id": post_id, "likes": likes})

    @app.errorhandler(413)
    def too_large(_error):
        return error("Request body too large", 413)

    return app
