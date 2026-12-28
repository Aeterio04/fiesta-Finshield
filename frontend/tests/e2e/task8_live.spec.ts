import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Task 8: Live run with bank lanes", () => {
  test("two consecutive live runs, double-click prevention, popover -> audit link, nav persistence, replay & presentation mode", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto("/live");
    await page.getByLabel("Demo role").selectOption("consortium");

    // Idle state at 1280x720 fits cleanly without vertical scrolling
    await expect(page.getByRole("heading", { level: 1, name: "Live run" })).toBeVisible();
    await expect(page.getByText('Click "Run live cycle" to score a small batch')).toBeVisible();
    await page.screenshot({ path: "test-results/task8-live-idle-1280x720.png", fullPage: false });

    const laneBox = await page.getByLabel("Live bank lanes event timeline").boundingBox();
    expect(laneBox).not.toBeNull();
    expect((laneBox?.y ?? 0) + (laneBox?.height ?? 0)).toBeLessThanOrEqual(720);

    // Count POST /api/demo/runs calls to prove double-click submits once
    let postCount = 0;
    page.on("request", (req) => {
      if (req.url().includes("/api/demo/runs") && req.method() === "POST") {
        postCount += 1;
      }
    });

    const runBtn = page.getByRole("button", { name: "Run live cycle" });
    await runBtn.dblclick();

    await expect(page.getByLabel("Run result summary")).toBeVisible({ timeout: 25_000 });
    expect(postCount).toBe(1);

    const firstRunId = await page.locator("span.font-mono-token", { hasText: /^run-/ }).first().innerText();
    await expect(page.getByRole("region", { name: "What happened" })).toContainText("scored a payment inside the bank.");
    await expect(page.getByRole("region", { name: "What happened" })).toContainText("Raw field blocked before leaving Bank A.");

    // Check 1280x720 readability and Axe on completed run
    await page.screenshot({ path: "test-results/task8-live-complete-1280x720.png", fullPage: false });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Click an event block -> anchored Popover opens -> View in audit log matches same run_id
    await page.getByRole("button", { name: /Event \d+: Bank A, Gate 1.*outcome blocked/i }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByRole("link", { name: "View in audit log" })).toHaveAttribute(
      "href",
      new RegExp(`run_id=${firstRunId}`),
    );
    await page.getByRole("link", { name: "View in audit log" }).click();
    await expect(page).toHaveURL(new RegExp(`/privacy\\?tab=audit&run_id=${firstRunId}`));
    await expect(page.getByRole("dialog", { name: /Audit event #\d+/ })).toBeVisible();
    await expect(page.getByRole("dialog")).toContainText("FORBIDDEN_FIELD");
    await page.getByRole("button", { name: "Close details drawer" }).click();
    await expect(page.getByRole("button", { name: new RegExp(`Run: ${firstRunId}`) })).toBeVisible();

    // Navigate back to /live -> finished run persists in session
    await page.getByRole("link", { name: "Live run" }).click();
    await expect(page).toHaveURL(/\/live$/);
    await expect(page.locator("span.font-mono-token", { hasText: firstRunId })).toBeVisible();
    await expect(page.getByLabel("Run result summary")).toBeVisible();

    // Replay step by step with keyboard arrows
    await page.getByRole("button", { name: "Replay step by step" }).click();
    await expect(page.getByText(/Step 1 of /)).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByText(/Step 2 of /)).toBeVisible();
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByText(/Step 1 of /)).toBeVisible();
    await page.getByRole("button", { name: "Show all" }).click();

    // Presentation mode hides sidebar, enlarges type, Esc exits cleanly
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("button", { name: "Presentation" }).click();
    await expect(page.getByLabel("Primary navigation")).toHaveCount(0);
    await expect(page.locator("main.presentation-mode")).toBeVisible();
    await page.screenshot({ path: "test-results/task8-live-presentation-1440x900.png", fullPage: true });
    await page.keyboard.press("Escape");
    await expect(page.getByLabel("Primary navigation")).toBeVisible();

    // Second consecutive run produces a brand-new run ID
    await page.getByRole("button", { name: "Run live cycle" }).click();
    await expect(page.getByLabel("Run result summary")).toBeVisible({ timeout: 25_000 });
    const secondRunId = await page.locator("span.font-mono-token", { hasText: /^run-/ }).first().innerText();
    expect(secondRunId).not.toBe(firstRunId);
    expect(postCount).toBe(2);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("role lanes (Bank A hatched locks, Security, Evaluator), role switch mid-run clears stream, dropped SSE recovery, rejected candidate & failure", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });

    // 1. Bank A lane scoping via ?runId= after running a live cycle as Consortium
    await page.goto("/live");
    await page.getByLabel("Demo role").selectOption("consortium");
    await page.getByRole("button", { name: "Run live cycle" }).click();
    await expect(page.getByLabel("Run result summary")).toBeVisible({ timeout: 25_000 });
    const completedRunId = await page.locator("span.font-mono-token", { hasText: /^run-/ }).first().innerText();

    // Role switch mid-session clears run state immediately
    await page.getByLabel("Demo role").selectOption("bank_a");
    await expect(page.getByLabel("Run result summary")).toHaveCount(0);
    await expect(page.getByText("Not visible to Bank A")).toHaveCount(3);
    await expect(page.getByRole("button", { name: "Run live cycle" })).toBeDisabled();

    // Inspect completed run as Bank A via ?runId= -> Bank A events visible, Bank B..D locked & hatched
    await page.goto(`/live?runId=${encodeURIComponent(completedRunId)}`);
    await expect(page.getByLabel("Run result summary")).toBeVisible();
    await expect(page.getByText("Not visible to Bank A")).toHaveCount(3);
    await expect(page.getByRole("button", { name: /Bank A/i }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Event \d+: Bank B/i })).toHaveCount(0);
    await page.screenshot({ path: "test-results/task8-live-bank-a-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Security & Evaluator see all 5 lanes (read-only)
    await page.getByLabel("Demo role").selectOption("security");
    await expect(page.getByText("Not visible to")).toHaveCount(0);
    await expect(page.getByText("Read-only observer view.")).toBeVisible();
    await page.getByLabel("Demo role").selectOption("evaluator");
    await expect(page.getByText("Not visible to")).toHaveCount(0);

    // 2. Role switch mid-run while streaming closes SSE and clears state
    await page.route("**/api/demo/runs", async (route) => {
      if (route.request().method() === "POST") {
        await route.fulfill({
          status: 202,
          contentType: "application/json",
          body: JSON.stringify({
            data: { run_id: "run-midstream", status: "running", source: "live", events_url: "/api/demo/runs/run-midstream/events" },
            meta: { source: "live", generated_at: "2022-09-07T00:00:00Z", notes: [] },
          }),
        });
      } else {
        await route.continue();
      }
    });
    await page.route("**/api/demo/runs/run-midstream/events*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: 'id: 1\nevent: demo_event\ndata: {"run_id":"run-midstream","seq":1,"stage":"local_score","status":"running","bank":"bank_A","title":"Starting","detail":"Scoring batch","source":"live","at":"2022-09-07T00:00:00Z"}\n\n',
      });
    });
    await page.route("**/api/demo/runs/run-midstream", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          data: {
            run_id: "run-midstream",
            status: "running",
            source: "live",
            started_at: "2022-09-07T00:00:00Z",
            production_alias_untouched: true,
            events: [
              { run_id: "run-midstream", seq: 1, stage: "local_score", status: "running", bank: "bank_A", title: "Starting", detail: "Scoring batch", source: "live", at: "2022-09-07T00:00:00Z" },
            ],
          },
          meta: { source: "live", generated_at: "2022-09-07T00:00:00Z", notes: [] },
        }),
      });
    });

    await page.getByLabel("Demo role").selectOption("consortium");
    await page.getByRole("button", { name: "Run live cycle" }).click();
    await expect(page.locator("span.font-mono-token", { hasText: "run-midstream" })).toBeVisible();
    await page.getByLabel("Demo role").selectOption("evaluator");
    await expect(page.locator("span.font-mono-token", { hasText: "run-midstream" })).toHaveCount(0);

    // Check zero console errors before deliberate network failure injection below
    expect(consoleErrors).toEqual([]);

    // 3. Dropped SSE connection recovers cleanly via GET /api/demo/runs/{id}
    await page.unrouteAll();
    await page.route("**/api/demo/runs", async (route) => {
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          data: { run_id: "run-drop-rec", status: "running", source: "mock", events_url: "/api/demo/runs/run-drop-rec/events" },
          meta: { source: "mock", generated_at: "2022-09-07T00:00:00Z", notes: [] },
        }),
      });
    });
    await page.route("**/api/demo/runs/run-drop-rec/events*", async (route) => {
      await route.abort("failed");
    });
    await page.route("**/api/demo/runs/run-drop-rec", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          data: {
            run_id: "run-drop-rec",
            status: "completed",
            source: "mock",
            started_at: "2022-09-07T00:00:00Z",
            completed_at: "2022-09-07T00:00:02Z",
            duration_seconds: 2.0,
            gate_decision: "rejected",
            model_version: "v0.demo.2",
            production_alias_untouched: true,
            events: [
              { run_id: "run-drop-rec", seq: 1, stage: "local_score", status: "passed", bank: "bank_A", title: "Scored", detail: "Local scored", source: "mock", at: "2022-09-07T00:00:00Z" },
              { run_id: "run-drop-rec", seq: 2, stage: "fedavg", status: "passed", bank: null, title: "FedAvg", detail: "Combined", counts: { rounds_completed: 2, banks_count: 4 }, source: "mock", at: "2022-09-07T00:00:01Z" },
              { run_id: "run-drop-rec", seq: 3, stage: "promotion_gate", status: "blocked", bank: null, title: "Rejected", detail: "Recall regression", reason: "PROMOTION_GATE_REJECTED", source: "mock", at: "2022-09-07T00:00:02Z" },
            ],
          },
          meta: { source: "mock", generated_at: "2022-09-07T00:00:02Z", notes: [] },
        }),
      });
    });

    await page.getByLabel("Demo role").selectOption("consortium");
    await page.getByRole("button", { name: "Run live cycle" }).click();
    // Rejected candidate is a valid result (shows valid gate rejection banner, not error alert)
    await expect(page.getByText(/Candidate rejected\./)).toBeVisible();
    await expect(page.getByText("Valid gate rejection")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await page.screenshot({ path: "test-results/task8-live-rejected-1440x900.png", fullPage: true });

    // 4. API Failure & Recovery without reload
    await page.unrouteAll();
    let failFirst = true;
    await page.route("**/api/demo/runs", async (route) => {
      if (failFirst) {
        failFirst = false;
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({
            error: { code: "DEMO_FAILED", message: "Demo execution worker crashed.", hint: "Retry the live cycle." },
          }),
        });
      } else {
        await route.continue();
      }
    });
    await page.getByRole("button", { name: "Run live cycle" }).click();
    await expect(page.getByRole("alert")).toContainText("Demo execution worker crashed.");
    await page.screenshot({ path: "test-results/task8-live-error-1440x900.png", fullPage: true });
    await page.getByRole("button", { name: "Retry cycle" }).click();
    await expect(page.getByLabel("Run result summary")).toBeVisible({ timeout: 25_000 });

    expect(pageErrors).toEqual([]);
  });
});
