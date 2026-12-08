# Vonderlust

A travel social app with a Django frontend, Flask post API, PostgreSQL storage,
and optional Redis caching and rate limiting. Posts are text-only; photo/video
uploads and S3 integration are not part of this release.

## Architecture

```text
Browser -- / ------> Django frontend
        -- /api/* -> Flask post-service --> PostgreSQL
                                       \--> Redis (optional)
```

The post service handles post creation, feeds, search, and likes. New posts are
published immediately. Existing S3 objects or media tables, if any, are not
read, deleted, or migrated by this code.

## Tests

From the `vonderlust` directory:

```bash
python3 -m pip install -r code/requirements-dev.txt
(cd code/backend/post-service && python3 -m unittest discover -s tests)
```

Tests use SQLite and fakeredis; they do not require AWS.

## Build images

Run from the `vonderlust` directory:

```bash
docker build -f code/frontend/Dockerfile -t vonderlust-frontend:dev code
docker build -f code/backend/post-service/Dockerfile -t vonderlust-post-service:dev code
```

CI publishes these two images. The Helm chart is in
[`../deploy/helm/vonderlust`](../deploy/helm/vonderlust). Terraform provisions
the AWS network, ALB, K3s node, and RDS infrastructure but does not deploy the
application. See [`infra/terraform/README.md`](infra/terraform/README.md).

## Product scope

This release supports text posts, search, likes, and saved posts. Posting and
liking are anonymous and rate-limited by client IP. Guide sales, payments, and
photo/video sharing are not included.
