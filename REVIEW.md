# Current app scope

Vonderlust is a text-post social app. The Django frontend and Flask post-service
run independently; PostgreSQL stores posts and Redis is optional for caching
and rate limiting.

Photo/video uploads, presigned URLs, media workers, RabbitMQ lifecycle events,
and S3 permissions have been removed. The app does not create, access, or
delete S3 objects. Existing media data is left untouched.

See [`README.md`](README.md) for build and test commands and
[`infra/terraform/README.md`](infra/terraform/README.md) for infrastructure details.
