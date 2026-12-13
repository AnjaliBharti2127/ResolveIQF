# Sandbox runner: applies validated patches to throwaway copies of CollectionOps and runs pytest.
# Holds no ResolveIQ secrets other than its own RUNNER_TOKEN. Build from the repo root:
#   docker build -f deploy/runner.Dockerfile -t resolveiq-runner .
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# `unshare` (util-linux) is already in the base image; network namespaces are used only where the host allows them.
WORKDIR /app/sandbox
COPY sandbox/requirements.txt requirements.txt
RUN pip install -r requirements.txt
COPY sandbox /app/sandbox
RUN useradd --create-home --uid 10002 runner && chown -R runner /app
USER runner
EXPOSE 8100
CMD ["sh", "-c", "exec uvicorn sandbox_runner.service:app --host 0.0.0.0 --port ${PORT:-8100}"]
