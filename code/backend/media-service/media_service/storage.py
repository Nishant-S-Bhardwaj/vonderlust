"""S3 access for the existing media bucket."""
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from vonderlust_common.config import env


class Storage:
    def __init__(self, bucket, region="us-east-1", endpoint_url=None, public_endpoint_url=None):
        self.bucket = bucket
        self.region = region
        self.client = self._client(endpoint_url)
        # Presigned URLs must use a host the *browser* can reach (differs from the
        # in-cluster endpoint when using a local S3 mock).
        self.public_client = self._client(public_endpoint_url) if public_endpoint_url else self.client

    @classmethod
    def from_env(cls):
        bucket = env("S3_BUCKET")
        if not bucket:
            return None
        return cls(
            bucket,
            region=env("AWS_DEFAULT_REGION", env("AWS_REGION", "us-east-1")),
            endpoint_url=env("S3_ENDPOINT_URL"),
            public_endpoint_url=env("S3_PUBLIC_ENDPOINT_URL"),
        )

    def _client(self, endpoint_url):
        if endpoint_url:
            config = Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"mode": "standard"})
        else:
            # Regional endpoint: the global one redirects for buckets outside us-east-1,
            # which breaks browser uploads.
            endpoint_url = f"https://s3.{self.region}.amazonaws.com"
            config = Config(signature_version="s3v4", s3={"addressing_style": "virtual"}, retries={"mode": "standard"})
        return boto3.client("s3", region_name=self.region, endpoint_url=endpoint_url, config=config)

    def presign_put(self, key, content_type, size, expires):
        # ContentType and ContentLength become signed headers, so S3 rejects an upload
        # whose type or size differs from what we approved.
        return self.public_client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type, "ContentLength": size},
            ExpiresIn=expires,
        )

    def presign_get(self, key, expires):
        return self.public_client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires,
        )

    def head(self, key):
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def read_head(self, key, length):
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key, Range=f"bytes=0-{length - 1}")
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return response["Body"].read(length)

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def ping(self):
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except Exception:  # noqa: BLE001
            return False
