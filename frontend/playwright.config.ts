import { defineConfig, devices } from "@playwright/test";

// The suite starts its own stack on separate ports (so it never collides with `make dev`): the policy service and
// the API with the offline fake model, and a production build of the web app pointed at that API.
// Postgres must be running, migrated and seeded (`make db seed`).
const API = 8100;
const POLICY = 8101;
const WEB = 3100;
const ROOT = "..";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false, // the tests share one database and approval inbox
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    {
      command: `cd ${ROOT} && uv run uvicorn policy_agent.server:app --port ${POLICY}`,
      url: `http://localhost:${POLICY}/.well-known/agent-card.json`,
      // the agent card advertises this URL and the API's A2A client follows the card, so it must match the port
      env: { LLM_PROVIDER: "fake", POLICY_AGENT_URL: `http://localhost:${POLICY}` },
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: `cd ${ROOT} && uv run python -m backend.app`,
      url: `http://localhost:${API}/health`,
      env: {
        PORT: String(API),
        LLM_PROVIDER: "fake",
        POLICY_AGENT_URL: `http://localhost:${POLICY}`,
        ALLOWED_ORIGINS: `http://localhost:${WEB}`,
        // the suite processes more samples than the public per-address limit allows
        RATE_LIMIT_PROCESS: "200/minute",
        LANGFUSE_PUBLIC_KEY: "",
        LANGFUSE_SECRET_KEY: "",
      },
      reuseExistingServer: !process.env.CI,
      timeout: 90_000,
    },
    {
      command: `npm run build && npx next start -p ${WEB}`,
      url: `http://localhost:${WEB}`,
      env: { NEXT_PUBLIC_API_URL: `http://localhost:${API}` },
      reuseExistingServer: !process.env.CI,
      timeout: 240_000,
    },
  ],
});
