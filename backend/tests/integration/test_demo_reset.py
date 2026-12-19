"""The daily demo reset: visitors' runs and approved bank accounts are gone, and every sample is processed again
with the decision its card promises.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from backend.app.demo import reset_data, warm
from backend.app.samples import load_samples
from backend.app.settings import Settings
from backend.db import models as m

pytestmark = pytest.mark.integration


async def test_reset_then_warm_gives_one_run_per_sample(clean_db: Engine, tmp_path: Path) -> None:
    with clean_db.connect() as conn:
        seeded_accounts = conn.execute(text("SELECT count(*) FROM vendor_bank_accounts")).scalar()
    # a visitor's leftovers: a bank account approved through a bank-change invoice, and a run
    with Session(clean_db) as s, s.begin():
        s.add(m.VendorBankAccountRow(vendor_id="V005", account_number="000011112222", ifsc="PRAB0000001",
                                     bank_name="Visitor Bank", approved_by="asha"))  # fmt: skip
        s.add(m.RunRow(run_id=str(uuid.uuid4()), source="upload", file_name="x.pdf", file_hash="x",
                       file_uri="local://x.pdf", mime_type="application/pdf", status="processing"))  # fmt: skip
    reset_data()
    with clean_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM runs")).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM vendor_bank_accounts")).scalar() == seeded_accounts

    settings = Settings(_env_file=None, llm_provider="fake", policy_agent_url="", upload_dir=tmp_path)  # type: ignore[call-arg]
    decisions = await warm(settings)
    assert decisions == {s.id: s.expected_decision for s in load_samples().values()}
    with clean_db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM runs WHERE source = 'sample'")).scalar() == len(
            decisions
        )
