"""Run the MCP ERP server on its own: `python -m backend.mcp_erp --port 8002`."""

from __future__ import annotations

import argparse

import uvicorn

from backend.app.settings import get_settings
from backend.mcp_erp.http import build_http_app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()
    app = build_http_app(get_settings().mcp_auth_token, host=args.host)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
