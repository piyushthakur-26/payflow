"""Typed loaders for `backend/config/policy.yaml` and `backend/config/gst_rates.yaml`.

The rules take these objects as arguments instead of reading files, so tests can pass variations and the policy
service can load the same files without the API's settings.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


class ApprovalPolicy(BaseModel):
    auto_approve_limit_inr: Decimal
    dual_approval_limit_inr: Decimal
    min_extraction_confidence: float


class RuntimeLimits(BaseModel):
    max_rereads: int
    max_node_visits: int
    recursion_limit: int
    node_timeout_s: float
    run_token_budget: int


class MatchPolicy(BaseModel):
    price_tolerance_pct: Decimal
    price_tolerance_abs_inr: Decimal
    amount_tolerance_inr: Decimal
    max_round_off_inr: Decimal
    description_match_threshold: float


class DuplicatePolicy(BaseModel):
    amount_date_window_days: int
    amount_tolerance_inr: Decimal


class SplitPolicy(BaseModel):
    window_days: int
    band_low_pct: Decimal


class OutlierPolicy(BaseModel):
    min_history: int
    robust_z_threshold: float
    min_ratio_to_median: float


class HiddenTextPolicy(BaseModel):
    min_font_size_pt: float
    white_threshold: float


class PaymentPolicy(BaseModel):
    default_terms_days: int
    msme_max_days: int


class PolicyConfig(BaseModel):
    version: int
    approval: ApprovalPolicy
    runtime: RuntimeLimits
    match: MatchPolicy
    duplicates: DuplicatePolicy
    split_invoices: SplitPolicy
    amount_outlier: OutlierPolicy
    hidden_text: HiddenTextPolicy
    pressure_phrases: list[str]
    injection_patterns: list[str]
    payment: PaymentPolicy
    anomalies: dict[str, bool] = Field(default_factory=dict)


class GstRate(BaseModel):
    code: str
    description: str
    rate: Decimal
    effective_from: dt.date
    effective_to: dt.date | None = None

    def applies_on(self, day: dt.date) -> bool:
        return self.effective_from <= day and (self.effective_to is None or day <= self.effective_to)


class GstRateTable(BaseModel):
    version: int
    reviewed_on: dt.date
    rates: list[GstRate]

    def lookup(self, hsn: str | None, day: dt.date) -> GstRate | None:
        """Longest-prefix match on HSN/SAC among the rows in force on `day`."""
        code = "".join(ch for ch in (hsn or "") if ch.isdigit())
        if not code:
            return None
        candidates = [r for r in self.rates if code.startswith(r.code) and r.applies_on(day)]
        return max(candidates, key=lambda r: len(r.code), default=None)


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@lru_cache
def load_policy(path: Path | None = None) -> PolicyConfig:
    return PolicyConfig.model_validate(_read_yaml(path or CONFIG_DIR / "policy.yaml"))


@lru_cache
def load_gst_rates(path: Path | None = None) -> GstRateTable:
    return GstRateTable.model_validate(_read_yaml(path or CONFIG_DIR / "gst_rates.yaml"))
