# syntax=docker/dockerfile:1.7
# PayFlow API: FastAPI + the LangGraph agents. Build from the repository root:
#   docker build -f infra/docker/api.Dockerfile -t payflow-api .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group serve --no-install-project

FROM python:3.12-slim AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin payflow
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY backend ./backend
# The in-process policy fallback and the A2A contract live here; the eval report feeds GET /evals/latest.
COPY policy_agent ./policy_agent
COPY evals/__init__.py evals/report.py ./evals/
COPY evals/results ./evals/results
# Ground-truth labels: the offline fake model (LLM_PROVIDER=fake, the keyless local stack) answers from them.
COPY evals/datasets/labels.jsonl ./evals/datasets/labels.jsonl
# Local uploads land here when no GCS bucket is configured (docker compose); Cloud Run uses GCS.
RUN mkdir -p /app/uploads && chown payflow:payflow /app/uploads
USER payflow
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/health\", timeout=3)"]
CMD ["python", "-m", "backend.app"]
