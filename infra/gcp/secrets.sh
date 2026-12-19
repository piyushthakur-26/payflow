#!/usr/bin/env bash
# Store PayFlow's secrets in Secret Manager and give each service account access to only the ones it reads.
# Values come from environment variables of the same name and are passed on stdin: never as arguments, never
# printed. A variable that is unset or empty is skipped, so this also updates a single secret.
#
#   set -a; source .env.production; set +a      # a git-ignored file you keep locally
#   GCP_PROJECT_ID=my-project infra/gcp/secrets.sh
#
# Tokens: `openssl rand -hex 32`. READER_DB_PASSWORD must match the password in DATABASE_URL_READONLY.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
gcloud config set project "$GCP_PROJECT_ID" >/dev/null

ALL=(DATABASE_URL DATABASE_URL_READONLY READER_DB_PASSWORD GEMINI_API_KEY GROQ_API_KEY A2A_SHARED_TOKEN
  MCP_AUTH_TOKEN APP_SECRET_KEY LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY)

for name in "${ALL[@]}"; do
  value="${!name:-}"
  if [[ -z "$value" ]]; then
    echo "skip   $name (not set)"
    continue
  fi
  if ! gcloud secrets describe "$name" >/dev/null 2>&1; then
    gcloud secrets create "$name" --replication-policy automatic >/dev/null
  fi
  printf '%s' "$value" | gcloud secrets versions add "$name" --data-file=- >/dev/null
  echo "stored $name"
done

grant() {
  local sa="$1"; shift
  local name
  for name in "$@"; do
    if gcloud secrets describe "$name" >/dev/null 2>&1; then
      gcloud secrets add-iam-policy-binding "$name" --member "serviceAccount:$sa" \
        --role roles/secretmanager.secretAccessor >/dev/null
    fi
  done
}

log "Access"
# The API service also runs the migrate and reset jobs, so it reads the reader password too.
grant "$SA_API" "${API_SECRETS[@]}" "${MIGRATE_SECRETS[@]}" "${LANGFUSE_SECRETS[@]}"
grant "$SA_POLICY" "${POLICY_SECRETS[@]}" "${LANGFUSE_SECRETS[@]}"
echo "done"
