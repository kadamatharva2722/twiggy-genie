# Backend + /mcp Dockerfile for Render (single service)
# Phase 6 will convert this to a multi-stage Node + Python build when the React UI is added.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app/backend

# Install pinned runtime-only backend dependencies (no motor; tests are in requirements-dev.txt)
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# Copy backend code, scripts, read-only dataset, and pre-built SPA static bundle
COPY backend/app /app/backend/app
COPY backend/scripts /app/backend/scripts
COPY backend/data /app/backend/data
COPY backend/static /app/backend/static

# Run as non-root user
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

# Render injects PORT at runtime; default to 8000 for local Docker runs.
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
