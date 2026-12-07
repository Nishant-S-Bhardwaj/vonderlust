"""Post storage and business rules."""
from sqlalchemy import and_, case, insert, or_, select, update

from .db import posts


class PostRepository:
    def __init__(self, engine):
        self.engine = engine

    # ---------- reads ----------
    def _serialize(self, row):
        return {
            "id": row["id"],
            "username": row["username"],
            "location": row["location"],
            "caption": row["caption"],
            "likes": row["likes"],
            "status": row["status"],
            "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
        }

    def _list(self, conn, where, limit, before_id=None):
        query = select(posts).where(where)
        if before_id:
            query = query.where(posts.c.id < before_id)
        rows = conn.execute(query.order_by(posts.c.id.desc()).limit(limit)).mappings().all()
        return [self._serialize(row) for row in rows]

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
            return self._serialize(row)

    # ---------- writes ----------

    def create(self, username, location, caption):
        with self.engine.begin() as conn:
            post_id = conn.execute(insert(posts).values(
                username=username, location=location, caption=caption, status="published",
            )).inserted_primary_key[0]
        return post_id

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
