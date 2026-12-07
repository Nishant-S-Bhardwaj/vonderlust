import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1] / "shared" / "common")]
os.environ.setdefault("LOG_LEVEL", "WARNING")

import fakeredis  # noqa: E402

from post_service.app import create_app  # noqa: E402
from post_service.db import migrate  # noqa: E402
from vonderlust_common.cache import Cache  # noqa: E402
from vonderlust_common.db import make_engine  # noqa: E402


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
        self.assertNotIn("media", posts[0])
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
        self.assertNotIn("media", post)
        self.assertEqual(self.client.get("/api/posts").json["posts"][0]["id"], post["id"])
        self.assertEqual(self.client.get("/api/posts?username=new.traveller").json["posts"][0]["id"], post["id"])

    def test_media_api_is_removed(self):
        self.assertEqual(self.client.get("/api/media/config").status_code, 404)
        self.assertEqual(self.client.post("/api/media/uploads", json={}).status_code, 404)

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
