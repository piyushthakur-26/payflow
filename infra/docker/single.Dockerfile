# syntax=docker/dockerfile:1.7
# The API and the policy service in one container, for hosts whose free tier covers one always-on service
# (the live demo on Render). They stay two processes and still talk A2A over HTTP with the bearer token, on
# loopback. docker compose and Cloud Run run them as separate containers (api.Dockerfile, policy.Dockerfile).
#   docker build -f infra/docker/single.Dockerfile -t payflow-single .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group serve --group policy --no-install-project

FROM python:3.12-slim AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000 \
    POLICY_PORT=8001 POLICY_AGENT_URL=http://127.0.0.1:8001 FILE_STORAGE=postgres
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin payflow
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY backend ./backend
COPY policy_agent ./policy_agent
COPY evals/__init__.py evals/report.py ./evals/
COPY evals/results ./evals/results
COPY evals/datasets/labels.jsonl ./evals/datasets/labels.jsonl
COPY infra/docker/start-single.sh /usr/local/bin/start-single
USER payflow
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/ping\", timeout=3)"]
CMD ["start-single"]
