import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("Task 7: Privacy and Security", () => {
  test("Protection & Attacks tabs: boundary, P0-P3 settings, separate budgets/E3, limits, E5 & Axe", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/privacy");
    await page.getByLabel("Demo role").selectOption("consortium");

    await expect(page.getByRole("heading", { level: 1, name: "Privacy and security" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Protection", selected: true })).toBeVisible();

    // What leaves your bank + visible limits
    await expect(page.getByText("What leaves your bank")).toBeVisible();
    await expect(page.getByText("Limits, in plain words")).toBeVisible();
    await expect(
      page.getByText("The k >= 2 threshold is a release rule preventing single-bank hints; it is not formal anonymity."),
    ).toBeVisible();

    // Separate panels for record-level and client-level budgets
    await expect(page.getByRole("heading", { name: "Cumulative budget: Record-level DP (P2)" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Cumulative budget: Client-level DP (P1)" })).toBeVisible();
    await expect(page.getByText("Smaller epsilon means stronger privacy.").first()).toBeVisible();

    // Switch P0-P3 modes in segmented viewer
    await expect(page.getByText("Viewing recorded run. This does not change the system.")).toBeVisible();
    await page.getByRole("radio", { name: /P1 · Client-level noise/i }).click();
    await expect(
      page.getByText("Noise is added to each bank's model update. The protected unit is a whole bank."),
    ).toBeVisible();
    await page.getByRole("radio", { name: /P3 · Secure aggregation/i }).click();
    await expect(
      page.getByText("Simulation: the server sees only the combined update, not each bank's."),
    ).toBeVisible();
    await page.getByRole("radio", { name: /P2 · Record-level DP/i }).click();

    await page.screenshot({ path: "test-results/task7-privacy-protection-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Switch to Attacks tested tab
    await page.getByRole("tab", { name: "Attacks tested" }).click();
    await expect(page).toHaveURL(/tab=attacks/);
    await expect(page.getByText("Deliberate worst case, not normal training", { exact: true })).toBeVisible();
    await expect(page.getByText("Without HMAC key", { exact: true })).toBeVisible();
    await expect(page.getByText("With shared HMAC key", { exact: true })).toBeVisible();

    const attacksText = (await page.locator("main").innerText()).toLowerCase();
    expect(attacksText).not.toMatch(/\b(safe|secure)\b/);

    await page.screenshot({ path: "test-results/task7-privacy-attacks-1440x900.png", fullPage: true });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("Security operator lands on Audit, 2-click trace, filter persistence, ?seq= link, XSS/strip, 0 & 10,000 events", async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/privacy");
    await page.getByLabel("Demo role").selectOption("security");

    // Security operator lands directly on Firewall and audit tab
    await expect(page.getByRole("tab", { name: "Firewall and audit", selected: true })).toBeVisible();
    await expect(page.getByText("Checks inside the bank, before anything is sent.")).toBeVisible();

    // 2-click trace: click Gate 1 -> click a blocked row -> Drawer opens with allow-listed metadata
    await page.getByRole("button", { name: /2\. Gate 1 \(bank side\)/i }).click();
    await expect(page.getByRole("button", { name: "Gate: 1" })).toBeVisible();
    await page.getByLabel("Outcome").selectOption("blocked");
    await expect(page).toHaveURL(/gate=1/);
    await expect(page).toHaveURL(/outcome=blocked/);
    await expect(page.locator("tbody tr").first()).toContainText("blocked");
    await page.locator("tbody tr").first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByText("Allow-listed metadata only. Message payloads are never stored or displayed.")).toBeVisible();
    await page.getByRole("button", { name: "Close details drawer" }).click();

    // Filters persist across tab switch to Quarantine and back
    await page.getByRole("tab", { name: /Quarantine/i }).click();
    await expect(page).toHaveURL(/tab=quarantine/);
    await expect(page).toHaveURL(/gate=1/);
    await page.getByRole("tab", { name: "Firewall and audit" }).click();
    await expect(page).toHaveURL(/gate=1/);
    await page.getByRole("button", { name: "Clear all" }).click();

    await page.screenshot({ path: "test-results/task7-privacy-audit-1440x900.png", fullPage: true });
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.screenshot({ path: "test-results/task7-privacy-audit-1280x720.png", fullPage: false });
    await page.setViewportSize({ width: 1440, height: 900 });
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Deep-link ?seq=80 from Live run opens Event #80 drawer
    await page.goto("/privacy?tab=audit&seq=80");
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Audit event #80" })).toBeVisible();
    await page.getByRole("button", { name: "Close details drawer" }).click();

    // Bank A role sees only bank_A events and no Bank filter dropdown
    await page.getByLabel("Demo role").selectOption("bank_a");
    await expect(page.getByLabel("Bank")).toHaveCount(0);
    await page.goto("/privacy?tab=audit");
    await expect(page.locator("tbody tr").first()).toBeVisible();
    const bankACells = await page.locator("tbody").innerText();
    expect(bankACells).not.toContain("bank_B");
    expect(bankACells).not.toContain("bank_C");

    // Edge cases: 0 rejections, script-like string rendered as text, 10,000 events paginated
    await page.getByLabel("Demo role").selectOption("security");
    await page.route("**/api/privacy/firewall", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T12:00:00Z", seeds: [42], notes: [] },
          data: {
            total_blocked: 0,
            gate1_passed: 5000,
            gate1_blocked: 0,
            gate2_passed: 5000,
            gate2_blocked: 0,
            quarantine_count: 0,
            by_bank: {},
            by_gate_and_reason: [],
            channel_traffic: { channel_a_messages: 100, channel_a_bytes: 200000, channel_b_messages: 9900, channel_b_bytes: 900000 },
          },
        }),
      });
    });
    await page.route("**/api/audit?*", async (route) => {
      const url = new URL(route.request().url());
      const pageNum = Number(url.searchParams.get("page") ?? "1");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          meta: { source: "mock", generated_at: "2022-09-08T12:00:00Z", seeds: [42], notes: [] },
          data: {
            items: [
              {
                seq: pageNum === 1 ? 10000 : 9950,
                at: "2022-09-08T12:00:00Z",
                bank: "bank_A",
                message_type: "M4",
                gate: "1",
                outcome: "passed",
                reason_code: "M4_ACCEPTED",
                reason_text: "<script>window.__xssFired=true</script>",
                signature: "valid",
                bytes: 512,
              },
            ],
            page: pageNum,
            page_size: 50,
            total_items: 10000,
            total_pages: 200,
          },
        }),
      });
    });

    await page.goto("/privacy?tab=audit");
    await expect(
      page.getByText("No messages were blocked in this run. Zero rejections only reflects observed traffic and is not proof of safety."),
    ).toBeVisible();
    await expect(page.getByText("Showing 1–50 of 10,000 metadata events")).toBeVisible();
    await page.locator("tbody tr").first().click();
    await expect(page.getByText("<script>window.__xssFired=true</script>")).toBeVisible();
    const xssFired = await page.evaluate(() => (window as unknown as { __xssFired?: boolean }).__xssFired);
    expect(xssFired).toBeUndefined();

    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
