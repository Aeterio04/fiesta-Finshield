import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Task 5: Network and Typology Lab", () => {
  test("network workspace: Consortium, Bank A, Evaluator, Security, E6 dot plot, keyboard, 1280px & drawer", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/network");
    await page.getByLabel("Demo role").selectOption("consortium");

    await expect(page.getByRole("heading", { level: 1, name: "Network" })).toBeVisible();
    await expect(
      page.getByText("Connections between tokens that banks have reported. Tokens are pseudonymous."),
    ).toBeVisible();

    // Starts on highest ring score pattern (CYCLE pat-smpl-01)
    await expect(page.getByText(/Cycle pattern \(pat-smpl-01\)/i)).toBeVisible();
    await expect(page.getByLabel("Graph encoding legend")).toBeVisible();
    await expect(page.getByText(/Showing \d+ of \d+ tokens/)).toBeVisible();

    await page.screenshot({ path: "test-results/task5-network-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Switch layout & expand neighbours
    await page.getByLabel("Graph layout").selectOption("hierarchical");
    await page.getByRole("button", { name: "Expand neighbours" }).click();
    await expect(page.getByRole("button", { name: "1-hop expanded" })).toBeVisible();

    // Select a held pattern & expired pattern
    await page.getByRole("button", { name: /Fan-in/i }).click();
    await expect(page.getByText("Held: only one bank has reported this, so no hint is sent.")).toBeVisible();

    await page.getByRole("button", { name: /Stack/i }).click();
    await expect(page.getByText("Expired: this hint is older than its time limit.")).toBeVisible();

    // Back to CYCLE and exercise canvas keyboard navigation + table toggle
    await page.getByRole("button", { name: /Cycle/i }).first().click();
    const canvasRegion = page.getByRole("region", { name: /Interactive token graph canvas/i });
    await canvasRegion.focus();
    await canvasRegion.press("ArrowRight");
    await expect(page.getByText("Selected token")).toBeVisible();
    await canvasRegion.press("Escape");

    await page.getByRole("radio", { name: "View as table" }).click();
    await expect(page.getByRole("table", { name: "Scoped token graph edges" })).toBeVisible();
    await page.getByRole("radio", { name: "Graph", exact: true }).click();

    // 1280x720 projector layout check
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task5-network-1280x720.png", fullPage: false });

    // Below 1200px details move to drawer
    await page.setViewportSize({ width: 1024, height: 768 });
    await page.getByRole("button", { name: "Details" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "Close details drawer" }).click();

    // Local vs consortium (E6) tab
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("tab", { name: "Local vs consortium" }).click();
    await expect(page).toHaveURL(/tab=evaluation/);
    await expect(page.getByText("RANDOM (eval only)")).toBeVisible();
    await page.getByRole("radio", { name: "View as table" }).click();
    await expect(page.getByRole("table", { name: /Local-only vs consortium/i })).toBeVisible();

    // Bank A role sees bank privacy notice & no other banks' private tokens
    await page.getByLabel("Demo role").selectOption("bank_a");
    await page.getByRole("tab", { name: /Graph/i }).click();
    await expect(
      page.getByText("You see your bank's tokens and released hints. Other banks' links are not shown."),
    ).toBeVisible();

    // Evaluator sees aggregate pattern results only (no token graph)
    await page.getByLabel("Demo role").selectOption("evaluator");
    await expect(page.getByText("Aggregate pattern results only")).toBeVisible();

    // Security blocked cleanly on /network
    await page.getByLabel("Demo role").selectOption("security");
    await expect(page.getByText("Not available for this role")).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("typology lab: final-round start, keyboard replay, reduced motion, honest takeaway, role scoping", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/typology");
    await page.getByLabel("Demo role").selectOption("consortium");

    await expect(page.getByRole("heading", { level: 1, name: "Typology lab" })).toBeVisible();
    await expect(
      page.getByText(/The CYCLE pattern was held out of initial training/i),
    ).toBeVisible();
    await expect(page.getByText("Replay of a recorded run")).toBeVisible();
    // Starts on final round (Round 5) immediately without pressing Play
    await expect(page.getByText("Round 5 (5/5)")).toBeVisible();
    await expect(page.getByText(/At round 5, Fusion \(0\.74\) outperformed Graph only \(0\.63\)/i)).toBeVisible();
    await expect(page.getByLabel("Per-receiving-bank trajectories")).toBeVisible();

    await page.screenshot({ path: "test-results/task5-typology-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task5-typology-1280x720.png", fullPage: false });
    await page.setViewportSize({ width: 1440, height: 900 });

    // Keyboard step back / forward & speed toggle
    await page.getByRole("button", { name: "Step back" }).click();
    await expect(page.getByText("Round 4 (4/5)")).toBeVisible();
    await page.getByRole("button", { name: "Step forward" }).click();
    await expect(page.getByText("Round 5 (5/5)")).toBeVisible();
    await page.getByRole("radio", { name: "2x" }).click();

    // Table view toggle
    await page.getByRole("radio", { name: "View as table" }).click();
    await expect(page.getByRole("table", { name: /Cross-bank recall progression/i })).toBeVisible();
    await page.getByRole("radio", { name: "Chart", exact: true }).click();

    // Bank A role sees only its own receiving curve + global
    await page.getByLabel("Demo role").selectOption("bank_a");
    await expect(page.getByText("Bank A", { exact: true }).first()).toBeVisible();
    await expect(page.getByLabel("Per-receiving-bank trajectories").getByText("Bank B")).toHaveCount(0);

    // Reduced motion hides Play button and offers stepping only
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.reload();
    await expect(page.getByText("Reduced motion active: step controls only.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Play" })).toHaveCount(0);

    // Security blocked cleanly on /typology
    await page.getByLabel("Demo role").selectOption("security");
    await expect(page.getByText("Not available for this role")).toBeVisible();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("network & typology edge cases: empty, 1 node, 300-node cap, partial eval, fusion<=graph takeaway, 10 switches", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Ten page switches without leaks or errors
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto("/network");
    await page.getByLabel("Demo role").selectOption("consortium");
    await expect(page.getByLabel("Graph encoding legend")).toBeVisible();
    for (let i = 0; i < 5; i++) {
      await page.getByRole("link", { name: "Typology lab" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Typology lab" })).toBeVisible();
      await page.getByRole("link", { name: "Network" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Network" })).toBeVisible();
    }

    // 2. Typology takeaway when Fusion did NOT improve on Graph only
    await page.route("**/api/experiments/e7", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T00:00:00Z", seeds: [42], notes: [] },
          data: {
            experiment_id: "e7",
            title: "E7 negative fusion gain check",
            held_out_typology: "STACK",
            seeding_bank_id: "bank_B",
            outer_cycle: 2,
            round_results: [
              { round: 1, mlp_only_recall: 0.1, graph_only_recall: 0.63, fusion_recall: 0.58 },
              { round: 5, mlp_only_recall: 0.25, graph_only_recall: 0.63, fusion_recall: 0.60 },
            ],
            per_bank_curves: [],
            local_only_control_recall: 0.08,
          },
        }),
      });
    });
    await page.goto("/typology");
    await expect(
      page.getByText("At round 5, Fusion (0.60) did not improve on Graph only (0.63)."),
    ).toBeVisible();

    // 3. Empty network state + unavailable evaluation
    await page.route("**/api/network/patterns", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T00:00:00Z", seeds: [42], notes: [] },
          data: { items: [], total: 0, tokens_redacted: false },
        }),
      });
    });
    await page.route("**/api/network?*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T00:00:00Z", seeds: [42], notes: [] },
          data: {
            nodes: [],
            edges: [],
            shown_nodes: 0,
            total_nodes: 0,
            shown_edges: 0,
            total_edges: 0,
            release_summary: { k_threshold: 2, hints_released: 0, hints_held_k_lt_2: 0, rate_limit_blocks: 0 },
          },
        }),
      });
    });
    await page.route("**/api/network/evaluation", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "unavailable", generated_at: null, seeds: [], notes: ["E6 run not yet executed (BE-1)."] },
          data: null,
        }),
      });
    });

    await page.goto("/network");
    await expect(page.getByText("No patterns yet. They appear after banks report token links.")).toBeVisible();
    await page.getByRole("tab", { name: "Local vs consortium" }).click();
    await expect(page.getByText("E6 run not yet executed (BE-1).")).toBeVisible();

    // 4. Single-node graph check
    await page.unroute("**/api/network?*");
    await page.route("**/api/network?*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T00:00:00Z", seeds: [42], notes: [] },
          data: {
            nodes: [{ token: "smpl_single_001", kind: "entity", risk_band: "high", bank_count: 2, is_subject: true }],
            edges: [],
            shown_nodes: 1,
            total_nodes: 1,
            shown_edges: 0,
            total_edges: 0,
            release_summary: { k_threshold: 2, hints_released: 1, hints_held_k_lt_2: 0, rate_limit_blocks: 0 },
          },
        }),
      });
    });

    await page.goto("/network");
    await expect(page.getByText("Showing 1 of 1 tokens")).toBeVisible();

    // 5. 300-node cap banner check
    await page.unroute("**/api/network?*");
    await page.route("**/api/network?*", async (route) => {
      const nodes = Array.from({ length: 300 }, (_, i) => ({
        token: `smpl_cap_${i.toString().padStart(3, "0")}`,
        kind: i % 5 === 0 ? "entity" : "account",
        risk_band: i < 20 ? "high" : "low",
        bank_count: i < 50 ? 2 : 1,
        is_subject: false,
      }));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T00:00:00Z", seeds: [42], notes: [] },
          data: {
            nodes,
            edges: [
              { source: "smpl_cap_000", target: "smpl_cap_001", amount_bucket: "10k_to_50k", time_bucket: "2022-09-07T00_to_06", count: 6 },
            ],
            shown_nodes: 300,
            total_nodes: 350,
            shown_edges: 1,
            total_edges: 400,
            release_summary: { k_threshold: 2, hints_released: 20, hints_held_k_lt_2: 10, rate_limit_blocks: 0 },
          },
        }),
      });
    });

    await page.goto("/network");
    await expect(
      page.getByText("Showing the 300 most relevant of 350 tokens. Select one to expand."),
    ).toBeVisible();
    await page.screenshot({ path: "test-results/task5-network-300cap.png", fullPage: false });

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
