"""One version number: the API reports it, and the Python and web packages carry the same one."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from backend.app.main import VERSION

ROOT = Path(__file__).resolve().parents[3]


def test_api_python_and_web_versions_agree() -> None:
    python = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    web = json.loads((ROOT / "frontend" / "package.json").read_text())["version"]
    assert VERSION == python == web
