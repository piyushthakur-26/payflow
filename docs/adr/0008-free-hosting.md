# 8. Free hosting for the live demo: one container on Render

Status: accepted

## Context
The plan was Cloud Run for the API and the policy service, as two services that scale to zero. Cloud Run needs a
billing account even inside its free tier, and the demo should cost nothing and need no payment card. The free
container hosts that need no card come with limits: Render's free plan gives a workspace 750 instance-hours a
month, sleeps a service after 15 minutes without traffic, takes about a minute to wake it, wipes the disk on every
restart and has no scheduled jobs. A portfolio link that takes a minute to load, or loses an uploaded invoice,
works against the project.

## Decision
- The API and the policy service run in one Render web service (`infra/docker/single.Dockerfile`) as two
  processes. The API still calls the policy service over A2A with the bearer token, on loopback. 750 hours covers
  one service running all month.
- An uptime monitor calls `/ping` every 5 minutes so the service never sleeps. `/ping` does not query the database,
  so Neon (100 compute-hours a month on its free plan) can still suspend when nobody is using the app.
- Uploads are stored in Postgres (`FILE_STORAGE=postgres`), migrations run when the container starts, and the
  nightly reset is a scheduled GitHub Actions workflow.
- Render deploys a commit only after GitHub CI passes on it (`autoDeployTrigger: checksPass`), and CI runs the
  single-container image with the same smoke test as the separate containers.

## Consequences
- The A2A boundary is a process boundary rather than a network one in the live demo. The contract, the token check
  and the fail-closed behaviour are unchanged, and Docker Compose and the Cloud Run setup
  ([deployment-cloud-run.md](../deployment-cloud-run.md)) still run the policy service on its own.
- A free instance has a tenth of a CPU, so a run is slower than on a laptop; most of its time is the model call.
- The keep-alive depends on an outside monitor. If it stops, the demo still works but the first visit after a quiet
  spell waits for the container to start; the web app shows a "waking up" notice after 2.5 seconds.
