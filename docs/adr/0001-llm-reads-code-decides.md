# 1. The LLM reads and explains; code decides

Status: accepted

## Context
An AP system decides whether money leaves the company. Models are good at reading messy documents and at writing
explanations; they are unreliable at arithmetic over many lines, at checksum validation and at applying thresholds
consistently, and they can be steered by text inside the document they read.

## Decision
The model is used in exactly two places: extracting what is printed on the invoice (into a strict schema, with no
computed values) and wording the explanation of a decision that was already made. Matching, GST rules, fraud rules
and the decision are deterministic Python over the extracted fields and ERP records. The explanation step receives
the reason codes and cannot change them.

## Consequences
- A prompt injection can at most corrupt extracted fields, which the deterministic checks then compare against the
  ERP; it cannot produce an approval.
- The baseline (one model call that decides) is the natural comparison. On the first dev run it made 7 unsafe
  approvals out of 60 even with the correct ERP records in its prompt.
- Decisions are reproducible and testable without a model (offline FakeLLM).
