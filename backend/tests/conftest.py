"""Shared fixtures. Integration tests need Postgres at DATABASE_URL and skip when it is not reachable."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import Engine, text

os.environ.setdefault("LLM_PROVIDER", "fake")


def _engine_or_skip() -> Engine:
    from backend.db.engine import sync_engine

    engine = sync_engine()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as err:
        pytest.skip(f"Postgres not reachable: {type(err).__name__}")
    return engine


@pytest.fixture(scope="session")
def db_engine() -> Engine:
    """A migrated database seeded with the mock ERP (seed 7)."""
    from alembic import command
    from alembic.config import Config

    from backend.datagen.world import build_world
    from backend.db.seed import load, reset

    engine = _engine_or_skip()
    command.upgrade(Config("backend/db/alembic.ini"), "head")
    reset(engine)
    load(engine, build_world(7))
    return engine
