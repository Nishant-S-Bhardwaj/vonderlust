# Build from the repository root:
#   docker build -f code/frontend/Dockerfile -t vonderlust-frontend code
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 \
    GUNICORN_CMD_ARGS="--bind 0.0.0.0:8000 --workers 2 --worker-tmp-dir /dev/shm --access-logfile -"

WORKDIR /app

COPY frontend/requirements.txt .
RUN pip install -r requirements.txt

COPY frontend/manage.py ./
COPY frontend/vonderlust ./vonderlust
COPY frontend/templates ./templates
COPY frontend/static ./static

# Hash and compress static files so WhiteNoise can serve them with long cache headers.
RUN python manage.py collectstatic --noinput

RUN useradd --create-home --uid 10001 appuser
USER 10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "from urllib.request import Request, urlopen; urlopen(Request('http://127.0.0.1:8000/healthz', headers={'Host': 'localhost'}), timeout=2)"

CMD ["gunicorn", "vonderlust.wsgi:application"]
