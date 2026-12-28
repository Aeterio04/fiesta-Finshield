import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Task 4: Overview, Alert Queue, and Investigation", () => {
  test("real end-to-end flow: overview -> queue -> filter -> escalate -> reload -> Bank B 404 -> role switch", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Overview at 1280x720 (above-the-fold check) and 1440x900
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    await expect(page.getByText(/How data moves/i)).toBeVisible();
    await expect(page.getByText(/Sample data/)).toBeVisible();
    await page.screenshot({ path: "test-results/task4-overview-1280x720.png", fullPage: false });

    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(page.getByRole("heading", { name: "Priority alerts" })).toBeVisible();
    await page.screenshot({ path: "test-results/task4-overview-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // 2. Alert queue at 1440x900 and 1280x720
    await page.getByRole("link", { name: "View all alerts" }).click();
    await expect(page).toHaveURL(/\/alerts/);
    await expect(page.getByRole("heading", { level: 1, name: "Alerts" })).toBeVisible();
    await expect(page.getByText(/Showing 1-15 of 15/)).toBeVisible();
    await page.screenshot({ path: "test-results/task4-alerts-1440x900.png", fullPage: false });

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task4-alerts-1280x720.png", fullPage: false });
    await page.setViewportSize({ width: 1440, height: 900 });

    // Filter by band=high, ensure URL has band=high and NEVER has token text
    await page.getByLabel("Band").selectOption("high");
    await expect(page).toHaveURL(/band=high/);
    expect(page.url()).not.toContain("smpl_");

    // Open first alert into Investigation page
    await page.locator("tbody tr").first().click();
    await expect(page).toHaveURL(/\/alerts\/alert-smpl-/);
    const alertUrl = page.url();
    await expect(page.getByText("Explains the local XGBoost model only, not the fused score.")).toBeVisible();
    await page.screenshot({ path: "test-results/task4-detail-1440x900.png", fullPage: true });

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task4-detail-1280x720.png", fullPage: false });
    await page.setViewportSize({ width: 1440, height: 900 });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Escalate with note -> reload -> verify persisted!
    await page.getByLabel("Triage status").selectOption("escalated");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByLabel("Investigation note (optional)").fill("Escalated on velocity spike for token");
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText(/set to escalated/i)).toBeVisible();

    await page.reload();
    await expect(page.getByLabel("Triage status")).toHaveValue("escalated");
    await expect(page.getByText("Escalated on velocity spike for token")).toBeVisible();
    expect(consoleErrors).toEqual([]);

    // Bank B opening Bank A's alert URL gets Alert not found
    await page.getByLabel("Demo role").selectOption("bank_b");
    await page.goto(alertUrl);
    await expect(page.getByRole("heading", { level: 1, name: "Alert not found" })).toBeVisible();

    // Switching to Security sees central overview + 5 latest blocked messages + counts only on /alerts
    await page.getByLabel("Demo role").selectOption("security");
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Latest blocked messages" })).toBeVisible();
    await page.goto("/alerts");
    await expect(page.getByText("Counts only for central roles")).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("edge cases: missing graph score, no SHAP, no hint, 60-char text, 0 & 1000 alerts, API down", async ({ page }) => {
    const long60 = "CrossBorderCorrespondentWireSettlementChannelWithSixtyCharsX";

    // Edge case 1: Investigation alert with null graph_score, no SHAP, no hint, 60-char payment & relation
    await page.route("**/api/alerts/alert-edge-001", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T12:00:00Z", seeds: [42], notes: ["Edge fixture"] },
          data: {
            summary: {
              id: "alert-edge-001",
              bank: "bank_A",
              created_bucket: "2022-09-07T00_to_06",
              risk_band: "medium",
              fused_score: 0.58,
              threshold: 0.65,
              local_score: 0.55,
              global_score: 0.49,
              graph_score: null,
              ring_score: null,
              sender_token: "smpl_acct_01_edge1234",
              receiver_token: "smpl_acct_02_edge5678",
              amount_bucket: "10k_to_50k_equivalent",
              payment_format: long60,
              pattern_types: [],
              cross_bank: "none",
              triage_status: "new",
            },
            reasons: [],
            reasons_scope_note: "Explains the local XGBoost model only, not the fused score.",
            hint: null,
            neighbourhood: {
              nodes: [{ token: "smpl_acct_01_edge1234", kind: "account", risk_band: "medium", bank_count: null, is_subject: true }],
              edges: [],
            },
            timeline: [{ seq: 1, bucket: "2022-09-07T00_to_06", kind: "local_score", title: "Scored inside bank", detail: "Scored locally." }],
            versions: { model: "v0.3.0-smpl", feature_schema: "v1.0.0", calibration: null, token_period: "2022-09-P1" },
            triage_history: [],
            related_alerts: [],
            typical_scores: null,
          },
        }),
      });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/alerts/alert-edge-001");
    await expect(page.getByText(long60)).toBeVisible();
    await expect(page.getByText("No local SHAP reasons available")).toBeVisible();
    await expect(page.getByText("No released cross-bank signal. This can mean none exists, or fewer than 2 banks have reported it.")).toBeVisible();
    await expect(page.getByText(/Graph \(Not available\)/)).toBeVisible();
    await page.screenshot({ path: "test-results/task4-edge-detail.png", fullPage: true });

    // Edge case 2: 1000 alerts pagination ("Showing 1-50 of 1,000")
    await page.route("**/api/alerts?*", async (route) => {
      const items = Array.from({ length: 50 }, (_, idx) => ({
        id: `alert-scale-${String(idx + 1).padStart(4, "0")}`,
        bank: "bank_A",
        created_bucket: "2022-09-07T00_to_06",
        risk_band: "high",
        fused_score: 0.88,
        threshold: 0.65,
        local_score: 0.81,
        global_score: 0.74,
        graph_score: 0.82,
        ring_score: 80,
        sender_token: "smpl_acct_01_scale",
        receiver_token: "smpl_acct_02_scale",
        amount_bucket: "10k_to_50k_equivalent",
        payment_format: "Wire",
        pattern_types: ["CYCLE"],
        cross_bank: "released",
        triage_status: "new",
      }));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T12:00:00Z", seeds: [42], notes: [] },
          data: {
            counts_only: false,
            counts: { total: 1000, by_bank: { bank_A: 1000 }, by_band: { high: 1000, medium: 0, low: 0 }, by_status: { new: 1000 }, by_view: { all_open: 1000, high_risk: 1000, cross_bank: 1000, in_review: 0, escalated: 0, false_positive: 0 } },
            items,
            page: 1,
            page_size: 50,
            total_items: 1000,
            total_pages: 20,
          },
        }),
      });
    });

    await page.goto("/alerts");
    await expect(page.getByText("Showing 1-50 of 1,000")).toBeVisible();

    // Edge case 3: 0 alerts
    await page.unroute("**/api/alerts?*");
    await page.route("**/api/alerts?*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T12:00:00Z", seeds: [42], notes: [] },
          data: {
            counts_only: false,
            counts: { total: 0, by_bank: {}, by_band: {}, by_status: {}, by_view: { all_open: 0, high_risk: 0, cross_bank: 0, in_review: 0, escalated: 0, false_positive: 0 } },
            items: [],
            page: 1,
            page_size: 50,
            total_items: 0,
            total_pages: 0,
          },
        }),
      });
    });
    await page.reload();
    await expect(page.getByText("No alerts in this view")).toBeVisible();

    // Edge case 4: API down
    await page.unroute("**/api/alerts?*");
    await page.route("**/api/alerts?*", async (route) => {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ error: { code: "BACKEND_DOWN", message: "API server is unavailable.", hint: "Start FastAPI and retry." } }),
      });
    });
    await page.reload();
    await expect(page.getByRole("heading", { name: "Unable to load data" })).toBeVisible();
  });
});
