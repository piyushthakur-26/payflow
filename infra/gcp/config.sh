# shellcheck shell=bash disable=SC2034  # sourced: the variables are used by the scripts that source it
# Shared names for the GCP scripts. Sourced, not run. Override any of these in the environment.
# Only GCP_PROJECT_ID is required; everything else has a default.

: "${GCP_PROJECT_ID:?set GCP_PROJECT_ID (gcloud projects list)}"
GCP_REGION="${GCP_REGION:-asia-south1}"
AR_REPO="${AR_REPO:-payflow}"
REGISTRY="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${AR_REPO}"

API_SERVICE="${API_SERVICE:-payflow-api}"
POLICY_SERVICE="${POLICY_SERVICE:-payflow-policy}"
MIGRATE_JOB="${MIGRATE_JOB:-payflow-migrate}"
RESET_JOB="${RESET_JOB:-payflow-reset}"
RESET_SCHEDULE="${RESET_SCHEDULE:-30 3 * * *}"   # 03:30 IST, when nobody is looking at the demo
RESET_TIME_ZONE="${RESET_TIME_ZONE:-Asia/Kolkata}"
GCS_BUCKET_NAME="${GCS_BUCKET_NAME:-${GCP_PROJECT_ID}-payflow-uploads}"

# Service accounts: one per workload, so each holds only the secrets it reads.
SA_API="payflow-api@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
SA_POLICY="payflow-policy@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
SA_SCHEDULER="payflow-scheduler@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
SA_DEPLOYER="payflow-deployer@${GCP_PROJECT_ID}.iam.gserviceaccount.com"

# Secrets in Secret Manager. Each name is also the environment variable the service reads.
API_SECRETS=(DATABASE_URL DATABASE_URL_READONLY GEMINI_API_KEY GROQ_API_KEY A2A_SHARED_TOKEN MCP_AUTH_TOKEN
  APP_SECRET_KEY)
POLICY_SECRETS=(A2A_SHARED_TOKEN)
MIGRATE_SECRETS=(DATABASE_URL READER_DB_PASSWORD)
LANGFUSE_SECRETS=(LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY)

# GCP_PROJECT_NUMBER saves a lookup the deploy service account has no permission for.
project_number() {
  if [[ -n "${GCP_PROJECT_NUMBER:-}" ]]; then
    echo "$GCP_PROJECT_NUMBER"
  else
    gcloud projects describe "$GCP_PROJECT_ID" --format='value(projectNumber)'
  fi
}

# Cloud Run's deterministic URL. The policy service must advertise the same URL the API calls (the A2A client
# follows the agent card), and this one is known before the first deploy.
service_url() {
  echo "https://${1}-$(project_number).${GCP_REGION}.run.app"
}

# "--set-secrets" value: NAME=NAME:latest,...
secret_refs() {
  local out="" name
  for name in "$@"; do out+="${out:+,}${name}=${name}:latest"; done
  echo "$out"
}

langfuse_enabled() {
  [[ "${USE_LANGFUSE:-true}" == "true" ]]
}

log() { printf '\033[1m==> %s\033[0m\n' "$*"; }
