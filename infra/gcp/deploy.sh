#!/usr/bin/env bash
# Deploy one image tag of PayFlow to Cloud Run. The images must already be in Artifact Registry
# (deploy.yml builds and pushes them).
#   GCP_PROJECT_ID=my-project WEB_ORIGIN=https://payflow.vercel.app infra/gcp/deploy.sh <tag>
#
# Order matters: migrate the database, then the policy service, then the API that calls it, then the daily reset
# job and its schedule. Every gcloud call here is declarative (deploy = create or update), so a rerun is safe.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
TAG="${1:?usage: deploy.sh IMAGE_TAG}"
: "${WEB_ORIGIN:?set WEB_ORIGIN to the web app origin, e.g. https://payflow.vercel.app}"

API_IMAGE="${REGISTRY}/api:${TAG}"
POLICY_IMAGE="${REGISTRY}/policy:${TAG}"
POLICY_URL="$(service_url "$POLICY_SERVICE")"
API_URL="$(service_url "$API_SERVICE")"
COMMON=(--region "$GCP_REGION" --project "$GCP_PROJECT_ID" --quiet)

# Environment variables go through a YAML file, so values with commas (ALLOWED_ORIGINS) need no escaping.
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
env_file() {
  local file pair
  file="$(mktemp "$TMP/env.XXXXXX")"
  for pair in "$@"; do
    local key="${pair%%=*}" value="${pair#*=}"
    value="${value//\\/\\\\}"
    printf '%s: "%s"\n' "$key" "${value//\"/\\\"}" >>"$file"
  done
  echo "$file"
}

SHARED_ENV=(ENV=prod LOG_JSON=true OTEL_INSTRUMENTATION_A2A_SDK_ENABLED=false
  "LANGFUSE_HOST=${LANGFUSE_HOST:-https://cloud.langfuse.com}")
API_ENV=("${SHARED_ENV[@]}" "LLM_PROVIDER=${LLM_PROVIDER:-auto}" "POLICY_AGENT_URL=${POLICY_URL}"
  "ALLOWED_ORIGINS=${WEB_ORIGIN}" "GCS_BUCKET_NAME=${GCS_BUCKET_NAME}"
  "DAILY_LLM_BUDGET_INR=${DAILY_LLM_BUDGET_INR:-200}" "DEMO_APPROVER_PASSWORD=${DEMO_APPROVER_PASSWORD:-demo}"
  # Cloud Run's front end appends the caller's address to X-Forwarded-For: one trusted hop.
  "TRUSTED_PROXY_HOPS=${TRUSTED_PROXY_HOPS:-1}")
POLICY_ENV=("${SHARED_ENV[@]}" "POLICY_AGENT_URL=${POLICY_URL}")

API_SECRET_NAMES=("${API_SECRETS[@]}")
POLICY_SECRET_NAMES=("${POLICY_SECRETS[@]}")
if langfuse_enabled; then
  API_SECRET_NAMES+=("${LANGFUSE_SECRETS[@]}")
  POLICY_SECRET_NAMES+=("${LANGFUSE_SECRETS[@]}")
fi

log "Migrate ($API_IMAGE)"
gcloud run jobs deploy "$MIGRATE_JOB" "${COMMON[@]}" --image "$API_IMAGE" --service-account "$SA_API" \
  --env-vars-file "$(env_file "${SHARED_ENV[@]}")" --set-secrets "$(secret_refs "${MIGRATE_SECRETS[@]}")" \
  --command sh --args="-c,alembic -c backend/db/alembic.ini upgrade head && python -m backend.db.seed --if-empty" \
  --tasks 1 --max-retries 0 --task-timeout 600 --memory 1Gi
gcloud run jobs execute "$MIGRATE_JOB" "${COMMON[@]}" --wait

# Public at the network level: Cloud Run's own IAM check would take the Authorization header that carries the
# A2A bearer token, so the service checks that token itself.
log "Policy service -> $POLICY_URL"
gcloud run deploy "$POLICY_SERVICE" "${COMMON[@]}" --image "$POLICY_IMAGE" --service-account "$SA_POLICY" \
  --env-vars-file "$(env_file "${POLICY_ENV[@]}")" \
  --set-secrets "$(secret_refs "${POLICY_SECRET_NAMES[@]}")" \
  --allow-unauthenticated --min-instances 0 --max-instances 2 --cpu 1 --memory 512Mi --concurrency 40 \
  --timeout 60 --cpu-boost

# --timeout 300: a streamed invoice run holds the request open while the models work.
log "API -> $API_URL"
gcloud run deploy "$API_SERVICE" "${COMMON[@]}" --image "$API_IMAGE" --service-account "$SA_API" \
  --env-vars-file "$(env_file "${API_ENV[@]}")" --set-secrets "$(secret_refs "${API_SECRET_NAMES[@]}")" \
  --allow-unauthenticated --min-instances 0 --max-instances 2 --cpu 1 --memory 1Gi --concurrency 20 \
  --timeout 300 --cpu-boost

log "Daily reset job"
gcloud run jobs deploy "$RESET_JOB" "${COMMON[@]}" --image "$API_IMAGE" --service-account "$SA_API" \
  --env-vars-file "$(env_file "${API_ENV[@]}")" --set-secrets "$(secret_refs "${API_SECRET_NAMES[@]}")" \
  --command python --args="-m,backend.app.demo" --tasks 1 --max-retries 1 --task-timeout 900 --memory 1Gi
gcloud run jobs add-iam-policy-binding "$RESET_JOB" "${COMMON[@]}" \
  --member "serviceAccount:$SA_SCHEDULER" --role roles/run.invoker >/dev/null
RUN_URI="https://run.googleapis.com/v2/projects/${GCP_PROJECT_ID}/locations/${GCP_REGION}/jobs/${RESET_JOB}:run"
SCHEDULE_ARGS=(--location "$GCP_REGION" --project "$GCP_PROJECT_ID" --schedule "$RESET_SCHEDULE"
  --time-zone "$RESET_TIME_ZONE" --uri "$RUN_URI" --http-method POST
  --oauth-service-account-email "$SA_SCHEDULER")
if gcloud scheduler jobs describe "$RESET_JOB" --location "$GCP_REGION" --project "$GCP_PROJECT_ID" >/dev/null 2>&1
then
  gcloud scheduler jobs update http "$RESET_JOB" "${SCHEDULE_ARGS[@]}" --quiet
else
  gcloud scheduler jobs create http "$RESET_JOB" "${SCHEDULE_ARGS[@]}" --quiet
fi

cat <<OUT

Deployed ${TAG}
  API     ${API_URL}
  Policy  ${POLICY_URL}/.well-known/agent-card.json
  Reset   ${RESET_SCHEDULE} (${RESET_TIME_ZONE}); run now: gcloud run jobs execute ${RESET_JOB} --region ${GCP_REGION}
Check:   infra/smoke.sh ${API_URL}
OUT
