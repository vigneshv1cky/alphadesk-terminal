# AlphaDesk — the whole terminal in one container.
#
# The frontend is NOT built here: the shipped bundle is committed under
# alphadesk/app/static (deliberately — one process serves API and SPA), so
# the image is a Python runtime plus the package. Built for Cloud Run and
# friends: binds the injected PORT, everything else configured by env.
#
# On a platform with an ephemeral filesystem, set ALPHADESK_DATABASE_URL to
# a Postgres connection string — without it the store writes SQLite into the
# container's disk and history dies with each revision.

FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
# SLIM IMAGE BY DEFAULT (2026-12-13): semantic search now uses remote
# embeddings (Qwen3 Embedding 8B via ALPHADESK_AI_API_KEY) when configured,
# so bundling CPU PyTorch (~700 MB), transformers (~300 MB) and the 1.2 GB
# local Qwen3-Embedding-0.6B weights is opt-in via:
#   docker build --build-arg LOCAL_EMBEDDINGS=1 .
ARG LOCAL_EMBEDDINGS=0
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$LOCAL_EMBEDDINGS" = "1" ]; then \
      pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
      && pip install --no-cache-dir "sentence-transformers>=3" "transformers>=4.51" \
      && HF_HOME=/app/hf python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('Qwen/Qwen3-Embedding-0.6B', device='cpu')"; \
    fi
ENV HF_HOME=/app/hf \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

COPY alphadesk/ alphadesk/

ENV PYTHONUNBUFFERED=1 \
    DASHBOARD_HOST=0.0.0.0

# Cloud Run injects PORT; anywhere else falls back to 8000.
CMD ["sh", "-c", "DASHBOARD_PORT=${PORT:-8000} exec python -m alphadesk.main dashboard"]
