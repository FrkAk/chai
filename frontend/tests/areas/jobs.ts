// Jobs, one job, what was put aside, and Add a job.
import { companySearch, webProfile } from "../company";
import { expect, type Page } from "../fixtures";
import { ad, failedCheck, groups, job, slip } from "../ads";
import { call, fillStore } from "../session";
import type { Workspace } from "../snapshot";
import { first, judgedScreen, type Address, type Screen } from "./screen";

/** The new jobs once an agent has judged some: the groups, or one of the jobs. */
const judged = (
  name: string,
  hash: string,
  options: Parameters<typeof judgedScreen>[2] = {},
): Screen => ({
  ...judgedScreen(name, hash, options),
  open: async (page) => {
    await expect(
      options.job
        ? page.getByRole("complementary", { name: "What to make of it" })
        : groups(page),
    ).toBeVisible();
    await options.open?.(page);
  },
});
/** Put this into Add a job, and let chai read it. */
async function paste(page: Page, words: string) {
  const sheet = page.getByRole("dialog", { name: "Add a job" });
  await sheet.getByLabel("Its address, or its whole text").fill(words);
  await sheet.getByRole("button", { name: "Read it" }).click();
  return sheet;
}
/** The same with the sheet opened first. */
async function pasted(page: Page, words: string) {
  await page
    .getByRole("banner")
    .getByRole("button", { name: "Add a job", exact: true })
    .click();
  return paste(page, words);
}
/** A button of the opened page, at the side or at the thumb. */
const press = (page: Page, name: string | RegExp) =>
  page
    .getByRole("main")
    .getByRole("button", { name, exact: true })
    .filter({ visible: true })
    .first()
    .click();

/** A failed source check with and without jobs to review. */
function jobsSourceFailure(workspace: Workspace): Screen {
  return {
    name:
      workspace === "demo"
        ? "jobs-source-failure"
        : "jobs-source-failure-empty",
    workspace,
    route: "jobs",
    prepare: async (page) => {
      const collection = await call(page, "/collection");
      await page.route("**/api/v1/collection", (route) =>
        route.fulfill({
          json: {
            ...collection,
            source_count: collection.source_count || 1,
            sources_failing: 1,
          },
        }),
      );
    },
    open: async (page) => {
      await expect(
        page
          .getByText(/^1 source could not be read\.$|^Sources, 1 not read$/)
          .filter({ visible: true })
          .first(),
      ).toBeVisible();
      await expect(
        workspace === "demo"
          ? ad(page, "").first()
          : page.getByRole("heading", { name: "That is all for today" }),
      ).toBeVisible();
    },
  };
}

/** Before Start, the only source or all visits are paused. */
function pausedBeforeStart(pause: "source" | "collection"): Screen {
  return {
    name: `jobs-before-start-${pause}-paused`,
    workspace: "empty",
    route: "jobs",
    prepare: async (page) => {
      await call(page, "/sources", "POST", {
        name: "Example",
        kind: "greenhouse",
        config: { board: "example" },
        enabled: pause === "collection",
      });
      if (pause === "collection")
        await call(page, "/collection", "PATCH", {
          enabled: false,
          expected_version: (await call(page, "/collection")).version,
        });
      await page.goto("about:blank");
    },
    open: async (page) => {
      await expect(
        page
          .getByRole("paragraph")
          .getByRole("link", { name: "See the sources" }),
      ).toBeVisible();
      await expect(page.getByRole("link", { name: "Go to Start" })).toHaveCount(
        0,
      );
    },
  };
}

/** The Hamburg job came from Arbeitnow: its row and detail say so and link back. */
const arbeitnowJob = async (page: Page) =>
  page.route(
    (url) => /^\/api\/v1\/jobs(\/[^/]+)?$/.test(url.pathname),
    async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const via = (job: { company: string; metadata?: object }) =>
        job.company === "Stoneharbor Logistics"
          ? {
              ...job,
              source: "arbeitnow",
              metadata: {
                ...job.metadata,
                source: "arbeitnow",
                via: "arbeitnow",
              },
            }
          : job;
      await route.fulfill({
        response,
        json: body.items ? { ...body, items: body.items.map(via) } : via(body),
      });
    },
  );

/** The bakery's posting is one its source no longer lists. */
const unlistOne = (page: Page) =>
  page.route(
    (url) =>
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("triage") === "new",
    async (route) => {
      const url = new URL(route.request().url());
      const unlisted = url.searchParams.get("verdict") === "unlisted";
      if (unlisted) url.searchParams.set("verdict", "unchecked");
      const response = await route.fetch({ url: url.href });
      const body = await response.json();
      if (body.counts) {
        body.counts.verdicts.unchecked -= 1;
        body.counts.verdicts.unlisted += 1;
      }
      if (unlisted) {
        body.items = body.items
          .filter(
            (job: { company: string }) => job.company === "Backhaus Lindner",
          )
          .map((job: { signals: object }) => ({
            ...job,
            signals: { ...job.signals, no_longer_listed: true },
          }));
        body.total = body.items.length;
      }
      await route.fulfill({ response, json: body });
    },
  );

export const pages: Address[] = [
  "jobs",
  "jobs?section=dismissed",
  "jobs?section=dismissed&dismissed_by=agent",
  "jobs?section=all",
  "jobs?signal=likely_duplicate",
  /** A job with every kind of signal: a likely duplicate of a job in progress. */
  async (page) =>
    `jobs?job=${await first(page, "/jobs?signal=likely_duplicate&limit=1")}`,
];

export const screens: Screen[] = [
  {
    name: "job-failed-check",
    route: async (page) => (await failedCheck(page)).route,
    open: async (page) => {
      await expect(
        page.getByRole("button", { name: "Check it now" }),
      ).toBeVisible();
    },
  },
  judged("jobs-relevant", "jobs"),
  judged("jobs-relevant-job", "jobs?", { job: "office" }),
  judged("jobs-all-new", "jobs?verdict=all"),
  judged("jobs-unchecked", "jobs?verdict=unchecked"),
  judged("jobs-unlisted", "jobs?verdict=unlisted", {
    prepare: unlistOne,
  }),
  judged("jobs-hidden", "jobs?verdict=hidden", { changed: true }),
  judged("jobs-hidden-job", "jobs?verdict=hidden&", {
    job: "warehouse",
    changed: true,
  }),
  judged("jobs-kept", "jobs?verdict=hidden&", {
    job: "warehouse",
    open: async (page) => {
      await press(page, "Keep it");
      await expect(slip(page)).toContainText("Kept");
      await press(page, "Back to the jobs");
      await groups(page).getByRole("tab", { name: "Worth a look" }).click();
      await expect(page.getByText("Kept by you").first()).toBeVisible();
    },
  }),
  judged("jobs-relevant-empty", "jobs?company=Rhein%20Logistik"),
  { name: "jobs", route: "jobs" },
  jobsSourceFailure("demo"),
  jobsSourceFailure("empty"),
  pausedBeforeStart("source"),
  pausedBeforeStart("collection"),
  {
    name: "jobs-employer",
    route: async (page) => {
      const state = await companySearch(page);
      state.data.allowed = "claude";
      state.data.model = "sonnet";
      const company = "Example Meadow";
      const current = await job(page, "Platform engineer", {
        company: company + " GmbH",
      });
      await page.route(`**/jobs/${current.id}/employer`, async (route) => {
        const response = await route.fetch();
        await route.fulfill({
          response,
          json: { ...(await response.json()), profile: webProfile() },
        });
      });
      const other = await job(page, "Data engineer", {
        company: company + " SE",
        posting: "Salary: $70,000 up to $95,000 per year",
      });
      await call(page, `/jobs/${other.id}/notes`, "POST", {
        body: "Ask about the team in Berlin.",
      });
      await call(page, "/applications/batch", "POST", {
        items: [{ job_id: other.id }],
      });
      return `jobs?job=${current.id}`;
    },
    open: async (page) => {
      const block = page.getByRole("region", { name: "At this employer" });
      await block.getByText("1 other saved ad").click();
      await block.getByText("1 note").click();
      await page.evaluate(() => window.scrollTo(0, 0));
    },
  },
  {
    name: "jobs-selected",
    route: async (page) =>
      `jobs?job=${await first(page, "/jobs?signal=likely_duplicate&triage=new&limit=1")}`,
    wide: true,
  },
  {
    name: "jobs-arbeitnow",
    route: async (page) =>
      `jobs?job=${await first(page, "/jobs?q=Stoneharbor&limit=1")}`,
    prepare: arbeitnowJob,
    wide: true,
  },
  {
    name: "jobs-bulk",
    route: "jobs",
    open: async (page) => {
      await ad(page, "").first().getByRole("link").first().focus();
      await page.keyboard.press("x");
      await page.keyboard.press("Shift+J");
      await page.keyboard.press("Shift+J");
      await expect(page.getByText("3 picked")).toBeVisible();
    },
  },
  {
    name: "jobs-filter",
    route: "jobs",
    open: async (page) => {
      await press(page, "Filter");
      await expect(
        page.getByRole("combobox", { name: "Place", exact: true }),
      ).toBeVisible();
    },
  },
  {
    name: "jobs-dismissed",
    route: "jobs?section=dismissed&dismissed_by=agent",
    // The one whose reason quotes a line of what is looked for.
    open: async (page) => {
      await expect(
        page.getByText(/remote within Europe/).first(),
      ).toBeVisible();
    },
  },
  { name: "jobs-all", route: "jobs?section=all" },
  { name: "jobs-empty", route: "jobs?q=no%20job%20has%20this%20title" },
  {
    name: "jobs-add-dialog",
    route: "jobs",
    open: async (page) => {
      await page
        .getByRole("banner")
        .getByRole("button", { name: "Add a job", exact: true })
        .click();
      await expect(page.getByRole("dialog")).toBeVisible();
    },
  },
  {
    name: "jobs-add-title",
    route: "jobs",
    sheet: true,
    open: async (page) => {
      const sheet = await pasted(page, "Night baker");
      await expect(sheet).toContainText("Without the text, AI cannot");
    },
  },
  {
    name: "jobs-add-another-text",
    route: "jobs",
    sheet: true,
    open: async (page) => {
      const sheet = await pasted(page, "Night baker\n\nWe bake at night.");
      await sheet.getByLabel("Company").fill("Example Bakery");
      await sheet.getByRole("button", { name: "Back" }).click();
      await paste(page, "Day baker\n\nWe bake by day.");
      await expect(sheet.getByRole("alert")).toBeVisible();
    },
  },
  {
    name: "jobs-add-too-long",
    route: "jobs",
    sheet: true,
    open: async (page) => {
      const sheet = await pasted(page, `${"We bake at night. ".repeat(11200)}`);
      await expect(sheet).toContainText("too long");
    },
  },
  {
    name: "jobs-add-no-room",
    route: "jobs",
    sheet: true,
    open: async (page) => {
      await fillStore(page);
      const sheet = await pasted(page, "Night baker\n\nWe bake at night.");
      await sheet.getByRole("button", { name: "Close" }).click();
      await expect(sheet.getByRole("alert")).toBeVisible();
    },
  },
  {
    name: "jobs-add-compared",
    route: "jobs",
    sheet: true,
    open: async (page) => {
      const url = "https://jobs.example.org/night-baker";
      const made = await job(page, "Night baker", { url });
      await page.route("**/api/v1/jobs", (route) =>
        route.request().method() === "POST"
          ? route.fulfill({
              json: { ...made, created: true, needs_text: false },
            })
          : route.fallback(),
      );
      const sheet = await pasted(page, url);
      await sheet.getByLabel("Company").fill("Example Bakery");
      await call(page, `/jobs/${made.id}`, "PATCH", {
        expected_version: made.version,
        company: "Sample Bakery",
      });
      await sheet.getByRole("button", { name: "Keep it" }).click();
      await expect(
        page.getByRole("dialog", { name: "Changed somewhere else" }),
      ).toBeVisible();
    },
  },
];
