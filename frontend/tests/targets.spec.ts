import { groups } from "./ads";
import { showChecks } from "./matching";
import { test, expect, type Page } from "./fixtures";
import { go, isPhone, judgedJobs, leaveOnlyHidden, settled } from "./session";
import { arrive, PAGES } from "./areas/all";
import type { Address } from "./areas/screen";

// On a phone every control is a 44 px touch target, by its own box or by the
// ::before that extends it.

/** Every visible button, button link and summary narrower or lower than 44 px. */
function smallTargets(page: Page) {
  return page.evaluate(() => {
    const small: string[] = [];
    const controls = document.querySelectorAll<HTMLElement>(
      "#content :is(button, a.ch-btn, summary), dialog[open] summary, .ch-dock a, .ch-top :is(a, button)",
    );
    for (const element of controls) {
      const rect = element.getBoundingClientRect();
      if (!rect.width || !rect.height) continue;
      if (getComputedStyle(element).visibility === "hidden") continue;
      // Hidden by an ancestor that clips it to nothing (a visually hidden
      // field's control).
      if (element.closest("[inert], [aria-hidden=true]")) continue;
      // A ::before or ::after that extends the target (a 44 px ring, or a
      // row's whole area): its used size, which the style resolves to px.
      let width = rect.width;
      let height = rect.height;
      for (const pseudo of ["::before", "::after"]) {
        const style = getComputedStyle(element, pseudo);
        if (style.content === "none" || style.position !== "absolute") continue;
        width = Math.max(width, parseFloat(style.width) || 0);
        height = Math.max(height, parseFloat(style.height) || 0);
      }
      if (width < 43.5 || height < 43.5)
        small.push(
          `${element.getAttribute("aria-label") || element.textContent?.trim().slice(0, 30) || element.className} ${Math.round(width)}x${Math.round(height)}`,
        );
    }
    return small;
  });
}

/** Open a page and note each small target; the test goes on with the next page. */
async function check(page: Page, address: Address) {
  const hash = await arrive(page, address);
  expect.soft(await smallTargets(page), hash).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  test.skip(!isPhone(page), "Touch targets are a phone's.");
  await go(page, "today");
  await showChecks(page, "no_runner");
});

// Grouped by area, so that the workers share them.
const { Settings: settings, ...areas } = PAGES;
const settingsAreas = Object.groupBy(settings, (address) => {
  if (typeof address === "string") {
    if (address.startsWith("sources")) return "Job sources";
    if (address.startsWith("setup")) return "The first steps";
  }
  return "Settings";
});
for (const [area, pages] of Object.entries({ ...areas, ...settingsAreas }))
  test(`${area}: on a phone every control is a 44 px touch target`, async ({
    page,
  }) => {
    test.setTimeout(90000);
    for (const address of pages) await check(page, address);
  });

test("on a phone the groups of New and a hidden job have 44 px touch targets", async ({
  page,
}) => {
  const { warehouse } = await judgedJobs(page);
  await check(page, "today");
  await check(page, "jobs");
  await expect(groups(page)).toBeVisible();
  await check(page, `jobs?verdict=hidden&job=${warehouse.id}`);
  await expect(
    page
      .getByRole("button", { name: "Keep it", exact: true })
      .filter({ visible: true })
      .first(),
  ).toBeVisible();
  await leaveOnlyHidden(page);
  await check(page, "today");
  await expect(page.getByRole("link", { name: "See why" })).toBeVisible();
});
