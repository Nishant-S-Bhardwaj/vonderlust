import os
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1] / "libs" / "common")]
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION="ap-south-1")

import boto3  # noqa: E402
import fakeredis  # noqa: E402
from moto import mock_aws  # noqa: E402
from sqlalchemy import select  # noqa: E402

from media_service.app import create_app  # noqa: E402
from media_service.db import media, migrate  # noqa: E402
from media_service.storage import Storage  # noqa: E402
from media_service.validation import matches  # noqa: E402
from media_service.worker import MediaProcessor  # noqa: E402
from vonderlust_common import events  # noqa: E402
from vonderlust_common.cache import Cache  # noqa: E402
from vonderlust_common.db import make_engine  # noqa: E402

BUCKET = "vonderlust-test-media"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 120


@mock_aws
class MediaServiceTests(unittest.TestCase):
    def setUp(self):
        boto3.client("s3", region_name="ap-south-1").create_bucket(
            Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"},
        )
        self.engine = make_engine("sqlite://")
        migrate(self.engine)
        self.cache = Cache(fakeredis.FakeRedis(decode_responses=True), prefix="media")
        self.publisher = events.RecordingPublisher()
        self.storage = Storage(BUCKET, region="ap-south-1")
        self.app = create_app(self.engine, self.cache, self.publisher, self.storage)
        self.client = self.app.test_client()
        self.worker = MediaProcessor(self.engine, self.storage, self.publisher, self.cache)

    def tearDown(self):
        self.engine.dispose()

    def start(self, content_type="image/png", size=len(PNG)):
        return self.client.post("/api/media/uploads", json={"contentType": content_type, "size": size})

    def put(self, media_id, body, content_type):
        with self.engine.connect() as conn:
            key = conn.execute(select(media.c.object_key).where(media.c.id == media_id)).scalar_one()
        self.storage.client.put_object(Bucket=BUCKET, Key=key, Body=body, ContentType=content_type)
        return key

    def last_event(self):
        return self.publisher.events[-1]

    def test_rejects_bad_requests(self):
        self.assertEqual(self.start("application/pdf").status_code, 415)
        self.assertEqual(self.start(size=0).status_code, 400)
        self.assertEqual(self.start(size=16 * 1024 * 1024).status_code, 413)  # images max 15 MB
        self.assertEqual(self.start("video/mp4", 201 * 1024 * 1024).status_code, 413)  # videos max 200 MB
        self.assertEqual(self.start("video/mp4", 150 * 1024 * 1024).status_code, 201)

    def test_presigned_put_signs_type_and_size_on_regional_endpoint(self):
        response = self.start()
        self.assertEqual(response.status_code, 201)
        url = urlparse(response.json["upload"]["url"])
        self.assertEqual(url.hostname, f"{BUCKET}.s3.ap-south-1.amazonaws.com")
        signed = parse_qs(url.query)["X-Amz-SignedHeaders"][0].split(";")
        self.assertIn("content-length", signed)
        self.assertIn("content-type", signed)
        self.assertRegex(url.path, r"^/media/\d{4}/\d{2}/[0-9a-f]{32}\.png$")

    def test_full_image_flow(self):
        media_id = self.start().json["mediaId"]
        self.assertEqual(self.client.post(f"/api/media/{media_id}/complete").status_code, 409)  # not uploaded yet
        self.assertEqual(self.client.get(f"/api/media/{media_id}/content").status_code, 404)

        self.put(media_id, PNG, "image/png")
        response = self.client.post(f"/api/media/{media_id}/complete")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json["status"], "uploaded")
        uploaded = self.last_event()
        self.assertEqual(uploaded["type"], events.MEDIA_UPLOADED)

        self.worker.handle(uploaded)
        self.assertEqual(self.last_event()["type"], events.MEDIA_READY)
        self.assertEqual(self.last_event()["data"]["kind"], "image")
        self.assertEqual(self.client.get(f"/api/media/{media_id}").json["status"], "ready")

        content = self.client.get(f"/api/media/{media_id}/content")
        self.assertEqual(content.status_code, 302)
        self.assertIn("X-Amz-Signature", content.headers["Location"])
        # Second call served from the Redis URL cache: same signed URL.
        self.assertEqual(self.client.get(f"/api/media/{media_id}/content").headers["Location"], content.headers["Location"])

        # Redelivery re-announces without re-processing.
        self.worker.handle(uploaded)
        self.assertEqual(self.last_event()["type"], events.MEDIA_READY)

    def test_video_flow(self):
        media_id = self.start("video/quicktime", len(MP4)).json["mediaId"]
        self.put(media_id, MP4, "video/quicktime")
        self.client.post(f"/api/media/{media_id}/complete")
        self.worker.handle(self.last_event())
        self.assertEqual(self.last_event()["type"], events.MEDIA_READY)
        self.assertEqual(self.last_event()["data"]["kind"], "video")

    def test_disguised_file_is_rejected_and_deleted(self):
        fake = b"<?php echo 'hi'; ?>" + b" " * 109
        media_id = self.start(size=len(fake)).json["mediaId"]
        key = self.put(media_id, fake, "image/png")
        self.client.post(f"/api/media/{media_id}/complete")
        self.worker.handle(self.last_event())
        self.assertEqual(self.last_event()["type"], events.MEDIA_REJECTED)
        self.assertEqual(self.client.get(f"/api/media/{media_id}").json["status"], "rejected")
        self.assertIsNone(self.storage.head(key))

    def test_size_mismatch_is_rejected(self):
        media_id = self.start(size=len(PNG)).json["mediaId"]
        self.put(media_id, PNG + b"extra", "image/png")
        self.assertEqual(self.client.post(f"/api/media/{media_id}/complete").status_code, 422)

    def test_complete_can_be_retried_when_broker_is_down(self):
        media_id = self.start().json["mediaId"]
        self.put(media_id, PNG, "image/png")
        self.publisher.fail = True
        self.assertEqual(self.client.post(f"/api/media/{media_id}/complete").status_code, 503)
        self.publisher.fail = False
        self.assertEqual(self.client.post(f"/api/media/{media_id}/complete").status_code, 202)
        self.assertEqual(self.last_event()["data"]["mediaId"], media_id)

    def test_signature_matching(self):
        self.assertEqual(matches("image/png", PNG), (True, None))
        self.assertEqual(matches("video/mp4", MP4), (True, None))
        self.assertFalse(matches("image/jpeg", PNG)[0])
        self.assertFalse(matches("video/webm", b"hello world")[0])

    def test_storage_not_configured(self):
        os.environ.pop("S3_BUCKET", None)
        client = create_app(self.engine, self.cache, self.publisher).test_client()
        self.assertFalse(client.get("/healthz").json["storage"])
        self.assertEqual(self.start_with(client).status_code, 503)

    def start_with(self, client):
        return client.post("/api/media/uploads", json={"contentType": "image/png", "size": 10})


if __name__ == "__main__":
    unittest.main()
