import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend.app.settings import get_settings
from backend.datagen.world import build_world
from backend.db.engine import sqlalchemy_url
from backend.db.models import Base, is_ours

pytestmark = pytest.mark.integration


def test_seed_matches_the_generated_world(db_engine) -> None:
    world = build_world(7)
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM vendors")).scalar() == len(world.vendors)
        assert conn.execute(text("SELECT count(*) FROM purchase_orders")).scalar() == len(
            world.purchase_orders
        )
        assert conn.execute(text("SELECT count(*) FROM ap_invoices")).scalar() == len(world.ledger)


def test_models_match_the_migrations(db_engine) -> None:
    with db_engine.connect() as conn:
        diffs = compare_metadata(
            MigrationContext.configure(conn, opts={"include_name": is_ours}), Base.metadata
        )
    assert diffs == []


def test_reader_role_cannot_write(db_engine) -> None:
    reader = create_engine(sqlalchemy_url(get_settings().database_url_readonly))
    with reader.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM po_lines")).scalar() > 0
        with pytest.raises(DBAPIError, match="read-only"):
            conn.execute(text("UPDATE vendors SET active = false"))


def test_audit_log_is_append_only(db_engine) -> None:
    with db_engine.begin() as conn:
        conn.execute(text("INSERT INTO audit_log (actor, event, payload) VALUES ('test', 'probe', '{}')"))
    for statement in ("UPDATE audit_log SET event = 'x'", "DELETE FROM audit_log"):
        with pytest.raises(DBAPIError, match="append-only"), db_engine.begin() as conn:
            conn.execute(text(statement))
