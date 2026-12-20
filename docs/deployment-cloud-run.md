# Deployment on Google Cloud Run

An alternative to the free hosting the live demo uses ([deployment.md](deployment.md)). Cloud Run needs a billing
account, even within its free tier. In return the API and the policy service run as separate services, uploads go
to a bucket, migrations and the daily reset run as Cloud Run jobs, and deploys are triggered by a version tag. The
scripts here were checked with a stubbed `gcloud`, shellcheck and actionlint, not against a live project.

The web app is on Vercel and Postgres on Neon, as in the free setup. Langfuse tracing is optional.

| Piece | Where | Scales to zero | Notes |
|---|---|---|---|
| Web app (`frontend/`) | Vercel | yes | Static pages plus client-side calls to the API |
| API + agents (`payflow-api`) | Cloud Run, asia-south1 | yes | FastAPI, LangGraph, MCP at `/mcp` |
| Policy service (`payflow-policy`) | Cloud Run | yes | A2A, bearer token, no database access |
| Migrations (`payflow-migrate`) | Cloud Run job | n/a | Runs on every deploy before the services change |
| Daily reset (`payflow-reset`) | Cloud Run job + Cloud Scheduler | n/a | 03:30 IST: wipes visitor activity, reloads the ERP, processes the samples |
| Database | Neon (Postgres 17) | yes | Business tables, LangGraph checkpoints, run history |
| Uploads | Cloud Storage | n/a | `uploads/` objects are deleted after one day |
| Images | Artifact Registry | n/a | Keeps the last three versions |

Everything in `infra/gcp/` is safe to run more than once.

## Before you start

- A Google Cloud project with billing turned on (the free tier needs a billing account), and the `gcloud` CLI
  logged in as an owner of that project: `gcloud auth login`.
- A Neon account, a Vercel account, and optionally a Langfuse account.
- The repository on GitHub, so the deploy workflow can run.
- Values for the secrets below. Keep them in a local `.env.production`; the `.env.*` pattern in `.gitignore` keeps
  it out of git. Generate tokens with `openssl rand -hex 32`.

| Variable | Used by | What it is |
|---|---|---|
| `DATABASE_URL` | API, jobs | Neon connection string for the owner role |
| `DATABASE_URL_READONLY` | API, reset job | Same host, role `payflow_reader`, password `READER_DB_PASSWORD` |
| `READER_DB_PASSWORD` | migrate job | Password the first migration gives `payflow_reader` |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | API, reset job | Model providers (Google AI Studio, Groq) |
| `A2A_SHARED_TOKEN` | API, policy | Bearer token between the coordinator and the policy service |
| `MCP_AUTH_TOKEN` | API | Bearer token for outside MCP clients on `/mcp` |
| `APP_SECRET_KEY` | API | Signs approver sessions |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | API, policy | Optional tracing |

In production the API and the policy service refuse to start if a token is a development value or shorter than 24
characters, if the model provider is `fake`, or if the policy URL is not https.

## 1. Neon

1. Create a project with Postgres 17, in the region closest to Cloud Run's `asia-south1`.
2. Copy the connection string for the default owner role. Use the direct one, not the `-pooler` host: the
   migrations need a session, and the API keeps only a few connections. That is `DATABASE_URL`.
3. Pick `READER_DB_PASSWORD` (`openssl rand -hex 24`). Neon checks the strength of passwords set through SQL, so
   use a random one. Build `DATABASE_URL_READONLY` from the same host:
   `postgresql://payflow_reader:<READER_DB_PASSWORD>@<host>/<database>?sslmode=require`.

The tables, the read-only role and the seeded ERP data are created by the `payflow-migrate` job on the first
deploy. To do it from your machine instead:

```bash
set -a; source .env.production; set +a
env -u VIRTUAL_ENV uv run alembic -c backend/db/alembic.ini upgrade head
env -u VIRTUAL_ENV uv run python -m backend.db.seed --if-empty
```

The checkpointer uses a small connection pool that tests each connection before use, because Neon suspends an idle
compute after a few minutes while a Cloud Run instance can live longer than that.

## 2. Vercel (first, so the API knows its web origin)

1. Import the GitHub repository. Set **Root Directory** to `frontend`. The framework is detected as Next.js.
2. Note the production domain, e.g. `https://payflow.vercel.app`. This is `WEB_ORIGIN`.
3. Environment variables (Production):
   - `NEXT_PUBLIC_API_URL` = `https://payflow-api-<project-number>.asia-south1.run.app`
   - `NEXT_PUBLIC_SITE_URL` = the Vercel domain

   Cloud Run's URL is fixed by the service name, project number and region, so it is known before the first
   deploy. `gcloud projects describe <project-id> --format='value(projectNumber)'` gives the number.
   `NEXT_PUBLIC_*` values are built into the pages, so redeploy on Vercel after changing them.

Pages work before the API exists; they show the API as unreachable until it is deployed.

## 3. Google Cloud: one-time setup

```bash
GCP_PROJECT_ID=<project-id> GITHUB_REPO=<owner>/payflow BILLING_ACCOUNT_ID=<billing-account-id> \
  infra/gcp/bootstrap.sh
```

It enables the APIs and creates:

- the Artifact Registry repository `payflow`, with a cleanup policy;
- the bucket `<project-id>-payflow-uploads`, private, with the one-day rule in `infra/gcp/gcs-lifecycle.json`;
- service accounts `payflow-api`, `payflow-policy`, `payflow-scheduler` and `payflow-deployer`, each with only what it
  needs;
- a Workload Identity Federation pool that accepts GitHub's OIDC tokens from this one repository, so the deploy
  workflow needs no key file;
- a budget named `payflow` of ₹500 with alerts at 50%, 90% and 100%, if `BILLING_ACCOUNT_ID` is set
  (`gcloud billing accounts list`).

It ends by printing the GitHub variables for step 5.

## 4. Secrets

```bash
set -a; source .env.production; set +a
GCP_PROJECT_ID=<project-id> infra/gcp/secrets.sh
```

Values go to Secret Manager on stdin; they never appear as arguments or in output. Unset variables are skipped, so
the same command rotates a single secret. Each service account can read only the secrets it uses. Services read
`:latest` when an instance starts, so after a rotation redeploy (or wait for new instances).

## 5. GitHub

Repository **Settings → Secrets and variables → Actions → Variables** (variables, not secrets: none of these is
sensitive):

| Variable | Value |
|---|---|
| `GCP_PROJECT_ID` | project id |
| `GCP_PROJECT_NUMBER` | printed by bootstrap |
| `GCP_REGION` | `asia-south1` |
| `GCP_WIF_PROVIDER` | printed by bootstrap |
| `GCP_DEPLOY_SERVICE_ACCOUNT` | `payflow-deployer@<project-id>.iam.gserviceaccount.com` |
| `WEB_ORIGIN` | the Vercel domain; several origins can be comma-separated |
| `USE_LANGFUSE` | `false` if you did not store Langfuse keys |

The workflow runs in a GitHub environment named `production`; add a required reviewer there if you want to approve
each deploy.

## 6. Deploy

Push a version tag, or run **Actions → Deploy → Run workflow**:

```bash
git tag -a v1.0.0 -m "v1.0.0" && git push origin v1.0.0
```

`.github/workflows/deploy.yml`:

1. runs all of CI (lint, types, tests, evals gate, frontend, Playwright, Docker smoke test);
2. builds the `api` and `policy` images and pushes them to Artifact Registry, tagged with the commit SHA (and the
   version tag);
3. runs `infra/gcp/deploy.sh <sha>`: the migrate job, then the policy service, then the API, then the reset job
   and its schedule;
4. runs `infra/smoke.sh` against the live API: the bank-change sample must come back held for
   `BANK_DETAILS_CHANGED`, which needs the model, the ERP, the A2A call and the rules all working.

To deploy from your machine instead (images already pushed):

```bash
GCP_PROJECT_ID=<project-id> WEB_ORIGIN=https://payflow.vercel.app infra/gcp/deploy.sh <tag>
```

### Service settings

| | API | Policy |
|---|---|---|
| Instances | 0 to 2 | 0 to 2 |
| CPU / memory | 1 / 1 GiB (PDF rendering) | 1 / 512 MiB |
| Concurrency | 20 | 40 |
| Request timeout | 300 s: a streamed run keeps the request open while the models work | 60 s |
| Public | yes, rate limited per client address | yes, bearer token checked by the service |

The policy service is public at the network level because Cloud Run's own IAM check uses the `Authorization`
header, which here carries the A2A token. Its agent card advertises `POLICY_AGENT_URL`, and the A2A client follows
the card, so both services get the same URL from `deploy.sh`.

`TRUSTED_PROXY_HOPS=1`: Cloud Run's front end appends the caller's address to `X-Forwarded-For`, and the rate
limiter takes the address that many entries from the right. Anything further left was sent by the client. Behind an
external HTTPS load balancer it would be 2.

## 7. Check it

```bash
infra/smoke.sh https://payflow-api-<number>.asia-south1.run.app https://payflow.vercel.app
curl -s https://payflow-policy-<number>.asia-south1.run.app/.well-known/agent-card.json | head
gcloud run jobs execute payflow-reset --region asia-south1 --wait   # fill the dashboard now instead of at 03:30
```

Then open the site, process the three samples on the landing page, and approve the bank-change invoice from
**Approvals** as one of the demo approvers.

## Running it

- **Logs:** `gcloud run services logs read payflow-api --region asia-south1 --limit 50`. Logs are JSON;
  account numbers, GSTINs, PANs and emails are masked.
- **Traces:** Langfuse, one trace per invoice run; the run id is on the invoice page.
- **Roll back:** `gcloud run revisions list --service payflow-api --region asia-south1`, then
  `gcloud run services update-traffic payflow-api --region asia-south1 --to-revisions <revision>=100`. Migrations
  only add, so an older API revision runs against a newer schema.
- **Take the demo offline:** `gcloud run services remove-iam-policy-binding payflow-api --region asia-south1
  --member allUsers --role roles/run.invoker`.
- **Model spend:** the API stops taking uploads once the day's estimated model cost reaches
  `DAILY_LLM_BUDGET_INR` (₹200 by default). The samples keep working past the cap only if their model answers are
  recorded (`python -m backend.app.samples --record`, committed under `backend/samples/recordings/`); until then
  they count against it too.

## Cost

With scale-to-zero and light demo traffic this stays inside free tiers, apart from a few rupees a month:

- **Cloud Run:** 2 million requests and 180,000 vCPU-seconds a month free.
- **Artifact Registry:** 0.5 GB free. The cleanup policy keeps three versions of each image.
- **Secret Manager:** six active secret versions free. There are about ten secrets, so expect a few rupees a month.
  Rotating adds versions; destroy old ones with `gcloud secrets versions destroy <n> --secret <name>`.
- **Cloud Storage:** uploads are at most 5 MB each and are deleted after a day. The always-free storage is in US
  regions only, so this costs a little.
- **Cloud Scheduler:** three jobs per billing account free; this uses one.
- **Neon, Vercel Hobby, Langfuse Hobby:** free plans.

The ₹500 budget alert is there to catch anything unexpected.

## Known trade-offs

- **Cold starts.** With no minimum instances, the first request after a quiet spell waits for both containers and
  the Neon compute to start. The web app shows a "waking up" notice after 2.5 seconds instead of looking stuck.
- **Runs after a disconnect.** If a visitor closes the tab mid-run, the API finishes the run in the background.
  Cloud Run throttles CPU outside requests, so that run may pause until the next request. On startup the API resumes
  any run stuck in processing from its last checkpoint, so nothing is lost; it can just finish late.
  `--no-cpu-throttling` avoids this at a cost.
- **One region.** Cloud Run in Mumbai and Neon in the nearest region it offers. Each invoice run makes a few dozen
  database round trips, so the distance between them shows up in the timings.
