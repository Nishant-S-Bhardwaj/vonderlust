import io
import os
import sys
import unittest
from pathlib import Path

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
    insert,
    inspect,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1] / "shared" / "common")]
os.environ.setdefault("LOG_LEVEL", "WARNING")

import fakeredis  # noqa: E402

from post_service.app import create_app  # noqa: E402
from post_service.db import migrate  # noqa: E402
from post_service.repository import PostRepository  # noqa: E402
from vonderlust_common.cache import Cache  # noqa: E402
from vonderlust_common.db import make_engine  # noqa: E402


class RecordingMediaStore:
    def __init__(self):
        self.objects = {}
        self.tags = {}
        self.next_key = 1

    def put_object(self, fileobj, filename, content_type):
        media_type = content_type.split("/", 1)[0]
        extension = Path(filename).suffix.lower()
        directory = "images" if media_type == "image" else "videos"
        key = f"posts/{directory}/{self.next_key}{extension}"
        self.next_key += 1
        self.objects[key] = (fileobj.read(), content_type)
        return {
            "media_key": key,
            "media_type": media_type,
            "media_content_type": content_type,
        }

    def update_object(self, old_key, fileobj, filename, content_type, *, delete_old=True):
        media = self.put_object(fileobj, filename, content_type)
        if delete_old and old_key:
            self.delete_object(old_key)
        return media

    def modify_object_tags(self, key, tags):
        self.tags[key] = tags

    def delete_object(self, key):
        self.objects.pop(key, None)

    def get_object_stream(self, key, range_header=None):
        if key not in self.objects:
            return None
        data, content_type = self.objects[key]
        result = {
            "Body": io.BytesIO(data),
            "ContentLength": len(data),
            "ContentType": content_type,
        }
        if range_header:
            start_text, end_text = range_header.removeprefix("bytes=").split("-", 1)
            start = int(start_text or 0)
            end = int(end_text) if end_text else len(data) - 1
            result["Body"] = io.BytesIO(data[start : end + 1])
            result["ContentLength"] = end - start + 1
            result["ContentRange"] = f"bytes {start}-{end}/{len(data)}"
        return result


class PostServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine("sqlite://")
        migrate(self.engine)
        self.cache = Cache(fakeredis.FakeRedis(decode_responses=True), prefix="posts")
        self.app = create_app(self.engine, self.cache)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.engine.dispose()

    def create(self, **overrides):
        body = {"username": "new.traveller", "location": "Ooty", "caption": "Tea hills"}
        body.update(overrides)
        return self.client.post("/api/posts", json=body)

    def test_health_stories_and_seeded_feed(self):
        self.assertEqual(self.client.get("/api/health").json["status"], "ok")
        self.assertEqual(len(self.client.get("/api/stories").json["stories"]), 4)
        posts = self.client.get("/api/posts").json["posts"]
        self.assertEqual([p["username"] for p in posts], ["meera.goes", "adventure_with_aarav"])
        self.assertIsNone(posts[0]["mediaKey"])
        self.assertIsNone(posts[0]["mediaType"])
        self.assertIsNone(posts[0]["mediaContentType"])
        self.assertEqual(self.client.get("/readyz").status_code, 200)

    def test_search(self):
        response = self.client.get("/api/search?q=GOA")
        self.assertEqual([p["username"] for p in response.json["posts"]], ["meera.goes"])
        # LIKE wildcards are matched literally, not as "everything".
        self.assertEqual(self.client.get("/api/search?q=%25").json["posts"], [])

    def test_like_unlike_never_negative(self):
        first = self.client.get("/api/posts").json["posts"][-1]
        self.assertEqual(self.client.post(f"/api/posts/{first['id']}/like").json["likes"], 2784)
        self.assertEqual(self.client.delete(f"/api/posts/{first['id']}/like").json["likes"], 2783)
        self.assertEqual(self.client.post("/api/posts/999/like").status_code, 404)

    def test_guide_unlock_is_not_available(self):
        post = self.client.get("/api/posts").json["posts"][0]
        self.assertNotIn("hasGuide", post)
        self.assertNotIn("price", post)
        self.assertEqual(self.client.post(f"/api/posts/{post['id']}/unlock").status_code, 404)

    def test_create_validation(self):
        self.assertEqual(self.create(username="Bad Name!").status_code, 400)
        self.assertEqual(self.create(caption="x" * 2201).status_code, 400)

    def test_create_text_post_is_immediately_published(self):
        self.client.get("/api/posts")
        response = self.create()
        self.assertEqual(response.status_code, 201)
        post = response.json
        self.assertEqual(post["status"], "published")
        self.assertEqual(post["caption"], "Tea hills")
        self.assertIsNone(post["mediaKey"])
        self.assertIsNone(post["mediaType"])
        self.assertIsNone(post["mediaContentType"])
        self.assertEqual(self.client.get("/api/posts").json["posts"][0]["id"], post["id"])
        self.assertEqual(self.client.get("/api/posts?username=new.traveller").json["posts"][0]["id"], post["id"])

    def test_repository_media_metadata_update_and_delete(self):
        repo = self.app.extensions["repo"]
        post_id = repo.create(
            "new.traveller",
            "Ooty",
            "Tea hills",
            media_key="posts/123/photo.jpg",
            media_type="image",
            media_content_type="image/jpeg",
        )

        created = repo.get(post_id)
        self.assertEqual(created["mediaKey"], "posts/123/photo.jpg")
        self.assertEqual(created["mediaType"], "image")
        self.assertEqual(created["mediaContentType"], "image/jpeg")

        updated = repo.update_post(post_id, caption="Nilgiri tea hills", media_type="photo")
        self.assertEqual(updated["caption"], "Nilgiri tea hills")
        self.assertEqual(updated["mediaKey"], "posts/123/photo.jpg")
        self.assertEqual(updated["mediaType"], "photo")
        self.assertEqual(updated["mediaContentType"], "image/jpeg")

        deleted = repo.delete_post(post_id)
        self.assertEqual(deleted["mediaKey"], "posts/123/photo.jpg")
        self.assertEqual(deleted["mediaContentType"], "image/jpeg")
        self.assertIsNone(repo.get(post_id))
        self.assertIsNone(repo.delete_post(post_id))

    def test_update_post_can_clear_nullable_media_fields(self):
        repo = self.app.extensions["repo"]
        post_id = repo.create(
            "new.traveller",
            "Ooty",
            "Tea hills",
            media_key="posts/123/photo.jpg",
            media_type="image",
            media_content_type="image/jpeg",
        )

        updated = repo.update_post(
            post_id,
            media_key=None,
            media_type=None,
            media_content_type=None,
        )
        self.assertIsNone(updated["mediaKey"])
        self.assertIsNone(updated["mediaType"])
        self.assertIsNone(updated["mediaContentType"])

    def test_media_api_upload_stream_update_tag_and_delete(self):
        media_store = RecordingMediaStore()
        app = create_app(self.engine, self.cache, media_store=media_store)
        app.config["TESTING"] = True
        client = app.test_client()

        created = client.post(
            "/api/posts",
            data={
                "username": "new.traveller",
                "location": "Ooty",
                "caption": "Tea hills",
                "media": (io.BytesIO(b"first-video"), "first.mp4", "video/mp4"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 201)
        post_id = created.json["id"]
        old_key = created.json["mediaKey"]

        video = client.get(
            f"/api/posts/{post_id}/video",
            headers={"Range": "bytes=1-4"},
        )
        self.assertEqual(video.status_code, 206)
        self.assertEqual(video.data, b"irst")
        self.assertEqual(video.headers["Content-Range"], "bytes 1-4/11")
        self.assertEqual(video.headers["Accept-Ranges"], "bytes")

        updated = client.put(
            f"/api/posts/{post_id}",
            data={
                "caption": "Updated hills",
                "media": (io.BytesIO(b"replacement"), "new.mp4", "video/mp4"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(updated.status_code, 200)
        new_key = updated.json["mediaKey"]
        self.assertNotIn(old_key, media_store.objects)
        self.assertEqual(updated.json["caption"], "Updated hills")

        tags = {"media_kind": "video", "post_id": str(post_id), "status": "published"}
        tagged = client.patch(f"/api/posts/{post_id}/media-tags", json=tags)
        self.assertEqual(tagged.status_code, 200)
        self.assertEqual(media_store.tags[new_key], tags)

        media = client.get(f"/api/media/{new_key}", headers={"Range": "bytes=0-3"})
        self.assertEqual(media.status_code, 206)
        self.assertEqual(media.data, b"repl")

        deleted = client.delete(f"/api/posts/{post_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json["mediaKey"], new_key)
        self.assertNotIn(new_key, media_store.objects)
        self.assertIsNone(self.app.extensions["repo"].get(post_id))

    def test_migrate_adds_nullable_media_columns_to_existing_rows(self):
        engine = make_engine("sqlite://")
        legacy_posts = Table(
            "posts",
            MetaData(),
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("username", String(30), nullable=False),
            Column("location", String(80), nullable=False, server_default=""),
            Column("caption", Text, nullable=False, server_default=""),
            Column("likes", Integer, nullable=False, server_default="0"),
            Column("status", String(16), nullable=False, server_default="published"),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        )
        try:
            legacy_posts.create(engine)
            with engine.begin() as conn:
                conn.execute(
                    insert(legacy_posts).values(
                        username="existing.user",
                        location="Ooty",
                        caption="Old post",
                    )
                )

            migrate(engine, with_seed=False)
            migrate(engine, with_seed=False)

            post = PostRepository(engine).get(1)
            self.assertEqual(post["caption"], "Old post")
            self.assertIsNone(post["mediaKey"])
            self.assertIsNone(post["mediaType"])
            self.assertIsNone(post["mediaContentType"])
            columns = {column["name"]: column for column in inspect(engine).get_columns("posts")}
            self.assertTrue(columns["media_key"]["nullable"])
            self.assertTrue(columns["media_type"]["nullable"])
            self.assertTrue(columns["media_content_type"]["nullable"])
        finally:
            engine.dispose()

    def test_media_routes_require_configured_storage(self):
        self.assertEqual(self.client.get("/api/media/posts/images/photo.jpg").status_code, 503)
        self.assertEqual(self.client.post("/api/media/uploads", json={}).status_code, 405)

    def test_rate_limit(self):
        os.environ["POST_RATE_LIMIT_PER_HOUR"] = "2"
        try:
            app = create_app(self.engine, self.cache)
            client = app.test_client()
            # A client rotating fake left-most X-Forwarded-For values is still one client.
            codes = [
                client.post("/api/posts", json={"username": "spammer"},
                            headers={"X-Forwarded-For": f"6.6.6.{i}, 10.0.0.9"}).status_code
                for i in range(3)
            ]
        finally:
            del os.environ["POST_RATE_LIMIT_PER_HOUR"]
        self.assertEqual(codes, [201, 201, 429])

    def test_works_when_redis_is_down(self):
        dead = Cache.from_url("redis://127.0.0.1:1/0", prefix="posts")
        client = create_app(self.engine, dead).test_client()
        self.assertEqual(len(client.get("/api/posts").json["posts"]), 2)
        self.assertEqual(client.post("/api/posts", json={"username": "abc"}).status_code, 201)


if __name__ == "__main__":
    unittest.main()
