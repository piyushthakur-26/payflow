"""Alembic environment: migrates DATABASE_URL (local, CI or Neon)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from backend.app.settings import get_settings
from backend.db.engine import sqlalchemy_url
from backend.db.models import Base, is_ours


def run_migrations_online() -> None:
    engine = create_engine(sqlalchemy_url(get_settings().database_url), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=Base.metadata, compare_type=True, include_name=is_ours
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
