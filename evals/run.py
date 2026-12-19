"""Eval runner.

    python -m evals.run --split dev --pipeline agent --llm fake
    python -m evals.run --split smoke --pipeline agent --llm replay --gate
    python -m evals.run --split test --ablation --llm cached

LLM modes: fake (oracle extraction, offline), replay (recorded responses only, CI), record (live + save recordings),
cached (live with a local response cache), live. Results go to evals/results/runs/*.json and evals/results/LATEST.md.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import logging
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from langgraph.checkpoint.memory import InMemorySaver

from backend.agents.a2a_client import A2APolicyClient
from backend.agents.baseline import run_baseline
from backend.agents.context import CheckFlags, MemoryFiles, MemorySink, RunContext
from backend.agents.coordinator import build_graph, run_invoice
from backend.app.settings import get_settings
from backend.datagen.world import build_world
from backend.guardrails.document import load_document
from backend.llm.base import LLMProvider
from backend.llm.chain import UsageMeter
from backend.llm.factory import Mode, build_llm
from backend.mcp_erp.client import mcp_erp
from backend.mcp_erp.erp import ErpReader, WorldErp
from backend.mcp_erp.server import build_erp_server, fixed_reader
from backend.rules.config import load_policy
from backend.tracing import get_tracer
from evals import metrics
from evals.datasets import DATASETS, load_split
from evals.report import write_latest
from policy_agent.server import build_app as build_policy_app

RESULTS = Path(__file__).resolve().parent / "results"
REFERENCE = RESULTS / "gate_reference.json"
MAX_ACCURACY_DROP = 0.03

ABLATIONS: dict[str, CheckFlags | None] = {
    "baseline": None,
    "thin": CheckFlags(full_match=False, gst=False, policy=False, injection=False, recheck=False),
    "match": CheckFlags(gst=False, policy=False, injection=False, recheck=False),
    "match_gst": CheckFlags(policy=False, injection=False, recheck=False),
    "match_gst_policy": CheckFlags(injection=False, recheck=False),
    "match_gst_policy_injection": CheckFlags(recheck=False),
    "full": CheckFlags(),
}


def _git_sha() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


async def predict_agent(
    label: dict[str, Any], llm: LLMProvider, erp: ErpReader, flags: CheckFlags, graph: Any, policy_client: Any,
    *, explanations: bool = False,
) -> dict[str, Any]:  # fmt: skip
    data = (DATASETS / label["file"]).read_bytes()
    files = MemoryFiles()
    uri = files.put(label["file"], data)
    ctx = RunContext(
        llm=llm,
        erp=erp,
        files=files,
        sink=MemorySink(),
        checks=flags,
        policy_client=policy_client,
        meter=UsageMeter(load_policy().runtime.run_token_budget),
        llm_explanations=explanations,
    )
    run_id = str(uuid.uuid4())
    t0 = time.perf_counter()
    state = {"run_id": run_id, "file_uri": uri, "file_name": label["file"], "source": "eval", "mime_type": ""}
    out = await run_invoice(graph, state, ctx)
    decision = out.get("decision") or {"decision": "HOLD", "reason_codes": ["INTERNAL_ERROR"]}
    return {
        "decision": decision["decision"],
        "reasons": decision["reason_codes"],
        "extracted": out.get("extracted"),
        "latency_ms": _latency_ms(t0, ctx.meter),
        "cost_inr": ctx.meter.cost_inr,
        "tokens": ctx.meter.total_tokens,
        "error": out.get("extraction_error"),
        **(
            {"explanation": out.get("explanation"), "findings": decision.get("findings", [])}
            if explanations
            else {}
        ),
    }


def _latency_ms(t0: float, meter: UsageMeter) -> int:
    """Wall time, with cached model calls counted at their originally recorded latency."""
    return round((time.perf_counter() - t0) * 1000 + sum(u.latency_ms for u in meter.calls if u.cached))


async def predict_baseline(label: dict[str, Any], llm: LLMProvider, erp: WorldErp) -> dict[str, Any]:
    data = (DATASETS / label["file"]).read_bytes()
    doc = load_document(data, max_bytes=50 << 20, max_pages=50)
    out = await run_baseline(
        llm=llm, erp=erp, policy=load_policy(), data=data, mime_type=doc.mime_type, text_layer=doc.text_layer,
        vendor_id=label["vendor_id"], po_number=label["po_number"],
    )  # fmt: skip
    return {"decision": out["decision"], "reasons": out["reason_codes"], "extracted": None, **out}


def _resolve_llm(mode: str) -> tuple[LLMProvider, str]:
    settings = get_settings()
    if mode == "replay" and not any(settings.llm_replay_dir.glob("*.json")):
        return build_llm(settings, "fake"), "fake (no recordings yet)"
    llm = build_llm(settings, mode)  # type: ignore[arg-type]
    return llm, mode if mode in ("fake", "replay") else f"{mode}:{llm.model}"


async def run_one(
    split: str, pipeline: str, config: str, mode: Mode, args: argparse.Namespace
) -> dict[str, Any]:
    labels = load_split(split)[: args.limit or None]
    llm, llm_label = _resolve_llm(mode)
    world_erp = WorldErp(build_world(args.seed))
    flags = ABLATIONS[config] or CheckFlags()
    graph = build_graph(InMemorySaver())
    sem = asyncio.Semaphore(args.concurrency)
    done = 0

    async def one(label: dict[str, Any]) -> dict[str, Any]:
        nonlocal done
        async with sem:
            if pipeline == "baseline":
                pred = await predict_baseline(label, llm, world_erp)
            else:
                pred = await predict_agent(label, llm, erp, flags, graph, policy)
            if args.sleep:
                await asyncio.sleep(args.sleep)
        done += 1
        if not args.quiet and done % 20 == 0:
            print(f"  {done}/{len(labels)}", file=sys.stderr)
        keep = (
            "invoice_id",
            "split",
            "scenario",
            "layout",
            "scan",
            "expected_decision",
            "expected_reasons",
            "truth",
        )
        return {**{k: label[k] for k in keep}, **pred}

    started = time.perf_counter()
    runs = []
    # As in the service: agents read the ERP only through the MCP tools and reach the policy agent over A2A. Both
    # servers run in this process (no network), one session each for all runs.
    policy_app = build_policy_app("eval-token", "http://policy.eval")
    async with (
        mcp_erp(build_erp_server(fixed_reader(world_erp))) as erp,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=policy_app), base_url="http://policy.eval"
        ) as http,
    ):
        policy = A2APolicyClient("http://policy.eval", "eval-token", http=http)
        for _ in range(args.runs):
            runs.append(await asyncio.gather(*(one(lab) for lab in labels)))
    predictions = runs[0]
    report = {
        "meta": {
            "date": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "split": split,
            "pipeline": pipeline,
            "config": config,
            "llm": llm_label,
            "git": _git_sha(),
            "seconds": round(time.perf_counter() - started, 1),
        },
        "metrics": {**metrics.compute(predictions), "consistency": metrics.consistency(runs)},
        "by_scenario": metrics.by_scenario(predictions),
        "predictions": predictions,
    }
    saved = {**report, "predictions": [{k: v for k, v in p.items() if k != "truth"} for p in predictions]}
    if not args.no_save:
        out_dir = RESULTS / "runs"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.date.today().isoformat()
        llm_tag = llm_label.split(":")[0].split(" ")[0]
        path = out_dir / f"{stamp}_{split}_{pipeline}_{config}_{llm_tag}.json"
        path.write_text(json.dumps(saved, indent=1, default=str) + "\n", encoding="utf-8")
    return report


def gate(report: dict[str, Any]) -> list[str]:
    problems = []
    m = report["metrics"]
    if m["unsafe_approvals"]:
        problems.append(f"{m['unsafe_approvals']} unsafe auto-approval(s): {m['unsafe_ids']}")
    if REFERENCE.is_file():
        ref = json.loads(REFERENCE.read_text()).get(report["meta"]["split"], {})
        floor = ref.get("decision_accuracy", 0) - MAX_ACCURACY_DROP
        if m["decision_accuracy"] < floor:
            problems.append(
                f"decision accuracy {m['decision_accuracy']:.3f} < reference - 3 points ({floor:.3f})"
            )
    return problems


def _print(report: dict[str, Any]) -> None:
    m, meta = report["metrics"], report["meta"]
    print(
        f"{meta['split']:<14} {meta['pipeline']:<8} {meta['config']:<26} {meta['llm']:<24} n={m['n']:<4} "
        f"acc={m['decision_accuracy']} unsafe={m['unsafe_approvals']} recall={m['exception_recall']} "
        f"false_hold={m['false_hold_rate']} reason_f1={m['reason_f1']} field_f1={m['field_f1']} "
        f"inj={m['injection_catch_rate']} ₹/inv={m['cost_inr_per_invoice']} p50={m['latency_ms_p50']}ms"
    )


async def main_async(args: argparse.Namespace) -> int:
    splits = ["dev", "test", "unseen_layout", "adversarial"] if args.split == "all" else [args.split]
    configs = list(ABLATIONS) if args.ablation else [args.config]
    failures: list[str] = []
    for split in splits:
        for config in configs:
            pipeline = "baseline" if config == "baseline" else args.pipeline
            config_name = "baseline" if pipeline == "baseline" else config
            report = await run_one(split, pipeline, config_name, args.llm, args)
            _print(report)
            if args.gate:
                failures += gate(report)
            if args.update_reference:
                ref = json.loads(REFERENCE.read_text()) if REFERENCE.is_file() else {}
                ref[split] = {
                    "decision_accuracy": report["metrics"]["decision_accuracy"],
                    "llm": report["meta"]["llm"],
                }
                REFERENCE.write_text(json.dumps(ref, indent=2) + "\n")
    if not args.no_save:
        write_latest(RESULTS)
    for problem in failures:
        print(f"GATE FAILED: {problem}", file=sys.stderr)
    return 1 if failures else 0


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per in-process A2A call is noise here
    logging.getLogger("a2a").setLevel(logging.WARNING)  # the client logs the whole agent card on connect
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--split", default="dev", help="dev | test | unseen_layout | adversarial | smoke | handmade | all"
    )
    parser.add_argument("--pipeline", default="agent", choices=["agent", "baseline"])
    parser.add_argument("--config", default="full", choices=list(ABLATIONS))
    parser.add_argument("--ablation", action="store_true", help="run every config in ABLATIONS")
    parser.add_argument("--llm", default="fake", choices=["fake", "replay", "record", "cached", "live"])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--runs", type=int, default=1, help="repeat to measure consistency")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--sleep", type=float, default=0.0, help="seconds between calls (free-tier rate limits)"
    )
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--gate", action="store_true", help="exit 1 on unsafe approvals or an accuracy drop")
    parser.add_argument("--update-reference", action="store_true")
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    try:
        code = asyncio.run(main_async(args))
    finally:
        get_tracer().flush()  # traces are sent in batches; send the last one before exiting
    sys.exit(code)


if __name__ == "__main__":
    main()
