"""Private S3 storage for post images and videos."""
import re
import uuid
from pathlib import PurePath

import boto3
from botocore.exceptions import ClientError


MEDIA_BY_EXTENSION = {
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".webp": ("image", "image/webp"),
    ".gif": ("image", "image/gif"),
    ".mp4": ("video", "video/mp4"),
    ".webm": ("video", "video/webm"),
    ".mov": ("video", "video/quicktime"),
}
ALLOWED_TAG_KEYS = frozenset({"media_kind", "post_id", "status"})
SINGLE_BYTE_RANGE = re.compile(r"bytes=(?:\d+-\d*|-\d+)$", re.IGNORECASE)


class InvalidMediaKey(ValueError):
    pass


class InvalidMediaRange(ValueError):
    pass


class S3MediaStore:
    def __init__(
        self,
        bucket,
        region=None,
        prefix="",
        client=None,
        presigned_url_ttl=300,
    ):
        if not bucket:
            raise ValueError("An S3 bucket name is required")
        self.bucket = bucket
        self.region = region or None
        self.prefix = prefix.strip("/")
        if any(part in {"", ".", ".."} for part in self.prefix.split("/") if self.prefix):
            raise ValueError("S3 media prefix contains an invalid path segment")
        if presigned_url_ttl <= 0:
            raise ValueError("Presigned URL lifetime must be positive")
        self.presigned_url_ttl = presigned_url_ttl
        self.client = client or boto3.client("s3", region_name=self.region)

    def _validate_key(self, key):
        if not isinstance(key, str) or not key or key.startswith("/"):
            raise InvalidMediaKey("Invalid media key")
        parts = key.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise InvalidMediaKey("Invalid media key")

        prefix_parts = self.prefix.split("/") if self.prefix else []
        if parts[: len(prefix_parts)] != prefix_parts:
            raise InvalidMediaKey("Media key is outside the configured prefix")
        media_path = parts[len(prefix_parts) :]
        if len(media_path) != 2 or media_path[0] not in {"images", "videos"}:
            raise InvalidMediaKey("Media key is outside the media paths")
        return key

    @staticmethod
    def _validate_upload(filename, content_type):
        extension = PurePath(filename or "").suffix.lower()
        media = MEDIA_BY_EXTENSION.get(extension)
        normalized_type = (content_type or "").split(";", 1)[0].strip().lower()
        if media is None or normalized_type != media[1]:
            raise ValueError("File extension and media content type are unsupported or do not match")
        return media[0], normalized_type, extension

    def put_object(self, fileobj, filename, content_type):
        media_type, normalized_type, extension = self._validate_upload(filename, content_type)
        if fileobj is None or not hasattr(fileobj, "read"):
            raise ValueError("A readable media stream is required")

        directory = "images" if media_type == "image" else "videos"
        key_parts = [part for part in (self.prefix, directory, f"{uuid.uuid4()}{extension}") if part]
        key = "/".join(key_parts)
        self.client.upload_fileobj(
            fileobj,
            self.bucket,
            key,
            ExtraArgs={"ContentType": normalized_type},
        )
        return {
            "media_key": key,
            "media_type": media_type,
            "media_content_type": normalized_type,
        }

    def update_object(self, old_key, fileobj, filename, content_type, *, delete_old=True):
        new_object = self.put_object(fileobj, filename, content_type)
        if delete_old and old_key and old_key != new_object["media_key"]:
            self.delete_object(old_key)
        return new_object

    def modify_object_tags(self, key, tags):
        self._validate_key(key)
        if not isinstance(tags, dict) or set(tags) - ALLOWED_TAG_KEYS:
            raise ValueError("Only media_kind, post_id, and status tags are supported")
        if any(value is not None and not isinstance(value, str) for value in tags.values()):
            raise ValueError("S3 tag values must be strings or null")

        existing = self.client.get_object_tagging(Bucket=self.bucket, Key=key).get("TagSet", [])
        merged_tags = {tag["Key"]: tag["Value"] for tag in existing}
        for name, value in tags.items():
            if value is None:
                merged_tags.pop(name, None)
            else:
                merged_tags[name] = value
        if len(merged_tags) > 10:
            raise ValueError("S3 objects support at most 10 tags")
        tag_set = [{"Key": name, "Value": value} for name, value in sorted(merged_tags.items())]
        self.client.put_object_tagging(
            Bucket=self.bucket,
            Key=key,
            Tagging={"TagSet": tag_set},
        )

    def delete_object(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=self._validate_key(key))

    def get_object_stream(self, key, range_header=None):
        self._validate_key(key)
        params = {"Bucket": self.bucket, "Key": key}
        if range_header:
            normalized_range = range_header.strip()
            if not SINGLE_BYTE_RANGE.fullmatch(normalized_range):
                raise InvalidMediaRange("Only a single byte range is supported")
            params["Range"] = normalized_range

        try:
            return self.client.get_object(**params)
        except self.client.exceptions.NoSuchKey:
            return None
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") == "InvalidRange":
                raise InvalidMediaRange(
                    "Requested byte range is not satisfiable"
                ) from error
            raise

    def presigned_url(self, key, expires_in=None):
        self._validate_key(key)
        expiry = self.presigned_url_ttl if expires_in is None else expires_in
        if not isinstance(expiry, int) or expiry <= 0:
            raise ValueError("Presigned URL lifetime must be a positive integer")
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expiry,
        )
