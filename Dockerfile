# AI Fake Data Detection App - Team Phoenix: container image (API server + web app)
# Build:  docker compose build          Run:  docker compose up -d       (see docs/DEPLOYMENT.md)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/model_store/hf_cache \
    AIVD_HOST=0.0.0.0 \
    AIVD_PORT=8000

# system libraries: OpenCV (libgl, glib), audio files (libsndfile), video codecs (ffmpeg)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libglib2.0-0 libsndfile1 ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-deploy.txt ./
# CPU-only PyTorch keeps the image ~2 GB smaller; the headless OpenCV needs no display
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
    && sed 's/^opencv-python>=/opencv-python-headless>=/' requirements.txt > /tmp/req.txt \
    && pip install -r /tmp/req.txt -r requirements-deploy.txt

COPY . .
RUN chmod +x deploy/docker-entrypoint.sh \
    && mkdir -p data/raw/train data/raw/sample data/raw/test data/manifests models model_store outputs workspace server_data \
    && useradd --create-home --uid 1000 aivd && chown -R aivd:aivd /app
USER aivd

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/v1/health || exit 1
ENTRYPOINT ["deploy/docker-entrypoint.sh"]
