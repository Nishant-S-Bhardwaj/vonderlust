"""Post storage and business rules."""
from sqlalchemy import and_, case, func, insert, or_, select, update

from vonderlust_common.db import upsert

from .db import media_status, post_media, posts


class PostRepository:
    def __init__(self, engine, media_url_template="/api/media/{id}/content"):
        self.engine = engine
        self.media_url_template = media_url_template

    # ---------- reads ----------

    def _media_for(self, conn, post_ids):
        if not post_ids:
            return {}
        rows = conn.execute(
            select(
                post_media.c.post_id,
                post_media.c.media_id,
                post_media.c.external_url,
                func.coalesce(media_status.c.kind, post_media.c.kind).label("kind"),
                func.coalesce(media_status.c.status, "pending").label("media_status"),
            )
            .select_from(post_media.outerjoin(media_status, media_status.c.media_id == post_media.c.media_id))
            .where(post_media.c.post_id.in_(post_ids))
            .order_by(post_media.c.post_id, post_media.c.position)
        ).mappings()
        grouped = {}
        for row in rows:
            if row["media_id"]:
                item = {
                    "id": row["media_id"],
                    "kind": row["kind"],
                    "status": row["media_status"],
                    "url": self.media_url_template.format(id=row["media_id"]) if row["media_status"] == "ready" else None,
                }
            else:
                item = {"id": None, "kind": row["kind"] or "image", "status": "ready", "url": row["external_url"]}
            grouped.setdefault(row["post_id"], []).append(item)
        return grouped

    def _serialize(self, row, media):
        cover = next((m for m in media if m["kind"] == "image" and m["url"]), None)
        return {
            "id": row["id"],
            "username": row["username"],
            "location": row["location"],
            "caption": row["caption"],
            "likes": row["likes"],
            "status": row["status"],
            "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
            "media": media,
            # Kept for older clients that read a single image field.
            "image": cover["url"] if cover else None,
        }

    def _list(self, conn, where, limit, before_id=None):
        query = select(posts).where(where)
        if before_id:
            query = query.where(posts.c.id < before_id)
        rows = conn.execute(query.order_by(posts.c.id.desc()).limit(limit)).mappings().all()
        media = self._media_for(conn, [r["id"] for r in rows])
        return [self._serialize(r, media.get(r["id"], [])) for r in rows]

    def feed(self, limit=20, before_id=None):
        with self.engine.connect() as conn:
            items = self._list(conn, posts.c.status == "published", limit, before_id)
        next_cursor = items[-1]["id"] if len(items) == limit else None
        return {"posts": items, "nextCursor": next_cursor}

    def by_user(self, username, limit=60):
        with self.engine.connect() as conn:
            return self._list(conn, and_(posts.c.status == "published", posts.c.username == username), limit)

    def search(self, query, limit=50):
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        with self.engine.connect() as conn:
            return self._list(
                conn,
                and_(
                    posts.c.status == "published",
                    or_(
                        posts.c.username.ilike(pattern, escape="\\"),
                        posts.c.location.ilike(pattern, escape="\\"),
                        posts.c.caption.ilike(pattern, escape="\\"),
                    ),
                ),
                limit,
            )

    def get(self, post_id):
        with self.engine.connect() as conn:
            row = conn.execute(select(posts).where(posts.c.id == post_id)).mappings().first()
            if row is None:
                return None
            return self._serialize(row, self._media_for(conn, [post_id]).get(post_id, []))

    # ---------- writes ----------

    def create(self, username, location, caption, media_ids):
        with self.engine.begin() as conn:
            post_id = conn.execute(insert(posts).values(
                username=username, location=location, caption=caption, status="processing",
            )).inserted_primary_key[0]
            for position, media_id in enumerate(media_ids):
                conn.execute(insert(post_media).values(post_id=post_id, position=position, media_id=media_id))
                # Don't overwrite a status an earlier event already delivered.
                upsert(conn, media_status, {"media_id": media_id, "status": "pending"}, ["media_id"])
        return post_id

    def apply_media_event(self, media_id, status, kind=None):
        """Record a media status from an event. Returns ids of posts whose state may change."""
        with self.engine.begin() as conn:
            upsert(
                conn,
                media_status,
                {"media_id": media_id, "status": status, "kind": kind, "updated_at": func.now()},
                ["media_id"],
                update=["status", "kind", "updated_at"],
                # Only move forward: pending -> ready/rejected. Never back to pending.
                where=lambda excluded: media_status.c.status == "pending",
            )
            return [row[0] for row in conn.execute(
                select(post_media.c.post_id).where(post_media.c.media_id == media_id).distinct()
            )]

    def recompute_status(self, post_id):
        """Publish a processing post once all media is ready, or fail it if any was rejected.

        Returns the new status if this call changed it, else None. The conditional
        UPDATE means only one concurrent caller wins (and publishes the event).
        """
        with self.engine.begin() as conn:
            counts = conn.execute(
                select(
                    func.count().label("total"),
                    func.sum(case((media_status.c.status == "ready", 1), else_=0)).label("ready"),
                    func.sum(case((media_status.c.status == "rejected", 1), else_=0)).label("rejected"),
                )
                .select_from(post_media.join(media_status, media_status.c.media_id == post_media.c.media_id))
                .where(post_media.c.post_id == post_id)
            ).mappings().one()
            total, ready, rejected = counts["total"], counts["ready"] or 0, counts["rejected"] or 0
            if total == 0:
                return None
            if rejected:
                new_status = "failed"
            elif ready == total:
                new_status = "published"
            else:
                return None
            result = conn.execute(
                update(posts)
                .where(and_(posts.c.id == post_id, posts.c.status == "processing"))
                .values(status=new_status)
            )
            return new_status if result.rowcount else None

    def change_likes(self, post_id, delta):
        with self.engine.begin() as conn:
            if delta > 0:
                stmt = update(posts).values(likes=posts.c.likes + 1)
            else:
                stmt = update(posts).values(likes=case((posts.c.likes > 0, posts.c.likes - 1), else_=0))
            result = conn.execute(
                stmt.where(and_(posts.c.id == post_id, posts.c.status == "published")).returning(posts.c.likes)
            ).first()
        return None if result is None else result[0]
