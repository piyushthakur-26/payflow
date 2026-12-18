"""Sub-graphs under the Postgres checkpointer: they must share the coordinator's checkpointer, not bring their own,
or the saved state of a run would be split and could not be resumed.
"""

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from backend.agents.coordinator import build_graph, run_config
from backend.app.settings import get_settings
from backend.tests.helpers import make_context, run_spec, spec

pytestmark = pytest.mark.integration


async def test_full_run_is_checkpointed_in_postgres(db_engine) -> None:
    async with AsyncPostgresSaver.from_conn_string(get_settings().database_url) as saver:
        await saver.setup()
        graph = build_graph(saver)
        ctx = make_context()
        out = await run_spec(spec("price_over_tolerance"), ctx, graph=graph)
        saved = await graph.aget_state(run_config(out["run_id"], ctx))
        assert saved.values["decision"] == out["decision"]
        assert [s["node"] for s in saved.values["steps"]] == [s["node"] for s in out["steps"]]
        assert "PRICE_OVER_TOLERANCE" in saved.values["decision"]["reason_codes"]
        history = [c async for c in graph.aget_state_history(run_config(out["run_id"], ctx))]
        assert len(history) >= 6
