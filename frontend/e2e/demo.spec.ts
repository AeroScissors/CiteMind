import { expect, test } from "@playwright/test";

const DEMO = process.env.DEMO_SITE_URL ?? "http://127.0.0.1:8765/";

test("demo workflow: onboard, watch the run, review evidence and approve", async ({ page }) => {
  await page.goto("/onboarding");
  await page.getByLabel("Website address").fill(DEMO);
  await page.getByLabel("Brand name").fill("Northwind Cycle Works");
  await page.getByLabel("What the business does").fill("Fictional bicycle repair workshop in Leeds (demo data)");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Create project and start audit" }).click();

  await expect(page).toHaveURL(/\/runs\/\d+$/);
  await expect(page.getByText("Agent plan")).toBeVisible();
  await expect(page.getByText(/Simulated data/).first()).toBeVisible();
  await expect(page.getByText("succeeded").first()).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("Planned audit workflow with 13 steps")).toBeVisible();

  await page.getByRole("link", { name: "View metrics" }).click();
  await expect(page.getByText("Brand mention rate").first()).toBeVisible();

  await page.getByRole("link", { name: "Website audit" }).click();
  await expect(page.getByText(/GPTBot: blocked/)).toBeVisible();

  await page.getByRole("link", { name: "AI responses" }).click();
  await expect(page.getByText(/Citations \(/).first()).toBeVisible();
  await page.getByText("Raw evidence").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByRole("link", { name: "Recommendations" }).click();
  await page.getByRole("button", { name: "Approve and start experiment" }).first().click();
  await page.getByRole("link", { name: "Experiments" }).click();
  await expect(page.getByRole("button", { name: "Mark as implemented" }).first()).toBeVisible();

  await page.getByRole("button", { name: /theme/i }).click();
});
