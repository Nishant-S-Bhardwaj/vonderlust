import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1] / "libs" / "common")]
os.environ.setdefault("LOG_LEVEL", "WARNING")

import fakeredis  # noqa: E402

from post_service.app import create_app  # noqa: E402
from post_service.db import migrate  # noqa: E402
from post_service.lifecycle import handle_media_event  # noqa: E402
from vonderlust_common import events  # noqa: E402
from vonderlust_common.cache import Cache  # noqa: E402
from vonderlust_common.db import make_engine  # noqa: E402

M1 = "a" * 32
M2 = "b" * 32


class PostServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine("sqlite://")
        migrate(self.engine)
        self.cache = Cache(fakeredis.FakeRedis(decode_responses=True), prefix="posts")
        self.publisher = events.RecordingPublisher()
        self.app = create_app(self.engine, self.cache, self.publisher)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.repo = self.app.extensions["repo"]

    def tearDown(self):
        self.engine.dispose()

    def media_event(self, media_id, event_type=events.MEDIA_READY, kind="image"):
        handle_media_event(self.repo, self.cache, self.publisher, {
            "type": event_type, "data": {"mediaId": media_id, "kind": kind},
        })

    def create(self, media_ids, **overrides):
        body = {"username": "new.traveller", "location": "Ooty", "caption": "Tea hills", "mediaIds": media_ids}
        body.update(overrides)
        return self.client.post("/api/posts", json=body)

    def test_health_stories_and_seeded_feed(self):
        self.assertEqual(self.client.get("/api/health").json["status"], "ok")
        self.assertEqual(len(self.client.get("/api/stories").json["stories"]), 4)
        posts = self.client.get("/api/posts").json["posts"]
        self.assertEqual([p["username"] for p in posts], ["meera.goes", "adventure_with_aarav"])
        self.assertEqual(posts[0]["media"][0]["kind"], "image")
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
        self.assertEqual(self.create([M1], username="Bad Name!").status_code, 400)
        self.assertEqual(self.create([]).status_code, 400)
        self.assertEqual(self.create(["not-a-media-id"]).status_code, 400)
        self.assertEqual(self.create([M1, M1]).status_code, 400)
        self.assertEqual(self.create([M1], caption="x" * 2201).status_code, 400)

    def test_post_publishes_when_all_media_ready(self):
        response = self.create([M1, M2])
        self.assertEqual(response.status_code, 202)
        post = response.json
        self.assertEqual(post["status"], "processing")
        self.assertEqual(self.client.get("/api/posts").json["posts"][0]["username"], "meera.goes")  # feed now cached

        self.media_event(M1)
        self.assertEqual(self.client.get(f"/api/posts/{post['id']}").json["status"], "processing")
        self.media_event(M2, kind="video")

        published = self.client.get(f"/api/posts/{post['id']}").json
        self.assertEqual(published["status"], "published")
        self.assertEqual([m["kind"] for m in published["media"]], ["image", "video"])
        self.assertEqual(published["media"][1]["url"], f"/api/media/{M2}/content")
        # Feed cache was invalidated by the publish.
        self.assertEqual(self.client.get("/api/posts").json["posts"][0]["id"], post["id"])
        self.assertEqual(self.client.get("/api/posts?username=new.traveller").json["posts"][0]["id"], post["id"])
        types = [e["type"] for e in self.publisher.events]
        self.assertEqual(types.count(events.POST_PUBLISHED), 1)
        self.assertIn(events.POST_CREATED, types)

    def test_media_event_before_post_is_not_lost(self):
        self.media_event(M1)
        post = self.create([M1]).json
        self.assertEqual(post["status"], "published")

    def test_rejected_media_fails_post_and_status_never_goes_back(self):
        post = self.create([M1, M2]).json
        self.media_event(M1, events.MEDIA_REJECTED)
        self.media_event(M1)  # late/duplicate ready must not undo the rejection
        self.media_event(M2)
        self.assertEqual(self.client.get(f"/api/posts/{post['id']}").json["status"], "failed")
        self.assertNotIn(post["id"], [p["id"] for p in self.client.get("/api/posts").json["posts"]])

    def test_duplicate_ready_events_publish_once(self):
        post = self.create([M1]).json
        self.media_event(M1)
        self.media_event(M1)
        self.assertEqual(self.client.get(f"/api/posts/{post['id']}").json["status"], "published")
        self.assertEqual([e["type"] for e in self.publisher.events].count(events.POST_PUBLISHED), 1)

    def test_processing_posts_cannot_be_liked(self):
        post = self.create([M1]).json
        self.assertEqual(self.client.post(f"/api/posts/{post['id']}/like").status_code, 404)

    def test_rate_limit(self):
        os.environ["POST_RATE_LIMIT_PER_HOUR"] = "2"
        try:
            app = create_app(self.engine, self.cache, self.publisher)
            client = app.test_client()
            body = {"username": "spammer", "mediaIds": [M1]}
            # A client rotating fake left-most X-Forwarded-For values is still one client.
            codes = [
                client.post("/api/posts", json={**body, "mediaIds": [c * 32]},
                            headers={"X-Forwarded-For": f"6.6.6.{i}, 10.0.0.9"}).status_code
                for i, c in enumerate("cde")
            ]
        finally:
            del os.environ["POST_RATE_LIMIT_PER_HOUR"]
        self.assertEqual(codes, [202, 202, 429])

    def test_works_when_redis_is_down(self):
        dead = Cache.from_url("redis://127.0.0.1:1/0", prefix="posts")
        client = create_app(self.engine, dead, self.publisher).test_client()
        self.assertEqual(len(client.get("/api/posts").json["posts"]), 2)
        self.assertEqual(client.post("/api/posts", json={"username": "abc", "mediaIds": [M1]}).status_code, 202)

    def test_publish_failure_does_not_fail_request(self):
        client = create_app(self.engine, self.cache, events.RecordingPublisher(fail=True)).test_client()
        self.assertEqual(client.post("/api/posts", json={"username": "abc", "mediaIds": [M1]}).status_code, 202)


if __name__ == "__main__":
    unittest.main()
