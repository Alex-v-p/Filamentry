# Build context: the repository root.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.14.11-slim-trixie AS base
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app/services/api

# A non-root user owns the data folders, so fresh named volumes inherit that ownership.
RUN useradd --uid 10001 --create-home filamentry \
    && install -d -o filamentry -g filamentry /data/originals /data/derived /data/cache /data/pictures /data/watched

COPY services/api/pyproject.toml services/api/uv.lock ./

FROM base AS production-dependencies
RUN uv sync --locked --no-dev --no-install-project

FROM base AS development
RUN uv sync --locked --no-install-project
COPY docs/handover /app/docs/handover
COPY apps/web/src/app/shared/prints/result-form/weighing-requests.json /app/apps/web/src/app/shared/prints/result-form/
COPY services/api ./
RUN uv sync --locked
CMD ["uvicorn", "filamentry.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src"]

FROM base AS production
COPY --from=production-dependencies /opt/venv /opt/venv
COPY services/api ./
RUN uv sync --locked --no-dev --no-editable
USER filamentry
EXPOSE 8000
# Only the web proxy can reach this port, and it replaces X-Forwarded-For sent by clients.
CMD ["uvicorn", "filamentry.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "10"]
