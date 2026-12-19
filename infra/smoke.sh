#!/usr/bin/env bash
# Smoke test for a running PayFlow stack: the API is healthy, one sample invoice goes through every agent and
# comes back with the expected decision, and (optionally) the web app answers.
#   infra/smoke.sh http://localhost:8000 [http://localhost:3000]
# Used by CI against docker compose and by deploy.yml after a deploy.
set -euo pipefail

API="${1:?usage: smoke.sh API_URL [WEB_URL]}"
WEB="${2:-}"
API="${API%/}"

fail() { echo "smoke: FAIL - $*" >&2; exit 1; }

health="$(curl -fsS --retry 5 --retry-delay 3 --retry-all-errors "$API/health")" || fail "GET /health"
grep -q '"status":"ok"' <<<"$health" || fail "health is not ok: $health"
echo "smoke: health ok"

# The bank-change sample must be held for BANK_DETAILS_CHANGED: that proves extraction, the ERP lookups, the
# policy service over A2A and the decision rules all ran.
result="$(curl -fsS --max-time 120 -X POST "$API/invoices?stream=false" --form-string sample_id=bank_change)" \
  || fail "POST /invoices (sample bank_change)"
grep -q '"decision":"HOLD"' <<<"$result" || fail "expected HOLD, got: $result"
grep -q 'BANK_DETAILS_CHANGED' <<<"$result" || fail "expected BANK_DETAILS_CHANGED, got: $result"
echo "smoke: bank-change sample held for the right reason"

if [[ -n "$WEB" ]]; then
  code="$(curl -sS -o /dev/null -w '%{http_code}' --retry 5 --retry-delay 3 --retry-all-errors "${WEB%/}/")"
  [[ "$code" == "200" ]] || fail "web answered $code"
  echo "smoke: web ok"
fi
echo "smoke: passed"
