"""Labelled invoices: evals/datasets/labels.jsonl (generated) and evals/datasets/handmade/labels.jsonl (optional)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DATASETS = Path(__file__).resolve().parent / "datasets"
STANDARD_SPLITS = ("dev", "test", "unseen_layout", "adversarial")


def _read(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_split(split: str) -> list[dict[str, Any]]:
    """`smoke` is the 20-invoice CI subset of dev; `handmade` is the hand-made set, if present."""
    if split == "handmade":
        return _read(DATASETS / "handmade" / "labels.jsonl")
    labels = _read(DATASETS / "labels.jsonl")
    if split == "smoke":
        return [lab for lab in labels if lab.get("smoke")]
    if split not in STANDARD_SPLITS:
        raise ValueError(f"unknown split {split!r}")
    return [lab for lab in labels if lab["split"] == split]
