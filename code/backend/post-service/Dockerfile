# Build from the repository root:
#   docker build -f code/backend/post-service/Dockerfile -t vonderlust-post-service code
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    GUNICORN_CMD_ARGS="--bind 0.0.0.0:5001 --workers 2 --threads 4 --worker-tmp-dir /dev/shm --access-logfile - --timeout 30"

WORKDIR /app

COPY shared/common /tmp/common
COPY backend/post-service/requirements.txt .
RUN pip install /tmp/common -r requirements.txt && rm -rf /tmp/common

COPY backend/post-service/post_service ./post_service

RUN useradd --create-home --uid 10001 appuser
USER 10001

EXPOSE 5001

HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:5001/healthz', timeout=2)"

# The same image runs the API (default) and the event consumer:
#   python -m post_service.consumer
# Create tables first with: python -m post_service.db migrate
CMD ["gunicorn", "post_service.wsgi:app"]
