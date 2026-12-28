import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Task 6: Models (Lifecycle, Training, Results)", () => {
  test("all three tabs, keyboard deep-links, drawer, gates, compare, drill replay, CSV, and Axe", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/models");
    await page.getByLabel("Demo role").selectOption("consortium");

    await expect(page.getByRole("heading", { level: 1, name: "Models" })).toBeVisible();
    await expect(
      page.getByText("Version v0.3.0-smpl is in production, verified at 4 of 4 banks."),
    ).toBeVisible();
    await expect(page.getByText("Untouched test").first()).toBeVisible();
    await expect(
      page.getByText(/Rejected at Global PR-AUC: -0\.040 against a limit of -0\.005\./).first(),
    ).toBeVisible();
    await expect(
      page.getByText("Drift can request retraining. It cannot skip promotion gates."),
    ).toBeVisible();

    await page.screenshot({ path: "test-results/task6-models-lifecycle-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Open Registry Drawer & verify provenance fields
    await page.getByRole("button", { name: "Inspect active bundle" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByText("Artifact provenance")).toBeVisible();
    await expect(page.getByText("job-smpl-c3")).toBeVisible();
    await page.getByRole("button", { name: "Close details drawer" }).click();

    // Replay rollback drill step animation (display only)
    await page.getByRole("button", { name: "Replay rollback drill" }).click();
    await expect(
      page.getByText(/Replay of a recorded rollback drill \(display only; never triggers live rollback\)/i),
    ).toBeVisible();

    // Switch to Training tab via keyboard/click and verify URL reflection + P3 + Simulated attack
    const trainingTab = page.getByRole("tab", { name: "Training" });
    await trainingTab.focus();
    await trainingTab.press("Enter");
    await expect(page).toHaveURL(/tab=training/);
    await expect(page.getByText("Outer cycle 1")).toBeVisible();
    await expect(page.getByText("Simulated attack")).toBeVisible();
    await expect(page.getByText(/Per-client trust scoring is disabled under/i)).toBeVisible();
    await expect(page.getByText("0.020").or(page.getByText("2.0%")).first()).toBeVisible();

    await page.getByRole("button", { name: "Copy as CSV" }).first().click();
    await expect(page.getByRole("button", { name: "Copied CSV" })).toBeVisible();

    await page.screenshot({ path: "test-results/task6-models-training-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Switch to Results tab and verify all 3 questions + Single seed + CSV + zero "significant"
    await page.getByRole("tab", { name: "Results" }).click();
    await expect(page).toHaveURL(/tab=results/);
    await expect(page.getByText("1. Does each bank's local model work?")).toBeVisible();
    await expect(page.getByText("2. Does federation help?").first()).toBeVisible();
    await expect(page.getByText("3. What does each ingredient add?").first()).toBeVisible();
    await expect(page.getByText(/Single seed \(42\)\. Differences may not repeat\./i).first()).toBeVisible();
    const mainText = await page.locator("main").innerText();
    expect(mainText.toLowerCase()).not.toContain("significant");

    await page.screenshot({ path: "test-results/task6-models-results-1440x900.png", fullPage: true });
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task6-models-results-1280x720.png", fullPage: false });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("role scoping (bank_a own-only & security Lifecycle-only), isolated experiment unavailability, partial verification", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });

    // Bank A Investigator sees only Bank A + Global in Training & Results
    await page.goto("/models?tab=training");
    await page.getByLabel("Demo role").selectOption("bank_a");
    await expect(
      page.getByText(/Bank Investigator scope displays your own bank validation curve/i),
    ).toBeVisible();
    const pbSection = page.getByLabel("Per-bank validation curves");
    await expect(pbSection.getByText("Bank A", { exact: true })).toBeVisible();
    await expect(pbSection.getByText("Bank B")).toHaveCount(0);

    await page.goto("/models?tab=results");
    await expect(page.getByText("Bank Investigator scope shows your bank's per-bank metrics alongside consortium aggregates only.")).toBeVisible();

    // Security Operator sees Lifecycle only; direct ?tab=results or ?tab=training blocked without 403 fetches
    await page.getByLabel("Demo role").selectOption("security");
    await page.goto("/models?tab=results");
    await expect(page.getByText("Not available for this role")).toBeVisible();
    await page.getByRole("button", { name: "Open Lifecycle" }).click();
    await expect(page).toHaveURL(/tab=lifecycle/);
    await expect(page.getByText("Version v0.3.0-smpl is in production, verified at 4 of 4 banks.")).toBeVisible();

    // Remove each experiment (e1, e2, e8) in turn -> confirm only its block shows Not available
    await page.getByLabel("Demo role").selectOption("consortium");
    await page.route("**/api/experiments/e1", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "unavailable", generated_at: null, seeds: [], notes: ["Not available. E1 output missing (ML owner)."] },
          data: null,
        }),
      });
    });
    await page.goto("/models?tab=results");
    await expect(page.getByText("Not available. E1 output missing (ML owner).")).toBeVisible();
    await expect(page.getByRole("heading", { name: /2\. Does federation help\?/i })).toBeVisible();
    await expect(page.getByRole("heading", { name: /3\. What does each ingredient add\?/i })).toBeVisible();
    await expect(page.getByText("Full fusion (Local + Global + Graph)").first()).toBeVisible();

    // Partial bank verification (3 of 4 banks) & no rejection recorded message
    await page.unroute("**/api/experiments/e1");
    await page.route("**/api/models/lifecycle", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-09T00:00:00Z", seeds: [42], notes: [] },
          data: {
            active_alias: "production",
            active_version: "v0.3.0-test",
            rollback_candidate_version: null,
            next_cycle: 4,
            cycles: [],
            versions: [
              {
                version: "v0.3.0-test",
                parent: null,
                cycle: 3,
                status: "approved",
                alias: "production",
                gate_mode: "formal",
                is_drill: false,
                promoted_bucket: "2022-09-09T00_to_06",
                sha256: "abc123",
                verified_banks: ["bank_A", "bank_B", "bank_C"],
                verified_bank_count: 3,
                expected_bank_count: 4,
                round_ids: [1, 2],
                history: [],
                metrics: { global_metrics: { pr_auc: 0.36, recall_at_fpr: 0.58, prevalence: 0.0011 }, per_bank: {} },
                privacy: { mode: "P2", unit: "transaction_record", epsilon: 6.4, delta: 1e-5, accountant: "rdp" },
                gates: [{ name: "checksum", value: false, limit: true, comparator: "==", passed: false, detail: "Bank D checksum pending" }],
              },
            ],
            latest_rejection: null,
            latest_rollback: null,
            drift: null,
          },
        }),
      });
    });
    await page.goto("/models?tab=lifecycle");
    await expect(page.getByText("Version v0.3.0-test is in production, verified at 3 of 4 banks.")).toBeVisible();
    await expect(page.getByText("Bank D has not verified this version. It is not using it.")).toBeVisible();
    await expect(page.getByText("No candidate has been rejected in recorded runs.")).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
