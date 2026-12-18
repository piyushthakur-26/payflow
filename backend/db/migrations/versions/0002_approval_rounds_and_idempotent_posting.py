"""approval rounds; one posting and one payment per run

An approval belongs to a round: when the re-check before payment fails, earlier approvals stop counting and the
round number goes up. Posting is keyed by run and payment by invoice, so a resumed run that retries the last step
cannot post or pay twice.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("round", sa.Integer(), server_default="0", nullable=False))
    op.create_index("uq_ap_invoices_run_id", "ap_invoices", ["run_id"], unique=True,
                    postgresql_where=sa.text("run_id IS NOT NULL"))  # fmt: skip
    op.create_unique_constraint("uq_payments_invoice_id", "payments", ["invoice_id"])


def downgrade() -> None:
    op.drop_constraint("uq_payments_invoice_id", "payments", type_="unique")
    op.drop_index("uq_ap_invoices_run_id", table_name="ap_invoices")
    op.drop_column("approvals", "round")
