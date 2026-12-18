"""Shared fixtures. Integration tests need Postgres at DATABASE_URL and skip when it is not reachable."""

from __future__ import annotations

import os
from collections.abc import Iterator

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


@pytest.fixture
def clean_db(db_engine: Engine) -> Iterator[Engine]:
    """For tests that write runs, postings or bank approvals: put the seeded ERP back afterwards."""
    from backend.datagen.world import build_world
    from backend.db.seed import load, reset

    yield db_engine
    reset(db_engine)
    load(db_engine, build_world(7))
