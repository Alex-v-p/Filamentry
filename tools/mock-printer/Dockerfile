# Build context: the repository root.
FROM python:3.14.11-slim-trixie
WORKDIR /app
COPY docs/handover/mock docs/handover/mock
COPY docs/handover/fixtures docs/handover/fixtures
COPY tools/mock-printer/server.py ./serve_replay.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534:65534
CMD ["python", "serve_replay.py"]
