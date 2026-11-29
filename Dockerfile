FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080 \
    BOT_HEALTH_HOST=0.0.0.0 \
    BOT_STATE_DIR=/var/data \
    BOT_REQUIRE_MOUNT=1 \
    BOT_STORE_SNAPSHOTS=0

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /var/data \
    && chown 10001:10001 /var/data

COPY main.py bot_state.py container_start.py catalog_parser.py curation_queue.py curation_worker.py curation_policy.py curation_publish.py link_review.py ./
EXPOSE 8080
HEALTHCHECK --start-period=30s --interval=30s --timeout=5s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3).close()"]
ENTRYPOINT ["python", "container_start.py"]
