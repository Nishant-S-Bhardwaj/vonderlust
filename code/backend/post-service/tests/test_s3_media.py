import io
import re
import sys
import unittest
from pathlib import Path

from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from post_service.s3_media import InvalidMediaKey, InvalidMediaRange, S3MediaStore  # noqa: E402


class FakeS3Client:
    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self):
        self.objects = {}
        self.tags = {}
        self.calls = []

    def upload_fileobj(self, fileobj, bucket, key, ExtraArgs):
        self.calls.append(("upload", bucket, key, ExtraArgs))
        self.objects[key] = {
            "body": fileobj.read(),
            "content_type": ExtraArgs["ContentType"],
        }

    def delete_object(self, **kwargs):
        self.calls.append(("delete", kwargs))
        self.objects.pop(kwargs["Key"], None)

    def put_object_tagging(self, **kwargs):
        self.calls.append(("tag", kwargs))
        self.tags[kwargs["Key"]] = kwargs["Tagging"]["TagSet"]

    def get_object_tagging(self, **kwargs):
        self.calls.append(("get-tags", kwargs))
        return {"TagSet": self.tags.get(kwargs["Key"], [])}

    def get_object(self, **kwargs):
        self.calls.append(("get", kwargs))
        try:
            stored = self.objects[kwargs["Key"]]
        except KeyError as error:
            raise self.exceptions.NoSuchKey from error

        body = stored["body"]
        response = {
            "Body": io.BytesIO(body),
            "ContentLength": len(body),
            "ContentType": stored["content_type"],
        }
        if "Range" in kwargs:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", kwargs["Range"])
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else len(body) - 1
            if start >= len(body):
                raise ClientError(
                    {
                        "Error": {
                            "Code": "InvalidRange",
                            "Message": "The requested range is not satisfiable",
                        }
                    },
                    "GetObject",
                )
            end = min(end, len(body) - 1)
            response["Body"] = io.BytesIO(body[start : end + 1])
            response["ContentLength"] = end - start + 1
            response["ContentRange"] = f"bytes {start}-{end}/{len(body)}"
        return response

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.calls.append(("presign", operation, Params, ExpiresIn))
        return "https://example.invalid/media"


class S3MediaStoreTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeS3Client()
        self.store = S3MediaStore(
            bucket="media-bucket",
            region="ap-south-1",
            prefix="posts",
            client=self.client,
        )

    def test_put_validates_type_and_creates_prefixed_image_and_video_keys(self):
        image = self.store.put_object(io.BytesIO(b"image"), "photo.JPG", "image/jpeg")
        video = self.store.put_object(io.BytesIO(b"video"), "clip.webm", "video/webm")

        self.assertRegex(image["media_key"], r"^posts/images/[0-9a-f-]+\.jpg$")
        self.assertEqual(image["media_type"], "image")
        self.assertEqual(image["media_content_type"], "image/jpeg")
        self.assertRegex(video["media_key"], r"^posts/videos/[0-9a-f-]+\.webm$")
        self.assertEqual(video["media_type"], "video")

    def test_put_rejects_mime_extension_mismatch_without_uploading(self):
        with self.assertRaises(ValueError):
            self.store.put_object(io.BytesIO(b"image"), "photo.png", "image/jpeg")
        self.assertEqual(self.client.calls, [])

    def test_update_tags_delete_and_presigned_url(self):
        old = self.store.put_object(io.BytesIO(b"old"), "old.gif", "image/gif")
        new = self.store.update_object(
            old["media_key"],
            io.BytesIO(b"new"),
            "new.gif",
            "image/gif",
        )
        self.assertNotIn(old["media_key"], self.client.objects)

        self.store.modify_object_tags(
            new["media_key"],
            {"media_kind": "image", "post_id": "42", "status": "published"},
        )
        tag_call = next(call for call in self.client.calls if call[0] == "tag")
        self.assertEqual(
            tag_call[1]["Tagging"]["TagSet"],
            [
                {"Key": "media_kind", "Value": "image"},
                {"Key": "post_id", "Value": "42"},
                {"Key": "status", "Value": "published"},
            ],
        )
        self.store.modify_object_tags(new["media_key"], {"status": "archived"})
        self.assertEqual(
            self.client.tags[new["media_key"]],
            [
                {"Key": "media_kind", "Value": "image"},
                {"Key": "post_id", "Value": "42"},
                {"Key": "status", "Value": "archived"},
            ],
        )

        self.assertEqual(
            self.store.presigned_url(new["media_key"], expires_in=120),
            "https://example.invalid/media",
        )
        self.store.delete_object(new["media_key"])
        self.assertNotIn(new["media_key"], self.client.objects)

    def test_get_stream_passes_range_and_rejects_out_of_scope_keys(self):
        media = self.store.put_object(io.BytesIO(b"012345"), "clip.mp4", "video/mp4")
        result = self.store.get_object_stream(media["media_key"], "bytes=1-3")

        self.assertEqual(result["Body"].read(), b"123")
        self.assertEqual(result["ContentRange"], "bytes 1-3/6")
        self.assertEqual(self.client.calls[-1][1]["Range"], "bytes=1-3")
        with self.assertRaises(InvalidMediaRange):
            self.store.get_object_stream(media["media_key"], "bytes=0-1,4-5")
        with self.assertRaises(InvalidMediaRange):
            self.store.get_object_stream(media["media_key"], "bytes=6-")
        with self.assertRaises(InvalidMediaKey):
            self.store.get_object_stream("other/images/private.jpg")


if __name__ == "__main__":
    unittest.main()
