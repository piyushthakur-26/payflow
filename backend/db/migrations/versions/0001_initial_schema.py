"""initial schema: mock ERP, PayFlow records, read-only role, append-only audit log

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
import os

from alembic import op

from backend.db.models import READABLE_TABLES
from sqlalchemy.dialects import postgresql
revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('audit_log',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=True),
    sa.Column('actor', sa.String(length=120), nullable=False),
    sa.Column('event', sa.String(length=60), nullable=False),
    sa.Column('payload', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_audit_log_run_id'), 'audit_log', ['run_id'], unique=False)
    op.create_table('company',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('gstin', sa.String(length=15), nullable=False),
    sa.Column('state_code', sa.String(length=2), nullable=False),
    sa.Column('address', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('items',
    sa.Column('sku', sa.String(length=32), nullable=False),
    sa.Column('description', sa.String(length=200), nullable=False),
    sa.Column('hsn', sa.String(length=8), nullable=False),
    sa.Column('unit', sa.String(length=12), nullable=False),
    sa.PrimaryKeyConstraint('sku')
    )
    op.create_table('llm_usage',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=True),
    sa.Column('provider', sa.String(length=24), nullable=False),
    sa.Column('model', sa.String(length=80), nullable=False),
    sa.Column('prompt_id', sa.String(length=60), nullable=False),
    sa.Column('tokens_in', sa.Integer(), nullable=False),
    sa.Column('tokens_out', sa.Integer(), nullable=False),
    sa.Column('cost_inr', sa.Numeric(precision=10, scale=4), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_llm_usage_day'), 'llm_usage', ['day'], unique=False)
    op.create_table('runs',
    sa.Column('run_id', sa.String(length=36), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('sample_id', sa.String(length=40), nullable=True),
    sa.Column('file_name', sa.String(length=255), nullable=False),
    sa.Column('file_hash', sa.String(length=64), nullable=False),
    sa.Column('file_uri', sa.Text(), nullable=False),
    sa.Column('mime_type', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('decision', sa.String(length=8), nullable=True),
    sa.Column('reasons', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('required_approvers', sa.Integer(), nullable=False),
    sa.Column('vendor_id', sa.String(length=16), nullable=True),
    sa.Column('vendor_name', sa.String(length=200), nullable=True),
    sa.Column('invoice_number', sa.String(length=64), nullable=True),
    sa.Column('invoice_number_norm', sa.String(length=64), nullable=True),
    sa.Column('invoice_date', sa.Date(), nullable=True),
    sa.Column('invoice_total', sa.Numeric(precision=14, scale=2), nullable=True),
    sa.Column('result', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('explanation', sa.Text(), nullable=True),
    sa.Column('cost_inr', sa.Numeric(precision=10, scale=4), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('run_id')
    )
    op.create_index(op.f('ix_runs_decision'), 'runs', ['decision'], unique=False)
    op.create_index(op.f('ix_runs_file_hash'), 'runs', ['file_hash'], unique=False)
    op.create_index(op.f('ix_runs_invoice_number_norm'), 'runs', ['invoice_number_norm'], unique=False)
    op.create_index(op.f('ix_runs_status'), 'runs', ['status'], unique=False)
    op.create_index(op.f('ix_runs_vendor_id'), 'runs', ['vendor_id'], unique=False)
    op.create_table('vendors',
    sa.Column('vendor_id', sa.String(length=16), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('gstin', sa.String(length=15), nullable=False),
    sa.Column('pan', sa.String(length=10), nullable=False),
    sa.Column('state_code', sa.String(length=2), nullable=False),
    sa.Column('address', sa.Text(), nullable=False),
    sa.Column('payment_terms_days', sa.Integer(), nullable=False),
    sa.Column('msme', sa.Boolean(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('vendor_id'),
    sa.UniqueConstraint('gstin')
    )
    op.create_index(op.f('ix_vendors_name'), 'vendors', ['name'], unique=False)
    op.create_table('ap_invoices',
    sa.Column('invoice_id', sa.String(length=40), nullable=False),
    sa.Column('vendor_id', sa.String(length=16), nullable=False),
    sa.Column('invoice_number', sa.String(length=64), nullable=False),
    sa.Column('invoice_number_norm', sa.String(length=64), nullable=False),
    sa.Column('invoice_date', sa.Date(), nullable=False),
    sa.Column('po_number', sa.String(length=32), nullable=True),
    sa.Column('total', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('file_hash', sa.String(length=64), nullable=True),
    sa.Column('bank_account', sa.String(length=34), nullable=True),
    sa.Column('run_id', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.vendor_id'], ),
    sa.PrimaryKeyConstraint('invoice_id')
    )
    op.create_index(op.f('ix_ap_invoices_file_hash'), 'ap_invoices', ['file_hash'], unique=False)
    op.create_index(op.f('ix_ap_invoices_invoice_number_norm'), 'ap_invoices', ['invoice_number_norm'], unique=False)
    op.create_index(op.f('ix_ap_invoices_po_number'), 'ap_invoices', ['po_number'], unique=False)
    op.create_index(op.f('ix_ap_invoices_vendor_id'), 'ap_invoices', ['vendor_id'], unique=False)
    op.create_table('approvals',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=False),
    sa.Column('approver', sa.String(length=120), nullable=False),
    sa.Column('role', sa.String(length=60), nullable=False),
    sa.Column('action', sa.String(length=16), nullable=False),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['runs.run_id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_approvals_run_id'), 'approvals', ['run_id'], unique=False)
    op.create_table('purchase_orders',
    sa.Column('po_number', sa.String(length=32), nullable=False),
    sa.Column('vendor_id', sa.String(length=16), nullable=False),
    sa.Column('po_date', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.vendor_id'], ),
    sa.PrimaryKeyConstraint('po_number')
    )
    op.create_index(op.f('ix_purchase_orders_vendor_id'), 'purchase_orders', ['vendor_id'], unique=False)
    op.create_table('run_steps',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.String(length=36), nullable=False),
    sa.Column('node', sa.String(length=40), nullable=False),
    sa.Column('agent', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=False),
    sa.Column('tokens_in', sa.Integer(), nullable=False),
    sa.Column('tokens_out', sa.Integer(), nullable=False),
    sa.Column('cost_inr', sa.Numeric(precision=10, scale=4), nullable=False),
    sa.Column('detail', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['runs.run_id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_run_steps_run_id'), 'run_steps', ['run_id'], unique=False)
    op.create_table('vendor_bank_accounts',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('vendor_id', sa.String(length=16), nullable=False),
    sa.Column('account_number', sa.String(length=34), nullable=False),
    sa.Column('ifsc', sa.String(length=11), nullable=False),
    sa.Column('bank_name', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('approved_by', sa.String(length=120), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['vendor_id'], ['vendors.vendor_id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('vendor_id', 'account_number')
    )
    op.create_index(op.f('ix_vendor_bank_accounts_vendor_id'), 'vendor_bank_accounts', ['vendor_id'], unique=False)
    op.create_table('ap_invoice_lines',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('invoice_id', sa.String(length=40), nullable=False),
    sa.Column('po_line_no', sa.Integer(), nullable=True),
    sa.Column('sku', sa.String(length=32), nullable=True),
    sa.Column('description', sa.String(length=200), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['invoice_id'], ['ap_invoices.invoice_id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_ap_invoice_lines_invoice_id'), 'ap_invoice_lines', ['invoice_id'], unique=False)
    op.create_table('grns',
    sa.Column('grn_number', sa.String(length=32), nullable=False),
    sa.Column('po_number', sa.String(length=32), nullable=False),
    sa.Column('grn_date', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['po_number'], ['purchase_orders.po_number'], ),
    sa.PrimaryKeyConstraint('grn_number')
    )
    op.create_index(op.f('ix_grns_po_number'), 'grns', ['po_number'], unique=False)
    op.create_table('payments',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('invoice_id', sa.String(length=40), nullable=False),
    sa.Column('vendor_id', sa.String(length=16), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=False),
    sa.Column('bank_account', sa.String(length=34), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['invoice_id'], ['ap_invoices.invoice_id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_payments_invoice_id'), 'payments', ['invoice_id'], unique=False)
    op.create_table('po_lines',
    sa.Column('po_number', sa.String(length=32), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('sku', sa.String(length=32), nullable=False),
    sa.Column('description', sa.String(length=200), nullable=False),
    sa.Column('hsn', sa.String(length=8), nullable=False),
    sa.Column('unit', sa.String(length=12), nullable=False),
    sa.Column('qty', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.ForeignKeyConstraint(['po_number'], ['purchase_orders.po_number'], ),
    sa.PrimaryKeyConstraint('po_number', 'line_no')
    )
    op.create_table('grn_lines',
    sa.Column('grn_number', sa.String(length=32), nullable=False),
    sa.Column('po_line_no', sa.Integer(), nullable=False),
    sa.Column('sku', sa.String(length=32), nullable=False),
    sa.Column('qty_received', sa.Numeric(precision=12, scale=3), nullable=False),
    sa.ForeignKeyConstraint(['grn_number'], ['grns.grn_number'], ),
    sa.PrimaryKeyConstraint('grn_number', 'po_line_no')
    )

    # The audit log is append-only: no UPDATE or DELETE, for anyone.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is append-only (% not allowed)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
        """
    )
    # Read-only role for the ERP read tools (MCP) and the question-answering tools: SELECT only, read-only
    # transactions, short statement timeout. The password comes from the environment in every real deployment.
    password = os.environ.get("READER_DB_PASSWORD", "payflow_reader").replace("'", "''")
    tables = ", ".join(READABLE_TABLES)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'payflow_reader') THEN
                CREATE ROLE payflow_reader LOGIN PASSWORD '{password}';
            END IF;
            EXECUTE format('GRANT CONNECT ON DATABASE %I TO payflow_reader', current_database());
        END
        $$;
        GRANT USAGE ON SCHEMA public TO payflow_reader;
        GRANT SELECT ON {tables} TO payflow_reader;
        ALTER ROLE payflow_reader SET statement_timeout = '3s';
        ALTER ROLE payflow_reader SET default_transaction_read_only = on;
        """
    )


def downgrade() -> None:
    tables = ", ".join(READABLE_TABLES)
    op.execute(f"REVOKE ALL ON {tables} FROM payflow_reader")
    op.execute("DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS audit_log_append_only()")
    op.drop_table('grn_lines')
    op.drop_table('po_lines')
    op.drop_index(op.f('ix_payments_invoice_id'), table_name='payments')
    op.drop_table('payments')
    op.drop_index(op.f('ix_grns_po_number'), table_name='grns')
    op.drop_table('grns')
    op.drop_index(op.f('ix_ap_invoice_lines_invoice_id'), table_name='ap_invoice_lines')
    op.drop_table('ap_invoice_lines')
    op.drop_index(op.f('ix_vendor_bank_accounts_vendor_id'), table_name='vendor_bank_accounts')
    op.drop_table('vendor_bank_accounts')
    op.drop_index(op.f('ix_run_steps_run_id'), table_name='run_steps')
    op.drop_table('run_steps')
    op.drop_index(op.f('ix_purchase_orders_vendor_id'), table_name='purchase_orders')
    op.drop_table('purchase_orders')
    op.drop_index(op.f('ix_approvals_run_id'), table_name='approvals')
    op.drop_table('approvals')
    op.drop_index(op.f('ix_ap_invoices_vendor_id'), table_name='ap_invoices')
    op.drop_index(op.f('ix_ap_invoices_po_number'), table_name='ap_invoices')
    op.drop_index(op.f('ix_ap_invoices_invoice_number_norm'), table_name='ap_invoices')
    op.drop_index(op.f('ix_ap_invoices_file_hash'), table_name='ap_invoices')
    op.drop_table('ap_invoices')
    op.drop_index(op.f('ix_vendors_name'), table_name='vendors')
    op.drop_table('vendors')
    op.drop_index(op.f('ix_runs_vendor_id'), table_name='runs')
    op.drop_index(op.f('ix_runs_status'), table_name='runs')
    op.drop_index(op.f('ix_runs_invoice_number_norm'), table_name='runs')
    op.drop_index(op.f('ix_runs_file_hash'), table_name='runs')
    op.drop_index(op.f('ix_runs_decision'), table_name='runs')
    op.drop_table('runs')
    op.drop_index(op.f('ix_llm_usage_day'), table_name='llm_usage')
    op.drop_table('llm_usage')
    op.drop_table('items')
    op.drop_table('company')
    op.drop_index(op.f('ix_audit_log_run_id'), table_name='audit_log')
    op.drop_table('audit_log')
