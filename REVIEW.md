# Review of the original app

This is what I found when reviewing the original Django + Flask app and its
Docker/Helm deployment. Each item says how the new version deals with it.

## High severity

| # | Area | Issue | Fix in this version |
|---|------|-------|---------------------|
| 1 | Frontend container | `DJANGO_DEBUG=false` + gunicorn: Django does **not** serve `/static/`. In Docker and Kubernetes `/static/app.js` and `/static/styles.css` return **404**, so the page loads unstyled and does nothing. (Reproduced: `GET /static/app.js -> 404`.) | WhiteNoise serves static files; `collectstatic` runs in the image build. |
| 2 | API state | Posts and likes are Python lists in memory. They reset on every restart, differ per gunicorn worker and per replica (`replicaCount > 1` gives random like counts), and `likes += 1` is not concurrency-safe. | PostgreSQL per service; likes use an atomic `UPDATE ... SET likes = likes + 1`. |
| 3 | Paid guides | The original app exposed guide details without payment. | Guide sales and the `/unlock` flow have been removed from this social-app release. |
| 4 | Uploads | `POST /api/media` is anonymous and unlimited, and `CORS(app)` allows every origin. Anyone could fill the S3 bucket. | Redis rate limits per client IP on uploads and post creation. CORS limited to configured origins. Posting remains anonymous in this release. |
| 5 | Uploads | The file type comes from the client's `Content-Type` header only; any file can be stored as `image/png`. | The media worker reads the first bytes of each object from S3 and checks the real file signature. Mismatches are deleted and rejected. |
| 6 | Uploads | Files stream through the API's single sync gunicorn worker, which blocks every other request during an upload. 10 MB cap, images only, never linked to a post, no UI. | Browser uploads directly to S3 with a presigned PUT (size and type are part of the signature). Photos up to 15 MB, videos up to 200 MB (configurable). Upload UI added. |

## Medium severity

| # | Area | Issue | Fix |
|---|------|-------|-----|
| 7 | Frontend | `?w=900&h=900&fit=crop` is appended to every image URL. That breaks any non-Unsplash URL, including presigned S3 URLs (the signature becomes invalid). | Size parameters live in the stored seed URLs; app URLs are used unchanged. |
| 8 | Frontend | The like button toggles ♡/♥ but always calls "like", so clicking repeatedly keeps adding likes. | Like and unlike (`DELETE`) endpoints; liked state kept per browser. |
| 9 | Frontend | "Saved" view never shows saved posts. `renderExplore` writes the profile grid and `renderProfile` immediately overwrites it. | Saved view works (kept in the browser); profile shows the current user's posts. |
| 10 | Frontend | The original guide modal exposed a free "Unlock" flow. | Guide modal and unlock actions were removed. |
| 11 | Frontend | Search fires on every keystroke with no debounce; a slow earlier response can overwrite a newer one. | 250 ms debounce and stale-response guard. |
| 12 | Frontend | Image `src` and `mapUrl` are inserted without checking the scheme. Harmless with seed data, an XSS (`javascript:` URL) risk once users supply content. | URLs are checked to be `http(s)` or same-origin before rendering. |
| 13 | Frontend | API base URL is guessed from whether the port is `8000`. | All traffic goes through one gateway origin (`/api`), configurable with `API_BASE_URL`. |
| 14 | Backend | A new boto3 client is built per request. With no endpoint set, presigned URLs use the global `s3.amazonaws.com` host, which redirects for buckets outside `us-east-1` and breaks browser uploads. | One client per process, using the regional endpoint. |

## Deployment

| # | Issue | Fix |
|---|-------|-----|
| 15 | Helm has no `S3_PUBLIC_ENDPOINT_URL`, and the frontend receives the API's AWS config from the shared ConfigMap. | Per-service config; frontend gets only what it needs. |
| 16 | ConfigMap/Secret changes do not restart pods (no checksum annotations). | Checksum annotations on every Deployment. |
| 17 | Images use `latest` with `IfNotPresent`, so nodes keep running stale images. | Tag defaults to the chart `appVersion`; set `image.tag` per release. |
| 18 | No resource requests/limits, no read-only root filesystem. | Requests/limits set, `readOnlyRootFilesystem: true` with an `emptyDir` for `/tmp`. |
| 19 | One sync gunicorn worker per container. | Workers/threads configurable (`GUNICORN_WORKERS`, `GUNICORN_THREADS`). |
| 20 | Compose: `adobe/s3mock:latest` unpinned; the browser talks to two origins (8000 and 5001). | Pinned images; nginx gateway on one origin (`:8080`), like the Envoy route in Kubernetes. |
| 21 | Unused SQLite database in Django settings; `__pycache__` (CPython 3.14) folders shipped in the zip. | Removed. |
