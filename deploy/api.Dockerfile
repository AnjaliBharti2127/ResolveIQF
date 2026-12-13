# ResolveIQ API + agent + job worker. Build from the repo root:
#   docker build -f deploy/api.Dockerfile -t resolveiq-api .
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
# The API reads the sample app (logs, read-only DB, source) and stored eval results relative to the repo root.
COPY backend backend
COPY sandbox sandbox
COPY evals evals
# The CollectionOps database is generated, not committed: build it into the image (deterministic).
RUN cd backend && python -c "from scripts.seed import ensure_sandbox_data; ensure_sandbox_data()"
RUN useradd --create-home --uid 10001 app && chown -R app /app
USER app
WORKDIR /app/backend
EXPOSE 8000
# Migrations are idempotent; seeding only creates missing demo data.
CMD ["sh", "-c", "python -m scripts.migrate && python -m scripts.seed && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
