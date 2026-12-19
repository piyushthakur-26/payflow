# 6. Synthetic data from a seeded generator

Status: accepted

## Context
Real Indian AP data (invoices, POs, goods receipts, vendor bank details) is confidential and cannot be published.
Public invoice datasets have no matching POs or receipts and no labels for what is wrong with an invoice, so they
cannot test a 3-way match, a duplicate check or a bank-change rule. An evaluation also needs ground truth that does
not come from the system being evaluated.

## Decision
`backend/datagen` builds a mock company (Acme Manufacturing, Pune) and its ERP from a seed: vendors with valid
GSTINs (mod-36 check digit), an item master with HSN codes, POs, goods receipts with partial deliveries, a ledger of
past invoices, and approved bank accounts. From that world it renders 280 invoices as PDFs and scans in six
layouts, each from one of 32 scenarios (clean, partial delivery, billing beyond what was received, price over
tolerance, exact and re-numbered duplicates, bank change, wrong tax type, wrong rate, look-alike vendor, hidden
instructions, unreadable scan, and others). The scenario also writes the label: decision, reason codes and the true
printed fields.

The same seed produces the same text PDFs, byte for byte, on any machine: PDF timestamps are fixed, so recorded
model responses (keyed by file hash) stay valid. Scans are the exception. They are rasterised with pdfium, whose
output differs between macOS and Linux (font substitution, floating point), so the three scans in the CI smoke split
are committed under `evals/datasets/pinned/` and the generator reuses them. The ERP seed for the database is built
from the same world at runtime, so nothing else generated is committed except the labels.

## Consequences
- Evaluations are reproducible and need no private data; anyone can regenerate the dataset with `make datagen`.
- The generator and the rules were written by the same person, so they share one view of what a problem looks like.
  Three things push against that: an `unseen_layout` split whose layouts the extractor never saw during tuning, an
  `adversarial` split, and a hand-made set built outside the generator.
- Generator bugs show up as label bugs. Two were found this way (see `docs/lessons.md`): an unpaid duplicate labelled
  as paid, and "clean" invoices that were genuine outliers.
