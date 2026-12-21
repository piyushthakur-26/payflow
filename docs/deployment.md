# Deployment

The live demo runs on free plans that need no payment card: Render for the API and the policy service, Neon for
Postgres, Vercel for the web app, and GitHub Actions for the nightly reset. To run the services separately on
Google Cloud Run instead (needs billing), see [deployment-cloud-run.md](deployment-cloud-run.md).

| Piece | Where | Notes |
|---|---|---|
| Web app (`frontend/`) | Vercel | Static pages; the browser calls the API |
| API + policy service | Render web service `payflow-api`, Singapore | One container, two processes (below) |
| Database | Neon, AWS Singapore | Business tables, LangGraph checkpoints, run history, uploads |
| Nightly reset | GitHub Actions, `demo-reset.yml` | 03:30 IST |
| Keep-alive | an uptime monitor, plus `keep-warm.yml` | pings `/ping` every 5 minutes |

## Why it is shaped like this

- **One container, two processes.** Render's free plan gives a workspace 750 instance-hours a month: one service
  running all month, not two. So `infra/docker/single.Dockerfile` runs the policy service on `127.0.0.1:8001` and
  the API next to it. They are still separate processes that talk A2A over HTTP with the bearer token; only the
  network hop is gone. If either process exits, the container exits and Render restarts it. Docker Compose and
  the Cloud Run setup run them as separate containers.
- **Awake all the time.** A free Render service sleeps after 15 minutes without traffic and takes about a minute
  to wake, too slow for someone opening the link from a CV. An uptime monitor calls `/ping` every 5 minutes.
  `/ping` does not touch the database, so Neon can still suspend when nobody is using the app (its free plan has
  100 compute-hours a month, about 13 hours a day at the smallest size). Neon wakes in well under a second.
- **Uploads in Postgres.** Render's disk is wiped on every restart and deploy, so uploads live in the
  `stored_files` table (`FILE_STORAGE=postgres`). They are at most 5 MB, and the nightly reset clears them.
- **Migrations at start.** The free plan has no pre-deploy step, so the container runs
  `alembic upgrade head` and `seed --if-empty` before starting. There is only ever one instance, so nothing races.
- **Deploys after CI.** `render.yaml` sets `autoDeployTrigger: checksPass`: Render builds a commit on `main` only
  after the GitHub checks (tests, eval gate, Docker smoke tests including this single-container image) pass, and
  only when backend files changed.

## What you need

- Accounts on Neon, Render and Vercel (Render and Vercel can use your GitHub login). An uptime monitor such as
  UptimeRobot or cron-job.org; both have free plans.
- `.env.production` in the repository root (git-ignored), with:

| Variable | What it is |
|---|---|
| `DATABASE_URL` | Neon connection string for the owner role (direct, not `-pooler`) |
| `DATABASE_URL_READONLY` | Same host, role `payflow_reader`, password `READER_DB_PASSWORD` |
| `READER_DB_PASSWORD` | Password the first migration gives `payflow_reader` (`openssl rand -hex 24`) |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Model providers |
| `A2A_SHARED_TOKEN`, `MCP_AUTH_TOKEN`, `APP_SECRET_KEY` | `openssl rand -hex 32` each |

In production the API and the policy service refuse to start if a token is a development value or shorter than 24
characters, if the model provider is `fake`, or if the policy URL is neither https nor on the same machine.

## 1. Neon

Create a project on Postgres 17 in AWS Singapore. Copy the owner role's direct connection string (not the
`-pooler` one) as `DATABASE_URL`, and build `DATABASE_URL_READONLY` from it:
`postgresql://payflow_reader:<READER_DB_PASSWORD>@<host>/<database>?sslmode=require`. The role itself is created
by the first migration when the API starts.

## 2. Render

New → Blueprint → this repository. Render reads `render.yaml` and asks for each value marked `sync: false`; paste
them from `.env.production`. For now set `ALLOWED_ORIGINS` to the Vercel domain you will use (it can be changed
later) and `TRUSTED_PROXY_HOPS` to `3` (see below). The first build takes a few minutes; the service is at
`https://payflow-api.onrender.com` (Render adds a suffix if the name is taken).

Check it:

```bash
infra/smoke.sh https://payflow-api.onrender.com
```

### Client addresses

The rate limiter keys on the caller's address, taken `TRUSTED_PROXY_HOPS` entries from the right of
`X-Forwarded-For`; anything further left was written by the client. Render does not document how many entries its
proxies add, so measure it. Each request log line has `forwarded_for`, the number of entries (never the addresses):

```bash
curl -s https://payflow-api.onrender.com/samples > /dev/null
curl -s -H "X-Forwarded-For: 203.0.113.9" https://payflow-api.onrender.com/samples > /dev/null
```

In Render's logs, the first request's `forwarded_for` is the number of entries that arrive for a plain request
(the client's address plus one per proxy): set `TRUSTED_PROXY_HOPS` to it. The second request should show one more,
which confirms the proxies append rather than replace. Measured on Render in December 2026: 3 and 4, so
`TRUSTED_PROXY_HOPS=3`.

## 3. Vercel

Import the repository with **Root Directory** `frontend`. Environment variables:

- `NEXT_PUBLIC_API_URL` = the Render URL
- `NEXT_PUBLIC_SITE_URL` = the Vercel domain

`NEXT_PUBLIC_*` values are built into the pages, so redeploy after changing them. Then make sure the Render
service's `ALLOWED_ORIGINS` is exactly the Vercel domain.

## 4. Keep-alive

Add an HTTP monitor for `https://payflow-api.onrender.com/ping` every 5 minutes in UptimeRobot or cron-job.org.
As a backup, set the repository variable `API_URL` to the same base URL: `keep-warm.yml` then pings it every 5
minutes too. GitHub can delay scheduled runs by many minutes at busy times, which is why it is the backup.

## 5. Nightly reset

Repository settings → Environments → `production` → secrets `DATABASE_URL`, `DATABASE_URL_READONLY`,
`GEMINI_API_KEY`, `GROQ_API_KEY`; then the repository variable `DEMO_RESET` = `true`. Run it once by hand from
Actions → Reset the demo, so the dashboard has data straight away.

## Running it

- **Logs:** the Render dashboard, or the Render API. JSON lines; account numbers, GSTINs, PANs and emails are
  masked.
- **Roll back:** Render dashboard → the service → Events → redeploy an earlier deploy. Migrations only add, so an
  older build runs against a newer schema.
- **Model spend:** uploads stop once the day's estimated model cost reaches `DAILY_LLM_BUDGET_INR` (₹200).
  Samples keep working past the cap only if their answers are recorded (`python -m backend.app.samples --record`).
- **Take it offline:** suspend the service in Render.

## Limits of the free setup

- **CPU.** A free Render instance has a tenth of a CPU. Reading PDFs and running the rules is light, and most of
  an invoice's time is waiting for the model, but a run is noticeably slower than on a laptop.
- **Memory.** 512 MB. Both processes together use about 270 MB.
- **Neon compute.** 100 compute-hours a month. With the keep-alive not touching the database, it is spent only
  while people use the app: checked on the live setup, the compute suspended five minutes after the last query
  while the API kept its pooled connections open. If the hours run out, the database is off until the next month.
- **Bandwidth.** Render's free plan includes a few GB a month; the app serves JSON and small PDFs.
- **One region.** Render and Neon are both in Singapore, so the database round trips stay short.
