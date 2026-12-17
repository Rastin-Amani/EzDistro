# Svelte 5 + shadcn-svelte front end, built to app/static/ui (served by the Python app)
FROM node:24-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Use a lightweight Python image
FROM python:3.12-slim

WORKDIR /code

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY --from=frontend /build/app/static/ui ./app/static/ui
COPY docs ./docs
COPY docker-entrypoint.sh .

ENV PYTHONUNBUFFERED=1

# Web + a pool of worker processes in one container (Dokploy "Dockerfile" deploy).
# Scale the pool with the WORKERS env var (default 4) — no rebuild, no replica.
CMD ["sh", "docker-entrypoint.sh"]

# Worker only (override CMD): docker run --rm ezdistro python -m app.workers.worker
