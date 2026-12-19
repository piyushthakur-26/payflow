#!/usr/bin/env bash
# One-time GCP setup for PayFlow. Safe to run again: every step checks before it creates.
#   GCP_PROJECT_ID=my-project GITHUB_REPO=owner/payflow infra/gcp/bootstrap.sh
# Optional: BILLING_ACCOUNT_ID=XXXXXX-XXXXXX-XXXXXX adds a ₹500 budget alert (BUDGET_AMOUNT to change it).
#
# Creates: the Artifact Registry repository, the uploads bucket with a one-day lifecycle on uploads/, four service
# accounts, the IAM bindings each needs, and Workload Identity Federation so GitHub Actions can deploy without a
# key file.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
: "${GITHUB_REPO:?set GITHUB_REPO to owner/name of the GitHub repository}"

gcloud config set project "$GCP_PROJECT_ID" >/dev/null
NUMBER="$(project_number)"

log "Enabling APIs"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
  cloudscheduler.googleapis.com iamcredentials.googleapis.com sts.googleapis.com storage.googleapis.com \
  billingbudgets.googleapis.com

log "Artifact Registry: $AR_REPO"
if ! gcloud artifacts repositories describe "$AR_REPO" --location "$GCP_REGION" >/dev/null 2>&1; then
  gcloud artifacts repositories create "$AR_REPO" --repository-format docker --location "$GCP_REGION" \
    --description "PayFlow images"
fi
# The free tier covers 0.5 GB: keep the last few images, delete the rest.
gcloud artifacts repositories set-cleanup-policies "$AR_REPO" --location "$GCP_REGION" \
  --policy infra/gcp/ar-cleanup.json --no-dry-run >/dev/null

log "Bucket: gs://$GCS_BUCKET_NAME"
if ! gcloud storage buckets describe "gs://$GCS_BUCKET_NAME" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$GCS_BUCKET_NAME" --location "$GCP_REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi
# Visitors' uploads are deleted after a day; nothing else is stored in the bucket.
gcloud storage buckets update "gs://$GCS_BUCKET_NAME" --lifecycle-file infra/gcp/gcs-lifecycle.json

log "Service accounts"
for sa in payflow-api payflow-policy payflow-scheduler payflow-deployer; do
  if ! gcloud iam service-accounts describe "${sa}@${GCP_PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1; then
    gcloud iam service-accounts create "$sa" --display-name "$sa"
  fi
done

log "IAM: the API reads and writes uploads"
gcloud storage buckets add-iam-policy-binding "gs://$GCS_BUCKET_NAME" \
  --member "serviceAccount:$SA_API" --role roles/storage.objectUser >/dev/null

log "IAM: the deployer pushes images, deploys services and jobs, and runs them as their service accounts"
for role in roles/run.admin roles/cloudscheduler.admin; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" --member "serviceAccount:$SA_DEPLOYER" \
    --role "$role" --condition None >/dev/null
done
gcloud artifacts repositories add-iam-policy-binding "$AR_REPO" --location "$GCP_REGION" \
  --member "serviceAccount:$SA_DEPLOYER" --role roles/artifactregistry.writer >/dev/null
for sa in "$SA_API" "$SA_POLICY" "$SA_SCHEDULER"; do
  gcloud iam service-accounts add-iam-policy-binding "$sa" --member "serviceAccount:$SA_DEPLOYER" \
    --role roles/iam.serviceAccountUser >/dev/null
done

log "Workload Identity Federation for $GITHUB_REPO"
if ! gcloud iam workload-identity-pools describe github --location global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create github --location global --display-name "GitHub Actions"
fi
if ! gcloud iam workload-identity-pools providers describe github --location global \
  --workload-identity-pool github >/dev/null 2>&1; then
  # Only tokens issued to this one repository are accepted.
  gcloud iam workload-identity-pools providers create-oidc github --location global \
    --workload-identity-pool github --display-name "GitHub" \
    --issuer-uri https://token.actions.githubusercontent.com \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "assertion.repository == '${GITHUB_REPO}'"
fi
POOL="projects/${NUMBER}/locations/global/workloadIdentityPools/github"
gcloud iam service-accounts add-iam-policy-binding "$SA_DEPLOYER" --role roles/iam.workloadIdentityUser \
  --member "principalSet://iam.googleapis.com/${POOL}/attribute.repository/${GITHUB_REPO}" >/dev/null

if [[ -n "${BILLING_ACCOUNT_ID:-}" ]]; then
  log "Budget alert"
  budgets="$(gcloud billing budgets list --billing-account "$BILLING_ACCOUNT_ID" --format 'value(displayName)')"
  if ! grep -qx payflow <<<"$budgets"; then
    # The amount is in the billing account's currency (INR for an Indian account).
    gcloud billing budgets create --billing-account "$BILLING_ACCOUNT_ID" --display-name payflow \
      --budget-amount "${BUDGET_AMOUNT:-500}" --filter-projects "projects/${GCP_PROJECT_ID}" \
      --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0
  fi
fi

cat <<OUT

Done. Add these to the GitHub repository (Settings > Secrets and variables > Actions > Variables):
  GCP_PROJECT_ID            = ${GCP_PROJECT_ID}
  GCP_PROJECT_NUMBER        = ${NUMBER}
  GCP_REGION                = ${GCP_REGION}
  GCP_WIF_PROVIDER          = ${POOL}/providers/github
  GCP_DEPLOY_SERVICE_ACCOUNT= ${SA_DEPLOYER}
  WEB_ORIGIN                = https://<your-vercel-domain>
Next: infra/gcp/secrets.sh, then infra/gcp/deploy.sh (or push a v* tag).
OUT
