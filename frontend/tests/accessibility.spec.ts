import { test, expect } from "./fixtures";
import { arrive, PAGES } from "./areas/all";
import { findings, go, useTheme } from "./session";

// Automated accessibility checks (axe, `findings` in session.ts) on every
// page (areas/); the Playwright projects supply the desktop and the narrow width.
// The dark theme runs on `chromium` only: contrast.test.mjs proves the
// tokens of both themes. The budget: no serious or critical finding against
// WCAG 2.2 AA.

for (const theme of ["light", "dark"]) {
  test.describe(`${theme} theme`, () => {
    test.beforeEach(async ({ page }) => {
      test.skip(
        theme === "dark" && test.info().project.name !== "chromium",
        "The dark theme runs on chromium only.",
      );
      await useTheme(page, theme);
    });

    test.describe("signed out", () => {
      test.use({ signedIn: false });
      test("the sign-in screen has no serious accessibility finding", async ({
        page,
      }) => {
        await page.goto("/");
        await expect(page.locator("input[name=password]")).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        expect(await findings(page)).toEqual([]);
      });
    });

    // Grouped by area, so that a test reads a few pages in a row.
    for (const [area, pages] of Object.entries(PAGES))
      test(`${area}: no page has a serious accessibility finding`, async ({
        page,
      }) => {
        test.setTimeout(90000);
        for (const address of pages) {
          const hash = await arrive(page, address);
          await expect(page.locator("html")).toHaveAttribute(
            "data-theme",
            theme,
          );
          expect(await findings(page), hash).toEqual([]);
        }
      });

    test("the search, Add a job and the shortcuts have no serious accessibility finding", async ({
      page,
    }) => {
      await go(page, "more");
      await page.keyboard.press("/");
      const search = page.getByRole("dialog", { name: "Search" });
      expect(await findings(page)).toEqual([]);
      // With results of both kinds.
      await search.getByRole("combobox").fill("engineer");
      await expect(
        search.getByRole("group", { name: "Jobs" }).getByRole("option"),
      ).not.toHaveCount(0);
      expect(await findings(page)).toEqual([]);
      await page.keyboard.press("Escape");
      await page.keyboard.press("n");
      const add = page.getByRole("dialog", { name: "Add a job" });
      await expect(
        add.getByLabel("Its address, or its whole text"),
      ).toBeVisible();
      expect(await findings(page)).toEqual([]);
      await page.keyboard.press("Escape");
      await page.keyboard.press("?");
      await expect(
        page.getByRole("dialog", { name: "Keyboard shortcuts" }),
      ).toBeVisible();
      expect(await findings(page)).toEqual([]);
    });
  });
}
