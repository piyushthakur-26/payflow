"""Database engines and sessions.

Async engine for the API and the graph (psycopg 3), a separate read-only engine for the ERP read tools, and a sync
engine for migrations, seeding and scripts.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from backend.app.settings import get_settings


def sqlalchemy_url(dsn: str) -> str:
    """postgresql://... -> postgresql+psycopg://... (psycopg 3 driver, sync and async)."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if dsn.startswith(prefix):
            return "postgresql+psycopg://" + dsn[len(prefix) :]
    return dsn


@lru_cache
def async_engine() -> AsyncEngine:
    return create_async_engine(sqlalchemy_url(get_settings().database_url), pool_pre_ping=True, pool_size=5)


@lru_cache
def readonly_engine() -> AsyncEngine:
    return create_async_engine(
        sqlalchemy_url(get_settings().database_url_readonly), pool_pre_ping=True, pool_size=3
    )


@lru_cache
def sync_engine() -> Engine:
    return create_engine(sqlalchemy_url(get_settings().database_url), pool_pre_ping=True)


@lru_cache
def _sessions() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(async_engine(), expire_on_commit=False)


@lru_cache
def _readonly_sessions() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(readonly_engine(), expire_on_commit=False)


@asynccontextmanager
async def session() -> AsyncIterator[AsyncSession]:
    async with _sessions()() as s:
        yield s


@asynccontextmanager
async def readonly_session() -> AsyncIterator[AsyncSession]:
    async with _readonly_sessions()() as s:
        yield s
