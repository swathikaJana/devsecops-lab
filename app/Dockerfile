# SECURE Dockerfile
# 1. Small, current, pinned base image (fewer OS packages = fewer CVEs)
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# 2. Install deps first (layer caching), no pip cache left in the image
COPY requirements-secure.txt .
RUN pip install --no-cache-dir -r requirements-secure.txt

COPY app_secure.py .

# 3. Non-root user
RUN useradd --uid 10001 --no-create-home appuser
USER 10001

# 4. Health check so the orchestrator can detect a broken container
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/hello')" || exit 1

EXPOSE 5000
# 5. Production server, no debug mode; secrets injected at runtime, never baked in
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "app_secure:app"]
