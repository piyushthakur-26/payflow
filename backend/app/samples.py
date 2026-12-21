"""Demo sample invoices (`backend/samples/`): six scenarios a visitor can run with one click.

Samples behave like uploads with two differences, both so every visitor sees the same outcome:
- they are never posted to the ledger or counted as in flight, so the clean sample does not become a duplicate of
  the previous visitor's clean sample;
- model calls are answered from recordings (`backend/samples/recordings/`) when one exists, so samples cost nothing
  and keep working after the daily model budget is spent. Anything not recorded goes to the live model.

    python -m backend.app.samples --record   # refresh the recordings (live model, or the local eval cache)
"""

from __future__ import annotations

import argparse
import asyncio
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from backend.app.settings import get_settings
from backend.llm.base import LLMError, LLMProvider, LLMResponse, RenderedPrompt
from backend.llm.cache import CachingLLM, ReplayLLM
from backend.llm.factory import build_llm


class Sample(BaseModel):
    id: str
    title: str
    description: str
    file: str
    invoice_id: str
    expected_decision: str


@lru_cache
def load_samples(root: Path | None = None) -> dict[str, Sample]:
    root = root or get_settings().samples_dir
    manifest = json.loads((root / "samples.json").read_text(encoding="utf-8"))
    return {s["id"]: Sample.model_validate(s) for s in manifest}


def sample_bytes(sample: Sample, root: Path | None = None) -> bytes:
    return ((root or get_settings().samples_dir) / sample.file).read_bytes()


def samples_recorded(root: Path | None = None) -> bool:
    """Whether recorded model answers exist for the samples (`--record`), so running one costs nothing."""
    recordings = (root or get_settings().samples_dir) / "recordings"
    return recordings.is_dir() and any(recordings.iterdir())


class RecordedFirstLLM:
    """Recordings first, the live chain for anything not recorded."""

    def __init__(self, recordings: Path, live: LLMProvider) -> None:
        self.replay = ReplayLLM(recordings)
        self.live = live
        self.name = live.name

    @property
    def model(self) -> str:
        return self.live.model

    async def complete(
        self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None
    ) -> LLMResponse:
        try:
            return await self.replay.complete(prompt, json_schema=json_schema)
        except LLMError:
            return await self.live.complete(prompt, json_schema=json_schema)


async def record() -> None:
    """Run every sample through the agents with recording on, explanations included.

    It reads the ERP exactly as the service does (Postgres through the MCP tools), on freshly seeded data: the
    prompts must match the live ones byte for byte, and Postgres returns quantities with their column's scale
    (27.000), which the in-memory mock world does not. This resets the local database.
    """
    from backend.agents.context import MemoryFiles, MemorySink, RunContext
    from backend.agents.coordinator import run_invoice
    from backend.app.demo import reset_data
    from backend.app.wiring import services

    settings = get_settings()
    out = settings.samples_dir / "recordings"
    for old in out.glob("*.json"):
        old.unlink()  # recordings from an earlier prompt or ERP would never be read again
    reset_data()
    llm = CachingLLM(build_llm(settings), settings.llm_cache_dir, record_dir=out)
    async with services(settings) as svc:
        for sample in load_samples().values():
            files = MemoryFiles()
            uri = files.put(sample.file, sample_bytes(sample))
            # Same context as a sample run in the service: no ledger, not checked as in flight.
            ctx = RunContext(llm=llm, erp=svc.erp, files=files, sink=MemorySink(), policy_client=svc.policy_client,
                             policy=svc.policy, rates=svc.rates)  # fmt: skip
            state = await run_invoice(svc.graph, {"run_id": f"sample-{sample.id}", "file_uri": uri,
                                                  "file_name": sample.file, "source": "sample", "mime_type": ""},
                                      ctx)  # fmt: skip
            print(f"{sample.id:<12} {state['decision']['decision']:<8} (expected {sample.expected_decision})")
    print(f"{len(list(out.glob('*.json')))} recordings in {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        asyncio.run(record())
