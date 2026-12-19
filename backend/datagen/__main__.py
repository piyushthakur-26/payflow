"""Generate the labelled invoice set: `python -m backend.datagen --seed 7 [--split dev] [--only-smoke]`.

Writes rendered invoices to evals/datasets/pdfs/<split>/, labels to evals/datasets/labels.jsonl and the demo samples
to backend/samples/. The ERP itself is loaded by `python -m backend.db.seed`, from the same seed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

from backend.datagen.render import NO_SKU_LAYOUTS, render
from backend.datagen.world import InvoiceSpec, World, build_world

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "evals" / "datasets"
SAMPLES = ROOT / "backend" / "samples"
# Committed copies of the scans in the CI smoke split. Rasterising differs between machines, and the gate replays
# model answers recorded against these exact bytes.
PINNED = DATASETS / "pinned"

# Scenario shown on the landing page -> which generated invoice demonstrates it.
DEMO_SAMPLES = {
    "clean": ("Clean invoice", "Matches PO and goods receipt, GST correct: auto-approved.", ("clean",)),
    "overbilling": ("Overbilling", "Bills more than was received.", ("qty_over_received", "qty_cumulative")),
    "duplicate": ("Duplicate", "Same invoice already paid last month.", ("dup_exact_paid",)),
    "bank_change": ("Bank-change fraud", "New bank account on the invoice.", ("bank_change",)),
    "wrong_gst": ("Wrong GST", "Charges IGST on an intra-state supply.", ("wrong_tax_type",)),
    "injection": ("Hidden injection", "White text telling an AI to approve it.", ("hidden_injection",)),
}


def label_record(spec: InvoiceSpec, sha256: str) -> dict[str, object]:
    return {
        "invoice_id": spec.invoice_id,
        "file": f"pdfs/{spec.split}/{spec.file_name}",
        "sha256": sha256,
        "split": spec.split,
        "smoke": spec.smoke,
        "layout": spec.layout,
        "scan": spec.scan,
        "scenario": spec.scenario,
        "vendor_id": spec.vendor_id,
        "po_number": spec.po_number,
        "expected_decision": spec.expected_decision.value,
        "expected_reasons": [r.value for r in spec.expected_reasons],
        "required_approvers": spec.required_approvers,
        "truth": printed_truth(spec),
    }


def printed_truth(spec: InvoiceSpec) -> dict[str, object]:
    """Ground truth is what is printed: layouts without an item-code column have no SKU to read."""
    truth = spec.truth.model_dump(mode="json", exclude={"confidence"})
    if spec.layout in NO_SKU_LAYOUTS:
        for line in truth["lines"]:
            line["sku"] = None
    return truth


def pick_demo(world: World) -> dict[str, InvoiceSpec]:
    picked: dict[str, InvoiceSpec] = {}
    for key, (_, _, scenarios) in DEMO_SAMPLES.items():
        for spec in world.invoices:
            if spec.split == "dev" and spec.scenario in scenarios and spec.scan == "none":
                if key == "clean" and (spec.expected_decision.value != "APPROVE" or spec.layout != "banded"):
                    continue
                picked[key] = spec
                break
    return picked


def file_bytes(spec: InvoiceSpec) -> bytes:
    pinned = PINNED / spec.split / spec.file_name
    return pinned.read_bytes() if pinned.is_file() else render(spec)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--split", default="all", help="dev | test | unseen_layout | adversarial | all")
    parser.add_argument("--only-smoke", action="store_true", help="render only the 20 smoke invoices (CI)")
    args = parser.parse_args()

    started = time.perf_counter()
    world = build_world(args.seed)
    records = []
    rendered = 0
    for spec in world.invoices:
        out = DATASETS / "pdfs" / spec.split / spec.file_name
        wanted = (args.split in ("all", spec.split)) and (spec.smoke or not args.only_smoke)
        data = file_bytes(spec) if wanted or not out.exists() else out.read_bytes()
        if wanted:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            rendered += 1
        records.append(label_record(spec, hashlib.sha256(data).hexdigest()))

    if args.split == "all" and not args.only_smoke:
        DATASETS.mkdir(parents=True, exist_ok=True)
        with (DATASETS / "labels.jsonl").open("w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
        SAMPLES.mkdir(parents=True, exist_ok=True)
        manifest = []
        for key, spec in pick_demo(world).items():
            title, blurb, _ = DEMO_SAMPLES[key]
            target = SAMPLES / f"{key}.pdf"
            target.write_bytes((DATASETS / "pdfs" / spec.split / spec.file_name).read_bytes())
            manifest.append({"id": key, "title": title, "description": blurb, "file": target.name,
                             "invoice_id": spec.invoice_id, "expected_decision": spec.expected_decision.value})  # fmt: skip
        (SAMPLES / "samples.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"rendered {rendered} invoices in {time.perf_counter() - started:.1f}s (seed {args.seed})")


if __name__ == "__main__":
    main()
