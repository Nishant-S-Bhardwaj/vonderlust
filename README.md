# Vonderlust: microservices edition

Travellers post photos and videos; the files go straight into your existing S3
bucket. Services talk to each other through **RabbitMQ**, and **Redis** handles
caching and rate limiting.

See [REVIEW.md](REVIEW.md) for what was wrong in the original app and how each
issue was handled.

## Architecture

```
                       Browser
                          │  one origin (Envoy Gateway in Kubernetes)
        ┌─────────────────┼──────────────────────┬───────────────────────┐
        │ /               │ /api/*               │ /api/media/*          │ PUT (presigned)
        ▼                 ▼                      ▼                       ▼
   ┌──────────┐    ┌──────────────┐       ┌───────────────┐       ┌─────────────┐
   │ frontend │    │ post-service │       │ media-service │──────▶│  S3 bucket  │
   │ (Django) │    │   (Flask)    │       │   (Flask)     │ HEAD  │ (existing)  │
   └──────────┘    └──────┬───────┘       └──────┬────────┘       └──────▲──────┘
                          │ Postgres: posts      │ Postgres: media       │ ranged GET
                          │ Redis: feed cache    │ Redis: URL cache      │ (file signature)
                          │                      │ media.uploaded        │
                          │               ┌──────▼───────────────────────────┐
                          │               │   RabbitMQ  (vonderlust.events)  │
                          │               └──────┬───────────────▲───────────┘
                   ┌──────▼────────┐  media.ready│/rejected      │ media.uploaded
                   │ post-consumer │◀────────────┘        ┌──────┴───────┐
                   └───────────────┘                      │ media-worker │
                                                          └──────────────┘
```

| Service | Image | What it does |
|---|---|---|
| `frontend` | `services/frontend` | Django page + static JS/CSS (served by WhiteNoise). |
| `post-service` | `services/post-service` | Feed, posts, search and likes. Owns the `posts` database. |
| `post-consumer` | same image | Consumes `media.ready` / `media.rejected`; publishes or fails posts. |
| `media-service` | `services/media-service` | Issues presigned S3 uploads, confirms them, redirects to media. Owns the `media` database. |
| `media-worker` | same image | Consumes `media.uploaded`, checks the real file signature in S3, emits `media.ready` / `media.rejected`. |

Each service has its own database (database-per-service). Services never call
each other over HTTP; they communicate through events.

### Posting a photo or video

1. `POST /api/media/uploads {contentType, size}` → presigned **PUT** URL. The
   content type and size are part of the signature, so S3 rejects anything else.
2. The browser uploads **directly to S3** (with a progress bar). Nothing large
   passes through the services.
3. `POST /api/media/{id}/complete` → media-service checks the object exists with
   the right size and publishes **`media.uploaded`**.
4. media-worker reads the first 64 bytes from S3 and checks the file signature
   (JPEG/PNG/GIF/WebP/MP4/MOV/WebM). It publishes **`media.ready`**; a disguised
   file is deleted and gets **`media.rejected`**.
5. `POST /api/posts {username, caption, location, mediaIds}` → the post is
   `processing`. post-consumer marks it `published` when all its media is ready
   (or `failed` if any was rejected). The browser polls `GET /api/posts/{id}`.

Events can arrive before the post exists; post-service keeps a small
`media_status` table so none are lost, and status only moves forward.
Media is shown through `GET /api/media/{id}/content`, a 302 redirect to a
presigned GET URL (cached in Redis), or to your CDN if `MEDIA_PUBLIC_BASE_URL` is set.

Limits (configurable): photos ≤ 15 MB, videos ≤ 200 MB, 10 files per post.

### RabbitMQ

* One durable topic exchange: `vonderlust.events`.
* Routing keys: `media.uploaded`, `media.ready`, `media.rejected`, `post.created`, `post.published`.
* Each consumer has a **quorum** queue, a `.retry` queue (10 s delay, up to 5
  attempts) and a `.dlq` for messages that keep failing. Publisher confirms and
  persistent messages are on. Handlers are idempotent, so redelivery is safe.
* `post.created` / `post.published` have no consumers yet; they are there for
  notifications or search indexing later.

### Redis

* post-service: feed pages (30 s), search results (60 s), single posts (30 s),
  stories (5 min). Publishing a post bumps a version key, which invalidates every
  feed and search page at once. Like counts on feed pages can be up to 30 s old;
  the like response and single-post view are exact.
* media-service: presigned download URLs (expire 10 min before the signature).
* Both: per-IP fixed-window rate limits on uploads, post creation and likes.
* If Redis is down, services keep working without the cache and rate limits.

## Container images

The Kubernetes workloads use three service images, each built from its own
Dockerfile:

* `services/frontend/Dockerfile` — Django frontend.
* `services/post-service/Dockerfile` — post API and post consumer.
* `services/media-service/Dockerfile` — media API and media worker.

The consumer and worker Deployments reuse their service image with a different
command; separate duplicate images are not needed. Build from the repository
root as shown in the Kubernetes deployment section below.

## Kubernetes prerequisites

* A Kubernetes cluster with the Gateway API controller and the configured
  `Gateway` available.
* An existing S3 bucket. Set its browser origin in
  `deploy/s3/bucket-cors.json` and apply the CORS configuration. Grant the
  media service account least-privilege access using the provided policy and
  IRSA/Pod Identity; do not put AWS credentials in the image.
* Configure the Helm chart with the bucket name, region, database, Redis and
  RabbitMQ connection settings. Production should use managed dependencies.

## Tests

```bash
python3 -m pip install -r requirements-dev.txt
(cd services/post-service && python3 -m unittest discover -s tests)
(cd services/media-service && python3 -m unittest discover -s tests)
```

The unit tests use SQLite, fakeredis and moto (mock S3).

## Deploy to Kubernetes (Helm)

Build and push the three images (build context is the repo root):

```bash
TAG=$(git rev-parse --short HEAD)
REG=123456789012.dkr.ecr.ap-south-1.amazonaws.com
for svc in frontend post-service media-service; do
  docker build -f services/$svc/Dockerfile -t $REG/vonderlust-$svc:$TAG .
  docker push $REG/vonderlust-$svc:$TAG
done
```

**Production** (managed Postgres, RabbitMQ and Redis; AWS access through IRSA):

```bash
kubectl create secret generic vonderlust-prod \
  --from-literal=DJANGO_SECRET_KEY="$(openssl rand -hex 32)" \
  --from-literal=POSTS_DATABASE_URL='postgresql://posts:...@posts-db.xxxx.rds.amazonaws.com:5432/posts' \
  --from-literal=MEDIA_DATABASE_URL='postgresql://media:...@media-db.xxxx.rds.amazonaws.com:5432/media' \
  --from-literal=RABBITMQ_URL='amqps://vonderlust:...@b-xxxx.mq.ap-south-1.amazonaws.com:5671/%2F' \
  --from-literal=REDIS_URL='rediss://:...@master.xxxx.cache.amazonaws.com:6379/0'

helm upgrade --install vonderlust deploy/helm/vonderlust \
  --set image.registry=$REG --set image.tag=$TAG \
  --set secrets.existingSecret=vonderlust-prod \
  --set media.s3Bucket=your-existing-bucket --set media.awsRegion=ap-south-1 \
  --set serviceAccount.annotations."eks\.amazonaws\.com/role-arn"=arn:aws:iam::123456789012:role/vonderlust-media \
  --set gateway.name=your-envoy-gateway --set gateway.namespace=envoy-gateway-system \
  --set gateway.hostname=vonderlust.example.com \
  --set postService.autoscaling.enabled=true --set mediaService.autoscaling.enabled=true
```

**Dev/staging** (bundled single-replica Postgres, Redis and RabbitMQ):

```bash
helm upgrade --install vonderlust deploy/helm/vonderlust \
  --set image.registry=$REG --set image.tag=$TAG \
  --set media.s3Bucket=your-existing-bucket --set media.awsRegion=ap-south-1 \
  --set secrets.djangoSecretKey=$(openssl rand -hex 32) \
  --set secrets.awsAccessKeyId=... --set secrets.awsSecretAccessKey=... \
  --set postgresql.enabled=true --set postgresql.adminPassword=$(openssl rand -hex 16) \
  --set postgresql.postsPassword=$(openssl rand -hex 16) --set postgresql.mediaPassword=$(openssl rand -hex 16) \
  --set redis.enabled=true --set redis.password=$(openssl rand -hex 16) \
  --set rabbitmq.enabled=true --set rabbitmq.password=$(openssl rand -hex 16) \
  --set gateway.name=your-envoy-gateway --set gateway.hostname=vonderlust.dev.example.com
```

What the chart creates: 5 Deployments (frontend, post-service, post-consumer,
media-service, media-worker), ClusterIP Services, an Envoy Gateway `HTTPRoute`
(`/api/media` → media-service, `/api` → post-service, `/` → frontend), per-service
ConfigMaps, a Secret, a ServiceAccount for IRSA, PodDisruptionBudgets and optional
HPAs. An init container in each backend pod creates tables (protected by a
PostgreSQL advisory lock). Pods run as non-root with a read-only root filesystem
and roll automatically when config changes.

If a load balancer sits in front of Envoy, set `trustedProxyHops=2` so rate
limits use the real client IP.

## Product scope

This release focuses on public posts, photo/video sharing, search, likes and saved
posts. It does not include guide sales or payment processing. Posting and liking
are anonymous and rate-limited by client IP; assess that exposure before opening
the app to unrestricted public traffic.
