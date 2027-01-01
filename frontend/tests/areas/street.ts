// Street, the list of all applications and how it is going.
import { expect, type Page } from "../fixtures";
import { HELD, showChecks } from "../matching";
import { call, leaveOnlyHidden } from "../session";
import {
  judgedScreen,
  updateScreens,
  showUpdate,
  type Address,
  type Screen,
} from "./screen";

/** A day with nothing to do: everything is sent and nothing is quiet for long. */
async function caughtUp(page: Page) {
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    // Every row, also for the header, which asks for one and the counts.
    const url = new URL(route.request().url());
    url.searchParams.set("limit", "200");
    url.searchParams.delete("offset");
    const response = await route.fetch({ url: url.href });
    const body = await response.json();
    const items = body.items.filter(
      (app: { stage: string; reminder: string | null; news_due: boolean }) =>
        ["applied", "interview"].includes(app.stage) &&
        !app.reminder &&
        !app.news_due,
    );
    // The header counts what waits at the desk from the same answer.
    for (const stage of Object.keys(body.stage_counts))
      body.stage_counts[stage] = items.filter(
        (app: { stage: string }) => app.stage === stage,
      ).length;
    return route.fulfill({
      response,
      json: { ...body, items, total: items.length },
    });
  });
}

/**
 * How it is going in the demo workspace, labeled "Example data": the docs
 * show no outcome numbers that could be read as anyone's own.
 */
async function exampleData(page: Page) {
  const going = page.getByRole("region", { name: "How it is going" });
  await going.locator(".told").evaluate((told) => {
    const label = document.createElement("p");
    label.className = "ch-soft";
    label.textContent = "Example data";
    told.before(label);
  });
  await expect(going.getByText("Example data")).toBeVisible();
}

export const pages: Address[] = [
  "today",
  "applications",
  "applications?stage=applied",
  "applications?section=stats",
];

export const screens: Screen[] = [
  judgedScreen("street-relevant", "today"),
  judgedScreen("street-none-fits", "today", { prepare: leaveOnlyHidden }),
  { name: "street", route: "today", wide: true },
  {
    name: "street-invitation",
    route: "today",
    sheet: true,
    open: async (page) => {
      await page.getByRole("button", { name: "They want to talk" }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
    },
  },
  ...updateScreens("street"),
  {
    name: "street-updated",
    route: "today",
    prepare: async (page) => {
      const { version } = await call(page, "/workspace");
      const data = await showUpdate(page);
      data.running = version;
      data.updated = true;
      data.notice = false;
      data.available = data.release_url = null;
    },
  },
  {
    name: "street-update-plan",
    route: "today",
    prepare: async (page) => {
      await showChecks(page, "quota_reserved", { plan: HELD });
      (await showUpdate(page)).installation = "ready";
    },
  },
  { name: "street-caught-up", route: "today", prepare: caughtUp },
  {
    name: "street-message",
    route: "today",
    prepare: async (page) => {
      const {
        items: [app],
      } = await call(page, "/applications?stage=applied&limit=1");
      await call(page, `/applications/${app.id}`, "PATCH", {
        expected_version: app.version,
        reply: { kind: "other" },
      });
      await caughtUp(page);
      await page.goto("about:blank");
    },
    open: async (page) => {
      await expect(
        page.getByRole("link", { name: /Open Notes/ }),
      ).toBeVisible();
    },
  },
  { name: "street-empty", route: "today", workspace: "empty" },
  {
    name: "applications",
    route: "applications",
  },
  {
    name: "applications-applied",
    route: "applications?stage=applied",
  },
  {
    name: "applications-stats",
    route: "applications?section=stats",
    open: exampleData,
  },
];
