import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const VIEWPORTS = [
  { name: "desktop_1440x900", width: 1440, height: 900 },
  { name: "projector_1280x720", width: 1280, height: 720 },
  { name: "tablet_768x1024", width: 768, height: 1024 },
] as const;

test.describe("Shell and component gallery visual + a11y audit", () => {
  for (const vp of VIEWPORTS) {
    test(`captures shell and gallery with zero axe/console errors at ${vp.name}`, async ({ page }) => {
      const consoleErrors: string[] = [];
      page.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      page.on("pageerror", (err) => consoleErrors.push(err.message));

      await page.setViewportSize({ width: vp.width, height: vp.height });

      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
      await page.screenshot({ path: `test-results/shell-${vp.name}.png`, fullPage: false });

      await page.goto("/dev/components");
      await expect(page.getByRole("heading", { name: "Component gallery" })).toBeVisible();
      await page.screenshot({ path: `test-results/gallery-${vp.name}.png`, fullPage: true });

      const axe = await new AxeBuilder({ page }).analyze();
      expect(axe.violations).toEqual([]);
      expect(consoleErrors).toEqual([]);
    });
  }

  test("keyboard-only pass and full axe contrast audit on gallery", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/dev/components");
    await expect(page.getByRole("heading", { name: "Component gallery" })).toBeVisible();

    const fullAxe = await new AxeBuilder({ page }).analyze();
    expect(fullAxe.violations).toEqual([]);

    // Open & close Command Palette with Ctrl+K / Esc
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Command palette" })).not.toBeVisible();

    // Open & close Shortcut Help with '?' / Esc
    await page.keyboard.press("Shift+?");
    await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).not.toBeVisible();

    // Navigate using g then o
    await page.keyboard.press("g");
    await page.keyboard.press("o");
    await expect(page).toHaveURL(/\/$/);
  });
});
