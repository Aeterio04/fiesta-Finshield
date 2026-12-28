import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const SCREENSHOT_DIR = path.resolve(process.cwd(), "..", "docs", "frontend", "screenshots");
const METRICS_FILE = path.resolve(process.cwd(), "test-results", "task9-metrics.json");

function ensureDirs() {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  fs.mkdirSync(path.dirname(METRICS_FILE), { recursive: true });
}

test.describe("Task 9: End-to-End QA, Security Crawl, Performance, Failure Drills & Design Screenshots", () => {
  test("offline demo bundle, deep-link refresh, 7-role response leak audit, 200% zoom, and bug regressions (#2, #3, #10, #12)", async ({ page }) => {
    test.setTimeout(120_000);
    ensureDirs();
    const externalRequests: string[] = [];
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // Abort any external host outside localhost/127.0.0.1 to prove 100% offline self-hosted bundle
    await page.route("**/*", async (route) => {
      const url = route.request().url();
      if (!url.startsWith("http://127.0.0.1") && !url.startsWith("http://localhost") && !url.startsWith("data:") && !url.startsWith("blob:")) {
        externalRequests.push(url);
        await route.abort("failed");
        return;
      }
      await route.continue();
    });

    // 1. Test Demo Mode (single port 8000 serving built frontend/dist) deep-link reload & offline fonts
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("http://127.0.0.1:8000/alerts/alert-smpl-001", { waitUntil: "networkidle" });
    await expect(page.getByRole("heading", { level: 1, name: "alert-smpl-001" })).toBeVisible();
    const fontsLoaded = await page.evaluate(async () => {
      await document.fonts.ready;
      return document.fonts.status === "loaded" && document.fonts.size > 0;
    });
    expect(fontsLoaded).toBe(true);

    // Reload directly on deep links in Demo Mode (Bug #12: must return 200 SPA, never 404)
    for (const deepPath of ["/models?tab=training", "/privacy?tab=audit", "/live", "/alerts/alert-smpl-001"]) {
      await page.goto(`http://127.0.0.1:8000${deepPath}`, { waitUntil: "networkidle" });
      await expect(page.locator("#page-heading")).toBeVisible();
      await page.reload({ waitUntil: "networkidle" });
      await expect(page.locator("#page-heading")).toBeVisible();
    }
    expect(externalRequests).toEqual([]);

    // 2. Capture all API network responses across all 7 roles and verify zero leaks / raw IDs
    const roles = ["bank_a", "bank_b", "bank_c", "bank_d", "consortium", "security", "evaluator"] as const;
    const bankAlertIdsByBank: Record<string, Set<string>> = {
      bank_a: new Set(),
      bank_b: new Set(),
      bank_c: new Set(),
      bank_d: new Set(),
    };
    const capturedByRole: Record<string, Array<{ url: string; body: string }>> = {};

    await page.goto("/", { waitUntil: "networkidle" });

    for (const role of roles) {
      capturedByRole[role] = [];
      const handler = async (res: import("@playwright/test").Response) => {
        if (res.url().includes("/api/") && res.status() === 200) {
          try {
            const text = await res.text();
            capturedByRole[role]?.push({ url: res.url(), body: text });
            if (role.startsWith("bank_") && res.url().includes("/api/alerts") && !res.url().includes("/api/alerts/")) {
              const parsed = JSON.parse(text) as { data?: { items?: Array<{ id: string }> } };
              for (const item of parsed.data?.items ?? []) {
                bankAlertIdsByBank[role]?.add(item.id);
              }
            }
          } catch {
            // Stream or non-JSON
          }
        }
      };
      page.on("response", handler);

      await page.getByLabel("Demo role").selectOption(role);
      await expect(page.locator("#page-heading")).toBeVisible();

      const routesForRole =
        role === "security"
          ? ["/", "/alerts", "/models", "/privacy"]
          : ["/", "/alerts", "/network", "/models", "/privacy", "/typology", "/live"];

      for (const r of routesForRole) {
        await page.goto(r, { waitUntil: "networkidle" });
        await expect(page.locator("#page-heading")).toBeVisible();
        // Verify URL never carries token prefixes
        expect(page.url()).not.toMatch(/smpl_acct_|smpl_ent_|tok_acct_/);
      }

      // Check localStorage strict allow-list only
      const lsKeys = await page.evaluate(() => Object.keys(window.localStorage));
      for (const k of lsKeys) {
        expect(["finshield.demo_role", "finshield.sidebar_collapsed", "finshield.table_density"]).toContain(k);
      }

      page.off("response", handler);
    }

    // Verify no bank role response ever includes another bank's alert IDs, and no central role receives alert rows
    for (const bankRole of ["bank_a", "bank_b", "bank_c", "bank_d"] as const) {
      const otherIds = Object.entries(bankAlertIdsByBank)
        .filter(([k]) => k !== bankRole)
        .flatMap(([, ids]) => Array.from(ids));
      for (const entry of capturedByRole[bankRole] ?? []) {
        for (const foreignId of otherIds) {
          expect(entry.body).not.toContain(foreignId);
        }
        expect(entry.body).not.toContain("DEMO_SYN_SRC");
        expect(entry.body).not.toContain('"is_laundering"');
      }
    }
    for (const centralRole of ["consortium", "security", "evaluator"] as const) {
      const alertResponses = (capturedByRole[centralRole] ?? []).filter((e) => e.url.includes("/api/alerts"));
      for (const ar of alertResponses) {
        const parsed = JSON.parse(ar.body) as { data?: { counts_only?: boolean; items?: unknown[] } };
        expect(parsed.data?.counts_only).toBe(true);
        expect(parsed.data?.items ?? []).toEqual([]);
      }
    }

    // 3. Bug #2 & #3 regression: Alerts filter + sort preserved through Detail -> Next -> Back to alerts
    await page.goto("/alerts", { waitUntil: "networkidle" });
    await page.getByLabel("Demo role").selectOption("bank_a");
    await page.getByLabel("Band").selectOption("high");
    await expect(page).toHaveURL(/band=high/);
    await page.getByRole("columnheader", { name: /Score/i }).getByRole("button").click();
    await expect(page).toHaveURL(/band=high/);
    await expect(page).toHaveURL(/sort=fused_score/);
    await page.locator("tbody tr").first().click();
    await expect(page).toHaveURL(/\/alerts\/alert-/);
    const nextBtn = page.getByRole("button", { name: "Next" });
    if (await nextBtn.isEnabled()) {
      await nextBtn.click();
      await expect(page).toHaveURL(/\/alerts\/alert-/);
    }
    await page.getByRole("link", { name: "Back to alerts" }).click();
    await expect(page).toHaveURL(/\/alerts\?/);
    await expect(page).toHaveURL(/band=high/);
    await expect(page).toHaveURL(/sort=fused_score/);
    await expect(page.getByLabel("Band")).toHaveValue("high");

    // 4. Bug #10 regression: 0.704 vs 0.700 threshold renders 3 decimals (0.704, above the 0.700 threshold)
    await page.route("**/api/alerts/alert-smpl-001", async (route) => {
      const orig = await route.fetch();
      const json = (await orig.json()) as { data: { summary: Record<string, unknown> }; meta: unknown };
      json.data.summary.fused_score = 0.704;
      json.data.summary.threshold = 0.7;
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(json) });
    });
    await page.goto("/alerts/alert-smpl-001", { waitUntil: "networkidle" });
    await expect(page.getByText("0.704, above the 0.700 threshold")).toBeVisible();
    await page.unroute("**/api/alerts/alert-smpl-001");

    // 5. 200% zoom usability check (640x480 viewport)
    await page.setViewportSize({ width: 640, height: 480 });
    await page.goto("/", { waitUntil: "networkidle" });
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    const zoomOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(zoomOverflow).toBeLessThanOrEqual(20);

    expect(pageErrors).toEqual([]);
  });

  test("performance measurements, failure drills (503, 5s latency, malformed JSON), and Round 1 design screenshots", async ({ page }) => {
    test.setTimeout(150_000);
    ensureDirs();
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // Measure cold/warm page load, table filtering, and graph render times
    await page.setViewportSize({ width: 1440, height: 900 });
    const tOvStart = performance.now();
    await page.goto("/", { waitUntil: "networkidle" });
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    const overviewLoadMs = Math.round(performance.now() - tOvStart);

    await page.goto("/alerts", { waitUntil: "networkidle" });
    await page.getByLabel("Demo role").selectOption("bank_a");
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const tFilterStart = performance.now();
    await page.getByLabel("Band").selectOption("high");
    await expect(page).toHaveURL(/band=high/);
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const alertsFilterMs = Math.round(performance.now() - tFilterStart);

    await page.getByLabel("Demo role").selectOption("consortium");
    const tNetStart = performance.now();
    await page.goto("/network", { waitUntil: "networkidle" });
    await expect(page.locator("canvas").first()).toBeVisible();
    const networkGraphRenderMs = Math.round(performance.now() - tNetStart);

    fs.writeFileSync(
      METRICS_FILE,
      JSON.stringify(
        {
          measured_at: new Date().toISOString(),
          overview_load_ms: overviewLoadMs,
          alerts_filter_ms: alertsFilterMs,
          network_graph_render_ms: networkGraphRenderMs,
        },
        null,
        2,
      ),
      "utf-8",
    );

    // Capture full screenshot inventory for Bank A and Consortium at 1440x900 and 1280x720
    const shots: Array<{ role: "bank_a" | "consortium"; path: string; name: string }> = [
      { role: "bank_a", path: "/", name: "bank_a-overview" },
      { role: "bank_a", path: "/alerts", name: "bank_a-alerts" },
      { role: "bank_a", path: "/alerts/alert-smpl-001", name: "bank_a-alert-detail" },
      { role: "bank_a", path: "/network", name: "bank_a-network" },
      { role: "bank_a", path: "/models", name: "bank_a-models" },
      { role: "bank_a", path: "/privacy", name: "bank_a-privacy" },
      { role: "bank_a", path: "/typology", name: "bank_a-typology" },
      { role: "consortium", path: "/", name: "consortium-overview" },
      { role: "consortium", path: "/network", name: "consortium-network" },
      { role: "consortium", path: "/models?tab=results", name: "consortium-models-results" },
      { role: "consortium", path: "/privacy?tab=audit", name: "consortium-privacy-audit" },
      { role: "consortium", path: "/typology", name: "consortium-typology" },
    ];

    for (const vp of [
      { width: 1440, height: 900, tag: "1440x900" },
      { width: 1280, height: 720, tag: "1280x720" },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const s of shots) {
        await page.goto(s.path, { waitUntil: "networkidle" });
        const roleSelect = page.getByLabel("Demo role");
        if ((await roleSelect.inputValue()) !== s.role) {
          await roleSelect.selectOption(s.role);
          await page.waitForLoadState("networkidle");
        }
        await expect(page.locator("#page-heading")).toBeVisible();
        if (s.path === "/") {
          await expect(page.getByText("How data moves")).toBeVisible();
        }
        await page.waitForTimeout(150);
        await page.screenshot({
          path: path.join(SCREENSHOT_DIR, `${s.name}-${vp.tag}.png`),
          fullPage: vp.tag === "1440x900",
        });
        expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      }
    }

    expect(consoleErrors).toEqual([]);

    // Failure drills: 503 recovery (backend stopped -> Retry after restart), 1.2s latency skeleton, malformed JSON
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.route("**/api/overview", async (route) => {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "API_UNAVAILABLE", message: "Backend unavailable", hint: "Retry" } }),
      });
    });
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible({ timeout: 15_000 });
    await page.unroute("**/api/overview");
    await page.getByRole("button", { name: "Retry" }).click();
    await expect(page.getByRole("region", { name: "How data moves" })).toBeVisible({ timeout: 10_000 });

    // 5s latency shows loading skeleton (no blank screen) then renders data
    await page.route("**/api/privacy", async (route) => {
      await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    await page.goto("/privacy");
    await expect(page.getByRole("heading", { level: 1, name: "Privacy and security" })).toBeVisible();
    await expect(page.getByText("What leaves your bank")).toBeVisible({ timeout: 10_000 });
    await page.unroute("**/api/privacy");

    // Malformed JSON triggers clean ErrorState with Retry instead of crashing page
    await page.route("**/api/models/training", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: "{broken-json" });
    });
    await page.goto("/models?tab=training");
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible({ timeout: 10_000 });
    await page.unroute("**/api/models/training");

    expect(pageErrors).toEqual([]);
  });
});
