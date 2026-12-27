# Worker image. Build from the repository root:
#   docker build -f apps/worker/Dockerfile -t knowserve-worker .
# Keep the uv version equal in both Dockerfiles and the CI workflow.
FROM python:3.11.18-slim-trixie AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1
WORKDIR /app

# Dependencies first, from the manifests and the lock only, so that a source change reuses this layer.
COPY pyproject.toml uv.lock ./
COPY packages/backend_core/pyproject.toml packages/backend_core/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN uv sync --frozen --no-dev --no-install-workspace --package knowserve-worker

# Then the source: only the workspace packages themselves are built and installed here.
COPY packages/backend_core packages/backend_core
COPY apps/worker apps/worker
RUN mkdir -p apps/api/src/knowserve_api \
    && uv sync --frozen --no-dev --package knowserve-worker

FROM python:3.11.18-slim-trixie
RUN useradd --system --uid 10001 --create-home worker
WORKDIR /app
COPY --from=builder --chown=worker:worker /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8001
USER worker
EXPOSE 8001
CMD ["sh", "-c", "exec uvicorn knowserve_worker.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8001}"]
