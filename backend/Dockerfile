# Build context: repository root (see docker-compose.yml).
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN groupadd --system citemind && useradd --system --gid citemind --home /app citemind
COPY README.md /README.md
COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/citemind /app/citemind
COPY backend/migrations /app/migrations
COPY backend/alembic.ini /app/alembic.ini
COPY backend/demo_site /app/demo_site
# Editable install keeps alembic.ini, migrations and the demo site next to the package.
RUN pip install -e . && chown -R citemind:citemind /app
USER citemind
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --retries=5 CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)" || exit 1
CMD ["uvicorn", "citemind.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
