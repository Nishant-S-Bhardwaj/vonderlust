"""Media service HTTP API (behind the gateway at /api/media).

Upload flow (the file never passes through this service):
  1. POST /api/media/uploads            -> presigned S3 PUT URL (type + size are signed)
  2. browser PUTs the file straight to S3
  3. POST /api/media/<id>/complete      -> checks the object, emits media.uploaded
  4. media-worker validates the bytes   -> media.ready | media.rejected
"""
import logging
from datetime import datetime, timezone
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, jsonify, redirect, request
from flask_cors import CORS
from sqlalchemy import func, insert, select, update

from vonderlust_common import events
from vonderlust_common.cache import Cache
from vonderlust_common.config import client_ip, configure_logging, env, env_int, env_list
from vonderlust_common.db import make_engine, ping

from .db import media
from .storage import Storage
from .validation import IMAGE_TYPES, VIDEO_TYPES, extension_for, kind_for

log = logging.getLogger(__name__)
MB = 1024 * 1024


def serialize(row, url=None):
    return {
        "id": row["id"],
        "kind": row["kind"],
        "contentType": row["content_type"],
        "size": row["size_bytes"],
        "status": row["status"],
        "reason": row["reject_reason"],
        "url": url,
    }


def create_app(engine=None, cache=None, publisher=None, storage=None):
    configure_logging("media-service")
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    origins = env_list("CORS_ORIGINS")
    if origins:
        CORS(app, origins=origins)

    engine = engine or make_engine(env("DATABASE_URL", "sqlite:///media.db"))
    cache = cache or Cache.from_url(env("REDIS_URL"), prefix="media")
    if publisher is None and env("RABBITMQ_URL"):
        publisher = events.EventPublisher(env("RABBITMQ_URL"), source="media-service")
    storage = storage if storage is not None else Storage.from_env()

    limits = {"image": env_int("MAX_IMAGE_MB", 15) * MB, "video": env_int("MAX_VIDEO_MB", 200) * MB}
    upload_url_ttl = env_int("UPLOAD_URL_TTL_SECONDS", 900)
    download_url_ttl = env_int("DOWNLOAD_URL_TTL_SECONDS", 3600)
    public_base_url = (env("MEDIA_PUBLIC_BASE_URL") or "").rstrip("/")
    key_prefix = env("S3_KEY_PREFIX", "media/")
    upload_rate_limit = env_int("UPLOAD_RATE_LIMIT_PER_HOUR", 60)

    def error(message, status):
        return jsonify({"error": message}), status

    def load(media_id):
        if len(media_id) != 32:
            return None
        with engine.connect() as conn:
            return conn.execute(select(media).where(media.c.id == media_id)).mappings().first()

    def content_url(media_id):
        return f"/api/media/{media_id}/content"

    # ---------- health ----------

    @app.get("/healthz")
    @app.get("/api/media/health")
    def health():
        return jsonify({"status": "ok", "service": "media-service", "storage": storage is not None})

    @app.get("/readyz")
    def ready():
        checks = {}
        try:
            ping(engine)
            checks["database"] = "ok"
        except Exception:  # noqa: BLE001
            checks["database"] = "down"
        checks["redis"] = "ok" if cache.ping() else "degraded"
        checks["rabbitmq"] = "ok" if publisher is not None and publisher.ping() else "down"
        checks["s3"] = "configured" if storage is not None else "not configured"
        healthy = checks["database"] == "ok" and checks["rabbitmq"] == "ok"
        return jsonify({"status": "ok" if healthy else "down", "checks": checks}), 200 if healthy else 503

    # ---------- uploads ----------

    @app.get("/api/media/config")
    def upload_config():
        return jsonify({
            "maxImageBytes": limits["image"],
            "maxVideoBytes": limits["video"],
            "contentTypes": [*IMAGE_TYPES, *VIDEO_TYPES],
        })

    @app.post("/api/media/uploads")
    def create_upload():
        if storage is None:
            return error("S3 media storage is not configured", 503)
        if not cache.allow(f"upload:{client_ip(request)}", upload_rate_limit, 3600):
            return error("Too many uploads, try again later", 429)

        body = request.get_json(silent=True) or {}
        content_type = str(body.get("contentType", "")).lower().split(";")[0].strip()
        size = body.get("size")
        kind = kind_for(content_type)
        if kind is None:
            return error("Unsupported media type. Use JPEG, PNG, GIF, WebP, MP4, WebM or MOV.", 415)
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            return error("File size is required", 400)
        if size > limits[kind]:
            return error(f"{kind.capitalize()}s must be {limits[kind] // MB} MB or smaller", 413)

        media_id = uuid4().hex
        now = datetime.now(timezone.utc)
        key = f"{key_prefix}{now:%Y/%m}/{media_id}.{extension_for(content_type)}"
        try:
            url = storage.presign_put(key, content_type, size, upload_url_ttl)
        except (BotoCoreError, ClientError):
            log.exception("could not presign upload")
            return error("Could not prepare the upload", 502)

        with engine.begin() as conn:
            conn.execute(insert(media).values(
                id=media_id, object_key=key, kind=kind, content_type=content_type, size_bytes=size, status="pending",
            ))
        return jsonify({
            "mediaId": media_id,
            "kind": kind,
            "upload": {"method": "PUT", "url": url, "headers": {"Content-Type": content_type}},
            "expiresIn": upload_url_ttl,
        }), 201

    @app.post("/api/media/<media_id>/complete")
    def complete_upload(media_id):
        if storage is None or publisher is None:
            return error("Media processing is not configured", 503)
        row = load(media_id)
        if row is None:
            return error("Media not found", 404)
        if row["status"] in ("ready", "rejected"):
            return jsonify(serialize(row, content_url(media_id) if row["status"] == "ready" else None))

        if row["status"] == "pending":
            try:
                head = storage.head(row["object_key"])
            except (BotoCoreError, ClientError):
                log.exception("S3 head failed")
                return error("Could not check the upload", 502)
            if head is None:
                return error("Upload not found in storage yet", 409)
            if head.get("ContentLength") != row["size_bytes"]:
                try:
                    storage.delete(row["object_key"])
                except (BotoCoreError, ClientError):
                    log.exception("could not delete mismatched upload %s", row["object_key"])
                with engine.begin() as conn:
                    conn.execute(update(media).where(media.c.id == media_id).values(
                        status="rejected", reject_reason="size mismatch", updated_at=func.now(),
                    ))
                return error("Uploaded file size does not match", 422)
            with engine.begin() as conn:
                conn.execute(update(media).where(media.c.id == media_id, media.c.status == "pending").values(
                    status="uploaded", updated_at=func.now(),
                ))

        # status is "uploaded": (re)announce it. Safe to repeat; the worker is idempotent.
        try:
            publisher.publish(events.MEDIA_UPLOADED, {
                "mediaId": media_id,
                "key": row["object_key"],
                "kind": row["kind"],
                "contentType": row["content_type"],
                "size": row["size_bytes"],
            })
        except Exception:  # noqa: BLE001
            log.exception("could not publish media.uploaded")
            return error("Upload saved but processing could not start; retry this request", 503)
        return jsonify(serialize(load(media_id))), 202

    # ---------- reads ----------

    @app.get("/api/media/<media_id>")
    def get_media(media_id):
        row = load(media_id)
        if row is None:
            return error("Media not found", 404)
        return jsonify(serialize(row, content_url(media_id) if row["status"] == "ready" else None))

    @app.get("/api/media/<media_id>/content")
    def media_content(media_id):
        target = cache.get_json(f"url:{media_id}")
        if target is None:
            row = load(media_id)
            if row is None or row["status"] != "ready":
                return error("Media not found", 404)
            if public_base_url:
                target, ttl = f"{public_base_url}/{row['object_key']}", 86400
            else:
                target = storage.presign_get(row["object_key"], download_url_ttl)
                # Leave a margin so a cached URL never hands out an expired signature.
                ttl = max(download_url_ttl - 600, 60)
            cache.set_json(f"url:{media_id}", target, ttl)
        response = redirect(target, code=302)
        response.headers["Cache-Control"] = "private, max-age=300"
        return response

    @app.errorhandler(413)
    def too_large(_error):
        return error("Request body too large", 413)

    return app
