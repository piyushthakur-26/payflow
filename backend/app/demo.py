"""Daily demo reset: `python -m backend.app.demo`, run nightly by GitHub Actions (or a Cloud Run job).

Empties everything visitors did (runs, approvals, postings, checkpoints, usage, uploads) and restores the mock ERP, including
any bank account a visitor approved. Then it processes each demo sample once, so the first visitor of the day sees a
dashboard and an approval inbox with something in them. Samples replay recorded model answers when recordings exist,
so the warm-up costs nothing; otherwise it makes one extraction per sample.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from backend.app.logs import configure_logging
from backend.app.runs import RunService
from backend.app.samples import load_samples
from backend.app.settings import Settings, get_settings
from backend.app.wiring import services
from backend.datagen.world import build_world
from backend.db.engine import sync_engine
from backend.db.seed import load, reset
from backend.tracing import get_tracer

log = logging.getLogger("payflow.demo")


def reset_data(seed: int = 7) -> dict[str, int]:
    engine = sync_engine()
    reset(engine)
    return load(engine, build_world(seed))


async def warm(settings: Settings) -> dict[str, str | None]:
    """Process every sample once; returns sample id -> decision."""
    out: dict[str, str | None] = {}
    async with services(settings) as svc:
        runs = RunService(svc)
        for sample in load_samples().values():
            state = await runs.create_sample(sample.id)
            result = await runs.run(state)
            out[sample.id] = (result.get("decision") or {}).get("decision")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-warm", action="store_true", help="only reset; do not process the samples")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    counts = reset_data()
    log.info("demo data reset", extra={"rows": counts})
    if not args.no_warm:
        decisions = asyncio.run(warm(settings))
        log.info("samples processed", extra={"decisions": decisions})
        expected = {s.id: s.expected_decision for s in load_samples().values()}
        if decisions != expected:
            # the demo still works, but a sample no longer shows what its card promises
            log.warning("sample decisions differ from the expected ones", extra={"expected": expected})
    get_tracer().flush()


if __name__ == "__main__":
    main()
