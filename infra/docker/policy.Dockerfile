# syntax=docker/dockerfile:1.7
# PayFlow policy & fraud service (A2A). A separate, smaller image: no LangGraph, no model SDKs, no database driver.
#   docker build -f infra/docker/policy.Dockerfile -t payflow-policy .

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group policy --no-install-project

FROM python:3.12-slim AS runtime
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8001
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin payflow
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# The checks share the rules, config, settings and tracing code with the API.
COPY backend ./backend
COPY policy_agent ./policy_agent
USER payflow
EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=4s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8001')}/.well-known/agent-card.json\", timeout=3)"]
# Proxy headers off for the same reason as the API: with every proxy trusted the client could set its own address.
CMD ["sh", "-c", "exec uvicorn policy_agent.server:app --host 0.0.0.0 --port \"$PORT\" --no-proxy-headers"]
