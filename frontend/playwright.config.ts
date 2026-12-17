import { defineConfig, devices } from "@playwright/test";

// Expects the API (with the demo site) and the web app to be running already,
// as in docker compose or the CI e2e job. Set E2E_BASE_URL to point elsewhere.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  retries: 0,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
