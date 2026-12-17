import fs from "node:fs";
import path from "node:path";
import { type Page, expect, test } from "@playwright/test";

// Browser QA on genuine audit data. Runs only when REALDATA=1, after the
// real-site validation has audited public websites into the database (see
// .github/workflows/nvidia-smoke-test.yml, suite "validation"). The answers in
// those runs come from a real NVIDIA model without web search, so every page
// must label them "Model only" and must never call them simulated or observed.
const API = process.env.E2E_API_URL ?? "http://localhost:8000/api";
const OUT = process.env.REALDATA_SHOTS ?? "test-results/realdata";

test.skip(process.env.REALDATA !== "1", "set REALDATA=1 after a real-site validation run");

type Proj = { id: number; name: string; website_url: string; last_run: { id: number; status: string } | null };

async function projects(request: import("@playwright/test").APIRequestContext): Promise<Proj[]> {
  const r = await request.get(`${API}/projects`);
  expect(r.ok()).toBeTruthy();
  return ((await r.json()) as Proj[]).filter((p) => p.name.endsWith("(validation)") && p.last_run?.status === "succeeded");
}

function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    if (r.url().includes("/api/") && r.status() >= 500) errors.push(`HTTP ${r.status()} ${r.url()}`);
  });
  return errors;
}

async function shot(page: Page, name: string) {
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
}

async function theme(page: import("@playwright/test").Page): Promise<string> {
  return page.evaluate(() => (document.documentElement.classList.contains("dark") ? "dark" : "light"));
}

test("every validation project shows genuine model answers with the right labels", async ({ page, request }) => {
  const list = await projects(request);
  expect(list.length, "validation projects with a succeeded run").toBeGreaterThan(0);
  const errors = watchErrors(page);
  const report: Record<string, unknown>[] = [];

  for (const p of list) {
    const base = `/projects/${p.id}`;
    const slug = p.name.replace(/\W+/g, "-").toLowerCase();
    const row: Record<string, unknown> = { project: p.name };

    await page.goto(base);
    await expect(page.getByText("Real model, no web search.").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("Simulated data.")).toHaveCount(0);
    // Phase 3: the data-origin statement is written by the application from stored metadata.
    const origin = page.getByLabel("Data origin");
    await expect(origin).toBeVisible();
    await expect(origin).toContainText("Data origin: Model only.");
    row.data_origin = (await origin.textContent())?.trim().slice(0, 200);
    // Offerings found on the site, for the owner to confirm.
    const offerings = page.getByLabel("Confirm your offerings");
    await expect(offerings).toBeVisible({ timeout: 30_000 });
    row.offerings_listed = await offerings.getByRole("checkbox").count();
    row.overview = "ok";

    await page.goto(`${base}/runs`);
    await expect(page.getByText("Model only").first()).toBeVisible();
    await expect(page.getByText("Simulated", { exact: true })).toHaveCount(0);

    await page.goto(`${base}/responses`);
    await expect(page.getByText("Model only").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("Observed", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Simulated", { exact: true })).toHaveCount(0);
    row.responses_labelled = await page.getByText("Model only").count();
    // Each mention carries its kind, and each link its verification state; "HTTP 200" alone is never "verified".
    row.mention_kinds = {
      recommended: await page.getByText("recommended", { exact: true }).count(),
      conditional: await page.getByText("recommended if…", { exact: true }).count(),
      negative: await page.getByText("advised against", { exact: true }).count(),
      descriptive: await page.getByText("mentioned only", { exact: true }).count(),
    };
    row.link_states = {
      verified: await page.getByText("verified", { exact: true }).count(),
      unsupported: await page.getByText("unsupported", { exact: true }).count(),
      broken: await page.getByText("broken link", { exact: true }).count(),
      inaccessible: await page.getByText("inaccessible", { exact: true }).count(),
      unchecked: await page.getByText("not checked", { exact: true }).count(),
    };

    await page.goto(`${base}/audit`);
    await expect(page.getByText(/GPTBot: (allowed|blocked)/).first()).toBeVisible({ timeout: 30_000 });
    row.ccbot = (await page.getByText(/CCBot: (allowed|blocked)/).first().textContent())?.trim();

    await page.goto(`${base}/analysis`);
    await expect(page.getByText("Model analysis").first()).toBeVisible();
    // Exact labels only: the model's own report text is checked by the backend, not here.
    await expect(page.getByText("Mock analysis", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Mock analysis model", { exact: true })).toHaveCount(0);

    await page.goto(`${base}/recommendations`);
    await expect(page.getByRole("heading").first()).toBeVisible();

    if (report.length < 2) {
      for (const [name, url] of [["overview", base], ["audit", `${base}/audit`], ["responses", `${base}/responses`],
        ["analysis", `${base}/analysis`], ["recommendations", `${base}/recommendations`]] as const) {
        await page.goto(url);
        await page.waitForLoadState("networkidle");
        await shot(page, `${slug}-${name}-${await theme(page)}`);
      }
    }
    report.push(row);
  }

  // Dark theme and a phone-sized screen for the first project.
  const first = list[0];
  await page.goto(`/projects/${first.id}/responses`);
  // The dashboard starts dark; the toggle gives the other theme.
  const startTheme = await theme(page);
  await page.getByRole("button", { name: /theme/i }).click();
  await page.waitForLoadState("networkidle");
  const otherTheme = await theme(page);
  await shot(page, `responses-${otherTheme}`);
  await page.goto(`/projects/${first.id}`);
  await shot(page, `overview-${otherTheme}`);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/projects/${first.id}/responses`);
  await expect(page.getByText("Model only").first()).toBeVisible({ timeout: 30_000 });
  await shot(page, `responses-mobile-${otherTheme}`);
  const layout: Record<string, unknown> = {};
  for (const sub of ["", "/audit", "/responses", "/recommendations"]) {
    await page.goto(`/projects/${first.id}${sub}`);
    await page.waitForLoadState("networkidle");
    // Measured, not asserted: wider-than-screen content means sideways scrolling on a phone.
    layout[sub || "/"] = await page.evaluate(() => ({
      scroll_width: document.documentElement.scrollWidth,
      viewport: window.innerWidth,
      theme: document.documentElement.classList.contains("dark") ? "dark" : "light",
      // The widest elements that run past the screen edge, to find the cause.
      too_wide: Array.from(document.querySelectorAll("body *"))
        .filter((el) => {
          // Skip the off-screen navigation drawer and anything hidden: only what widens the page counts.
          for (let e: Element | null = el; e; e = e.parentElement) {
            const cs = getComputedStyle(e);
            if (cs.position === "fixed" || cs.display === "none" || cs.visibility === "hidden") return false;
          }
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.left < window.innerWidth;
        })
        .map((el) => ({ el, right: el.getBoundingClientRect().right }))
        .filter((x) => x.right > window.innerWidth + 1)
        .sort((a, b) => b.right - a.right)
        .slice(0, 3)
        .map((x) => `${x.el.tagName.toLowerCase()}.${String(x.el.className).slice(0, 60)} right=${Math.round(x.right)} "${(x.el.textContent || "").trim().slice(0, 40)}"`),
    }));
  }
  await shot(page, `recommendations-mobile-${otherTheme}`);
  await page.getByRole("button", { name: /theme/i }).click();
  await page.waitForLoadState("networkidle");
  await shot(page, `recommendations-mobile-${await theme(page)}`);
  layout.themes = { start: startTheme, after_toggle: otherTheme, after_second_toggle: await theme(page) };

  // A run where one real provider failed every request: its failed answers
  // must not carry a data label, and the run must still read "Model only".
  const all = (await (await request.get(`${API}/projects`)).json()) as Proj[];
  const fault = all.find((p) => p.name.endsWith("(fault test)"));
  if (fault) {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(`/projects/${fault.id}/responses`);
    await expect(page.getByText("request failed").first()).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("Observed", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Model only").first()).toBeVisible();
    await shot(page, "fault-test-responses");
    report.push({ project: fault.name, failed_answers_labelled: await page.getByText("request failed").count() });
  }

  fs.mkdirSync(OUT, { recursive: true });
  fs.writeFileSync(path.join(OUT, "report.json"), JSON.stringify({ projects: report, mobile_dark_layout: layout, errors }, null, 1));
  expect(errors, errors.join("\n")).toEqual([]);
});
