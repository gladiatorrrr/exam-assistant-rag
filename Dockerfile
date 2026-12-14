# One image with the API + the built React app.
# Build:  docker compose build app      Run: docker compose up -d
#
# Multi-stage build: stage 1 uses Node to BUILD the React app; stage 2 is a small
# Python image that only receives the built files (no Node, no node_modules).

# ---------- stage 1: build the frontend ----------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci                                   # exact versions from the lockfile
COPY frontend/ ./
RUN npm run build                            # -> /web/dist

# ---------- stage 2: the Python API ----------
FROM python:3.14-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ src/
COPY sql/ sql/
COPY data/syllabus/ data/syllabus/
# Download the embedding + reranker models INTO the image, so the container starts
# ready instead of downloading ~200 MB on the first request.
RUN python -c "import sys; sys.path.insert(0, 'src'); \
from db import embedder; from retrieval import reranker; embedder(); reranker()"
COPY --from=web /web/dist frontend/dist
# Run as a normal user, not root: if the app is ever exploited, the attacker has less power.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["uvicorn", "api:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
