// Settings, where jobs come from, the first steps and signing in.
import { companySearch } from "../company";
import type { Schema } from "../../src/api/client";
import {
  ABROAD,
  fakeDirectory,
  inRecovery,
  MANY,
  withMap,
  WITH_TERMS,
} from "../directory";
import { expect, type Page } from "../fixtures";
import {
  antigravity,
  HELD,
  program,
  readWhatGoes,
  showAi,
  showChecks,
  showPlan,
  showUsage,
} from "../matching";
import { answerPlaces, MANY_PLACES } from "../places";
import { proposal, running, showProposals } from "../proposals";
import { answerAt, call, go } from "../session";
import { SAMPLE_CV, updateScreens, type Address, type Screen } from "./screen";

// The browser-test server collects nothing, so a failing source and the answer to
// Test are given by a route.
const failingSources = async (page: Page) =>
  page.route(
    (url) => url.pathname === "/api/v1/sources",
    async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      const at = new Date(Date.now() - 2 * 3600_000).toISOString();
      body.items = body.items.map(
        (item: Record<string, unknown>, index: number) =>
          index === 0
            ? {
                ...item,
                last_error:
                  "Blocked by the site (HTTP 403). It may allow requests again later.",
                last_outcome: "failed",
                last_run: { id: "run-1", state: "failed", started_at: at },
              }
            : index === 1
              ? {
                  ...item,
                  enabled: false,
                }
              : {
                  ...item,
                  last_outcome: index === 2 ? "cancelled" : "succeeded",
                  last_run: {
                    id: `run-${index}`,
                    state: index === 2 ? "cancelled" : "succeeded",
                    started_at: at,
                    finished_at: at,
                    counts: { received: 24, created: 4 },
                  },
                  detect: {
                    count: 9,
                    p50_s: 740,
                    p90_s: 2100,
                    max_s: 3300,
                    no_time: 0,
                    excluded: 0,
                  },
                },
      );
      await route.fulfill({ response, json: body });
    },
  );
/** Add the same bounded Arbeitnow check to the source list and history. */
async function arbeitnowSource(page: Page) {
  const at = new Date(Date.now() - 3600_000).toISOString();
  const run = {
    id: "run-arbeitnow",
    source_id: "source-arbeitnow",
    source_name: "Arbeitnow",
    state: "succeeded",
    partial: true,
    created_at: at,
    started_at: at,
    finished_at: at,
    counts: { listed: 41, received: 41, created: 6, existing: 35 },
  };
  const source = {
    id: run.source_id,
    version: 1,
    name: run.source_name,
    kind: "arbeitnow",
    url: "",
    config: { max_pages: 2, visa_sponsorship: false },
    schedule: { kind: "interval", minutes: 60 },
    automatic_collection: true,
    enabled: true,
    counts: { found: run.counts.received },
    last_outcome: run.state,
    last_run: run,
  };
  for (const [path, item] of [
    ["/api/v1/sources", source],
    ["/api/v1/collection/runs", run],
  ] as const) {
    await page.route(
      (url) => url.pathname === path,
      async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        body.items.unshift(item);
        body.total++;
        await route.fulfill({ response, json: body });
      },
    );
  }
}

/** Open the last checks of all sources. */
async function openAllChecks(page: Page) {
  await page
    .getByRole("button", { name: "See the last checks of all sources" })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.waitForLoadState("networkidle");
}

/** Go on from the first step of the form with this kind of source. */
async function chooseKind(page: Page, kind: string) {
  await page.getByRole("radio", { name: kind }).check();
  await page.getByRole("button", { name: "Go on" }).click();
}

/** A careers page that chai cannot read, tested until the form names the way on. */
const unreadPage = (
  name: string,
  heading: string,
  {
    status,
    ...error
  }: {
    status: number;
    code: string;
    message: string;
    details?: object;
  },
): Screen => ({
  name: `sources-editor-${name}`,
  route: "sources/add",
  prepare: (page) =>
    page.route("**/api/v1/sources/preview", (route) =>
      route.fulfill({ status, json: { error } }),
    ),
  open: async (page) => {
    await chooseKind(page, "Follow one company");
    await page
      .getByLabel("Their careers page")
      .fill("https://careers.example.org/");
    await page.getByRole("button", { name: "Test it" }).click();
    const again = page.getByRole("button", { name: "Test it again" });
    const change = page.getByRole("button", { name: "Change the address" });
    await expect(again.or(change)).toBeVisible();
    if (await again.isVisible()) await again.click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  },
});

/** Settings › Connections names the default address, port 24240. */
const localOrigin = (page: Page) =>
  page.route("**/api/v1/workspace", async (route) => {
    const response = await route.fetch();
    const info = await response.json();
    await route.fulfill({
      response,
      json: { ...info, origin: "http://127.0.0.1:24240" },
    });
  });
/** Show a one-time owner test with a local answer, never a request to the site. */
function sitemapScreen(partial: boolean): Screen {
  const result: Schema<"SitemapPreviewResult"> = {
    status: "partial",
    automatic_collection: false,
    requests: 5,
    eligible: 5,
    attempted: 3,
    unchecked: 2,
    missing: 1,
    unavailable: 0,
    unsupported: 0,
    rejected: 0,
    denied: 0,
    filtered: 0,
    retry_at: null,
    items: [
      {
        title: "Pflegefachkraft (Teilzeit)",
        company: "Example Care",
        location: "Berlin",
        description_complete: true,
        url: "https://example.org/jobs/pflege",
      },
      {
        title: "Kitchen assistant",
        company: "Example Care",
        location: "Potsdam",
        description_complete: false,
        url: "https://example.org/jobs/kitchen",
      },
    ],
  };
  return {
    name: partial ? "sources-sitemap-partial" : "sources-sitemap",
    route: "sources/add",
    prepare: async (page) => {
      const origin = new URL(page.url()).origin;
      await page.route("**/*", async (route) => {
        const request = route.request();
        if (
          new URL(request.url()).origin === origin &&
          request.method() === "GET"
        )
          return route.continue();
        if (
          request.url() === origin + "/api/v1/sources/sitemap/preview" &&
          request.method() === "POST"
        )
          return route.fulfill({ json: result });
        await route.abort();
        throw Error("Unexpected request from the sitemap editor");
      });
    },
    open: async (page) => {
      const form = page.getByRole("dialog", { name: "Add a source" });
      await form
        .getByRole("button", { name: /test a careers sitemap/ })
        .click();
      await form
        .getByLabel("Address of the sitemap")
        .fill("https://example.org/careers.xml");
      await form.getByLabel("Path of the jobs").fill("/jobs");
      if (partial) {
        await form.getByRole("button", { name: "Test it" }).click();
        await expect(
          form.getByText("Only some jobs could be read"),
        ).toBeVisible();
      }
    },
  };
}

/** Two local feeds, either on a partial page or after one schedule conflict. */
async function sourceFeeds(page: Page, incomplete: boolean) {
  const items = ["Care assistants", "Bakers"].map((name, index) => ({
    name,
    id: `feed-${index}`,
    kind: "rss",
    url: `https://example.org/${index ? "bakery" : "care"}.xml`,
    enabled: index === 0,
    automatic_collection: true,
    config: {},
    version: 1,
    schedule: { kind: "interval", minutes: 30 },
  }));
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ json: { items, total: incomplete ? 501 : items.length } }),
  );
  if (incomplete) return;
  await page.route("/api/v1/sources/bulk", (route) => {
    items[0].schedule.minutes = 60;
    items[0].version = items[1].version = 2;
    return route.fulfill({
      json: {
        total: 2,
        succeeded: 1,
        failed: 1,
        items: [
          { index: 0, id: items[0].id, ok: true, version: 2, result: items[0] },
          {
            index: 1,
            id: items[1].id,
            ok: false,
            error: {
              status: 409,
              code: "conflict",
              message: "This record changed. Reload it before saving.",
            },
          },
        ],
      },
    });
  });
}

const box = (page: Page) =>
  page.getByRole("group", { name: "What happens when you confirm" });
/** Wait until the reviewed sources say what a confirmation does. */
const reviewed = (page: Page) =>
  expect(box(page).getByRole("button")).toBeVisible();
/** Confirm what is on screen and wait for what the box says of it. */
async function confirmReviewed(page: Page, outcome: string) {
  await page.getByRole("button", { name: /^Confirm/ }).click();
  await expect(box(page)).toContainText(outcome);
}
/** Confirm and look at the list again. */
async function confirmedReviewed(page: Page) {
  await page.getByRole("button", { name: /^Confirm/ }).click();
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await expect(box(page)).toContainText("This choice is confirmed");
}

// The reviewed sources in every state of their one confirmation.
const DIRECTORY: Screen[] = [
  { name: "directory-review", open: reviewed },
  {
    name: "directory-terms",
    prepare: async (page: Page) => {
      await fakeDirectory(page, { entries: WITH_TERMS });
    },
    open: reviewed,
  },
  {
    name: "directory-map",
    prepare: async (page: Page) => {
      await fakeDirectory(page, withMap());
    },
    open: reviewed,
  },
  {
    name: "directory-abroad",
    prepare: async (page: Page) => {
      await fakeDirectory(page, {
        entries: ABROAD,
        yours: ["Munich", "İstanbul"],
      });
    },
    open: reviewed,
  },
  { name: "directory-confirmed", open: confirmedReviewed },
  {
    name: "directory-rows",
    open: async (page: Page) => {
      await page.getByRole("button", { name: /^Confirm/ }).click();
      await expect(
        page.getByRole("row", { name: /^Reviewed: / }),
      ).toBeVisible();
    },
  },
  {
    // The person's own source keeps its schedule beside the reviewed ones.
    name: "directory-beside-own",
    prepare: async (page: Page) => {
      await call(page, "/sources", "POST", {
        name: "Remote Python jobs feed",
        kind: "rss",
        config: { url: "https://example.org/jobs/remote-python.rss" },
        enabled: true,
      });
    },
    open: async (page: Page) => {
      await page.getByRole("button", { name: /^Confirm/ }).click();
      await expect(
        page.getByRole("row", { name: "Remote Python jobs feed" }),
      ).toBeVisible();
    },
  },
  {
    name: "directory-cities",
    prepare: async (page: Page) => {
      await fakeDirectory(page, { stopping: true, yours: ["Munich"] });
    },
    open: async (page: Page) => {
      await reviewed(page);
      const change = page.getByRole("button", { name: "Change", exact: true });
      if (await change.isVisible()) await change.click();
      await page.getByRole("checkbox", { name: "Leipzig 1" }).check();
      await page
        .getByRole("checkbox", { name: "Example Board Germany" })
        .uncheck();
      await expect(box(page)).toContainText("2 sources start");
    },
  },
  {
    name: "directory-many",
    prepare: async (page: Page) => {
      await fakeDirectory(page, { entries: MANY });
    },
    open: reviewed,
  },
  {
    name: "directory-changed",
    open: async (page: Page) => {
      await reviewed(page);
      await call(page, "/sources", "POST", {
        name: "My German board",
        kind: "arbeitnow",
        config: {},
        enabled: false,
      });
      await confirmReviewed(page, "Not confirmed: this list changed");
    },
  },
  {
    name: "directory-lost",
    prepare: (page: Page) =>
      page.route("**/directory/confirm", (route) => route.abort()),
    open: (page: Page) => confirmReviewed(page, "Confirmed now: nothing."),
  },
  {
    name: "directory-offline",
    open: async (page: Page) => {
      // Another computer: the one that runs chai needs no network.
      const origin = "http://chai.example.test";
      await answerAt(page, origin);
      await page.goto(`${origin}/#sources/reviewed`);
      await reviewed(page);
      await page.context().setOffline(true);
      await expect(box(page)).toContainText("You are offline");
    },
  },
  {
    name: "directory-waiting",
    prepare: async (page: Page) => {
      await call(page, "/collection", "PATCH", {
        enabled: false,
        expected_version: (await call(page, "/collection")).version,
      });
    },
    open: confirmedReviewed,
  },
  {
    name: "directory-recovery",
    prepare: inRecovery,
    open: (page: Page) =>
      expect(box(page)).toContainText("First look at your data"),
  },
].map((screen): Screen => ({
  ...screen,
  route: "sources/reviewed",
  workspace: "empty",
}));

/** Capture both the filled local link and the instructions for a manual code. */
function firstOwner(filled: boolean): Screen {
  return {
    name: filled ? "first-owner" : "first-owner-manual",
    route: "today",
    signedOut: true,
    before: async (page) => {
      await page.route("**/api/v1/auth/session", (route) =>
        route.fulfill({
          json: { configured: false, setup_code: true, authenticated: false },
        }),
      );
      if (filled) await page.goto("/#setup?code=K7QM-3XPA");
      await page.reload();
    },
  };
}

/** Names of your work, with what an AI made of it so far. */
const names = (
  name: string,
  now: Parameters<typeof showProposals>[1],
  open?: Screen["open"],
): Screen => ({
  name: `names-${name}`,
  route: "sources/names",
  prepare: async (page) => {
    await showProposals(page, now);
  },
  open,
});
/** The question before anything is sent. */
const mayItSend = async (page: Page) => {
  await page.getByRole("button", { name: "Find names of my work" }).click();
  await page.getByText("Show the text chai sends").click();
};

export const pages: Address[] = [
  "sources",
  "sources/names",
  "sources/reviewed",
  "sources/add",
  "settings",
  "settings?section=account",
  "settings?section=agents",
  "settings?section=preparation",
  "settings?section=mobile",
  "settings?section=data",
  "settings?section=advanced",
  "setup",
  "setup?step=ai",
  "setup?step=about&ask=who",
  "setup?step=jobs",
  "setup?step=cv",
  "setup?step=done",
];

export const screens: Screen[] = [
  {
    name: "settings-company-searches",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await companySearch(page);
    },
    open: (page) =>
      page
        .getByRole("switch", { name: "Look up companies" })
        .scrollIntoViewIfNeeded(),
  },
  { name: "sign-in", route: "today", signedOut: true },
  firstOwner(true),
  firstOwner(false),
  { name: "setup", route: "setup", workspace: "empty" },
  {
    name: "setup-ai",
    route: "setup?step=ai",
    workspace: "empty",
    prepare: async (page) => {
      await showAi(page);
    },
    open: (page) => page.getByRole("radio", { name: /^Claude Code/ }).check(),
  },
  { name: "setup-name", route: "setup?step=about", workspace: "empty" },
  {
    name: "setup-work",
    route: "setup?step=about&ask=work",
    workspace: "empty",
    open: async (page) => {
      await page.getByLabel("In your own words").fill("Backend engineer");
      await expect(page.getByText("Chai keeps it like this:")).toBeVisible();
    },
  },
  {
    name: "setup-place",
    route: "setup?step=about&ask=place",
    workspace: "empty",
  },
  {
    name: "setup-languages",
    route: "setup?step=about&ask=languages",
    workspace: "empty",
  },
  {
    name: "setup-who",
    route: "setup?step=about&ask=who",
    workspace: "empty",
    open: (page) => page.getByRole("radio", { name: /^Black hair/ }).check(),
  },
  { name: "setup-jobs", route: "setup?step=jobs", workspace: "empty" },
  {
    name: "setup-jobs-one",
    route: "setup?step=jobs",
    workspace: "empty",
    open: (page) => page.getByText("I have one job already").click(),
  },
  {
    name: "setup-jobs-details",
    route: "setup?step=jobs",
    workspace: "empty",
    open: async (page) => {
      await page.getByText("I have one job already").click();
      await page
        .getByRole("region", { name: "First steps" })
        .getByRole("button", { name: "Add a job" })
        .click();
      const form = page.getByRole("dialog", { name: "Add a job" });
      await form
        .getByLabel("Its address, or its whole text")
        .fill("Robotics engineer\nBuild and test robots for small workshops.");
      await form.getByRole("button", { name: "Read it" }).click();
      await expect(form.getByLabel("Job title")).toBeVisible();
    },
  },
  { name: "setup-cv", route: "setup?step=cv", workspace: "empty" },
  { name: "setup-done", route: "setup?step=done", workspace: "empty" },
  {
    name: "setup-review-checks",
    route: "setup?step=done",
    workspace: "empty",
    prepare: async (page) => {
      await showAi(page, {
        claude: program("signed_in", { login_version: "a".repeat(64) }),
      });
      await go(page, "setup?step=ai");
      await page.getByRole("button", { name: "Go on", exact: true }).click();
      await call(page, "/jobs", "POST", {
        title: "Software developer",
        company: "Birkensteg",
        posting: "Build tools to track orders.",
      });
    },
  },
  {
    name: "setup-done-ai",
    route: "setup?step=done",
    prepare: async (page) => {
      await showChecks(page, "judging");
    },
  },
  {
    name: "setup-done-ask",
    route: "setup?step=done",
    prepare: async (page) => {
      await showAi(page, { claude: program() });
      await go(page, "setup?step=ai");
      await page.getByRole("button", { name: "Go on", exact: true }).click();
    },
    open: async (page) => {
      await expect(
        page.getByRole("button", { name: "See what goes" }),
      ).toBeVisible();
    },
  },
  {
    name: "names-by-hand",
    route: "sources/names",
    prepare: async (page) => {
      await showAi(page, {});
    },
    open: (page) =>
      page
        .getByLabel("Job titles, one per line")
        .fill("Bookkeeper\nAccounting clerk\nPayroll clerk"),
  },
  {
    name: "names-other-titles",
    route: "sources/names",
    prepare: async (page) => {
      await showAi(page, {});
    },
    open: async (page) => {
      const titles = page.getByLabel("Job titles, one per line");
      const goOn = page.getByRole("button", { name: "Go on" });
      await titles.fill("Bookkeeper");
      await page.getByLabel("Country").selectOption("austria");
      await goOn.click();
      await page.getByLabel("Job title").fill("Payroll assistant");
      await page.getByRole("button", { name: "Back" }).click();
      await titles.fill("Accounting clerk");
      await goOn.click();
      await expect(page.getByText("You changed the searches")).toBeVisible();
    },
  },
  names("start", null),
  names("permission", null, mayItSend),
  {
    ...names("which-ai", null, async (page) => {
      await page.getByRole("button", { name: "Find names of my work" }).click();
      await page.getByText("Which AI may chai ask?").waitFor();
    }),
    prepare: async (page) => {
      await showProposals(page);
      await showAi(page, { claude: program(), codex: program("signed_out") });
      await showChecks(page, "pending_login", { harness: "codex" });
    },
  },
  {
    ...names("other-account", null, mayItSend),
    prepare: async (page) => {
      await showProposals(page);
      await showAi(page);
      await showChecks(page, "judging", { account: "work@example.org" });
    },
  },
  names("working", running()),
  names("choose", proposal()),
  names("titles-only", proposal(), (page) =>
    page.getByRole("checkbox", { name: "Indeed" }).uncheck(),
  ),
  names("titles-refused", proposal(), async (page) => {
    await page.route("**/api/v1/preferences/looking_for", (route) =>
      route.fulfill({ status: 409, json: {} }),
    );
    await page.getByRole("button", { name: "Add 4 searches" }).click();
    await expect(page.getByText("Nothing was added.")).toBeVisible();
  }),
  names("outdated", proposal({ outdated: true })),
  names("stopped", proposal({ state: "stopped" })),
  names("failed", proposal({ state: "failed", code: "unusable_answer" })),
  names("partly-added", proposal(), async (page) => {
    await page.route("**/api/v1/sources/batch", (route) => {
      const [item] = route.request().postDataJSON().items;
      const ok = item.config.query !== "Buchhalterin";
      return route.fulfill({
        json: {
          items: [
            {
              index: 0,
              ok,
              error: ok ? null : { message: "This place is not known." },
            },
          ],
        },
      });
    });
    await page.getByRole("button", { name: "Add 4 searches" }).click();
    await expect(page.getByText("Not added.")).toBeVisible();
  }),
  { name: "sources", route: "sources" },
  {
    name: "sources-names-waiting",
    route: "sources",
    prepare: async (page) => {
      await showProposals(page, proposal());
    },
  },
  {
    name: "sources-new-reviewed",
    route: "sources",
    prepare: async (page) => {
      await fakeDirectory(page, { waiting: 12 });
    },
  },
  { name: "sources-states", route: "sources", prepare: failingSources },
  {
    name: "sources-incomplete",
    route: "sources",
    prepare: (page) => sourceFeeds(page, true),
  },
  {
    name: "sources-bulk-result",
    route: "sources",
    prepare: (page) => sourceFeeds(page, false),
    open: async (page) => {
      await page.getByLabel("How often").selectOption("60");
      await page.getByRole("button", { name: "Look every hour" }).click();
      await expect(page.getByText(/Changed 1 source\./)).toBeVisible();
    },
  },
  { name: "sources-empty", route: "sources", workspace: "empty" },
  ...DIRECTORY,
  { name: "sources-checks", route: "sources", open: openAllChecks },
  {
    name: "sources-editor-test",
    route: "sources/add",
    prepare: (page) =>
      page.route("**/api/v1/sources/preview", (route) =>
        route.fulfill({
          json: {
            kind: "sites",
            total: 14,
            preview_limit: 20,
            items: [
              ["Backend Engineer", "Cobalt Telecom", "Amsterdam"],
              ["Senior Python Developer", "Fernhill Mobility", "Amsterdam"],
              ["Platform Engineer", "Meridian Insurance Group", "Amstelveen"],
              ["Backend Engineer, Data", "Kelpie Labs", "Amsterdam · Hybrid"],
              ["Software Engineer, APIs", "Tessellate Maps", "Utrecht"],
              ["Python Backend Engineer", "Freightwise", "Amsterdam"],
            ].map(([title, company, location]) => ({
              title,
              company,
              location,
            })),
            diagnostics: [
              {
                provider: "indeed",
                message: "Indeed takes a little longer.",
              },
            ],
          },
        }),
      ),
    open: async (page) => {
      await chooseKind(page, "Search job sites");
      const form = page.getByRole("dialog", { name: "Add a source" });
      await form.getByLabel("Words", { exact: true }).fill("backend engineer");
      await form.getByLabel("Place").fill("Amsterdam");
      await form.getByLabel("Country").selectOption("netherlands");
      await form.getByRole("button", { name: "Test it" }).click();
      await expect(form.getByText("14 jobs found")).toBeVisible();
    },
  },
  {
    name: "sources-editor-places",
    route: "sources/add",
    prepare: async (page) => {
      await answerPlaces(page, MANY_PLACES, {
        yours: ["München"],
        around:
          "München,Berlin,Hamburg,Leipzig,Frankfurt am Main,Köln,Stuttgart".split(
            ",",
          ),
      });
    },
    open: async (page) => {
      await chooseKind(page, "Follow one company");
      await page
        .getByLabel("Their careers page")
        .fill("https://jobs.halcyon.example.org/");
      await page.getByRole("button", { name: "Test it" }).click();
      await expect(page.getByText("350 of 920 jobs fit")).toBeVisible();
      await expect(page.getByText("Where could you work?")).toBeVisible();
    },
  },
  {
    name: "sources-arbeitnow",
    route: "sources",
    prepare: arbeitnowSource,
    open: openAllChecks,
  },
  {
    name: "sources-editor-arbeitnow",
    route: "sources/add",
    prepare: (page) =>
      page.route("**/api/v1/sources/preview", (route) =>
        route.fulfill({
          json: {
            kind: "arbeitnow",
            total: 4,
            listed: 4,
            preview_limit: 20,
            items: [
              ["Platform Engineer (m/w/d)", "Cobalt Telecom GmbH", "Munich"],
              ["Data Analyst", "Fernhill Mobility", "Gilching"],
              ["Backend Developer", "Kelpie Labs", "Berlin/Remote"],
              ["Product Manager", "Tessellate Maps", ""],
            ].map(([title, company, location]) => ({
              title,
              company,
              location,
            })),
            diagnostics: [],
          },
        }),
      ),
    open: async (page) => {
      await chooseKind(page, "Arbeitnow");
      await page.getByRole("button", { name: "Test it" }).click();
      await expect(page.getByText("4 jobs found")).toBeVisible();
    },
  },
  unreadPage("no-jobs", "Chai could not find jobs there", {
    status: 422,
    code: "unsupported_source",
    message:
      "This page does not lead to one list of jobs that chai can read. Open their list in your browser and paste its address.",
  }),
  unreadPage("silent", "This site does not answer chai", {
    status: 502,
    code: "source_unavailable",
    message: "The site could not be reached. Try again later.",
  }),
  unreadPage("refused", "This site does not answer chai", {
    status: 502,
    code: "source_http",
    message: "Chai could not get the page from the site (HTTP 403).",
    details: { http_status: 403 },
  }),
  sitemapScreen(false),
  sitemapScreen(true),
  { name: "settings", route: "settings", wide: true },
  { name: "settings-account", route: "settings?section=account" },
  {
    name: "settings-phone",
    route: "settings?section=mobile",
    open: async (page) => {
      await page.getByRole("switch", { name: "Open chai on my phone" }).click();
      await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible();
    },
  },
  {
    name: "settings-agents",
    route: "settings?section=agents",
    // The address as an installation shows it, not the test server's port.
    prepare: localOrigin,
    // The Codex line, beside Claude Code in the docs.
    open: async (page) => {
      await page.getByRole("tab", { name: "Codex" }).click();
      await expect(page.getByText(/^codex mcp add chai-mcp/)).toBeVisible();
    },
  },
  {
    name: "settings-token",
    route: "settings?section=agents",
    prepare: localOrigin,
    open: async (page) => {
      await page.getByRole("button", { name: "New key" }).click();
      const dialog = page.getByRole("dialog", {
        name: "New key for an agent or script",
      });
      await dialog.getByLabel("Name", { exact: true }).fill("Claude Code");
      await dialog.getByRole("button", { name: "Make a key" }).click();
      await expect(
        page.getByRole("dialog", { name: "Copy your key" }),
      ).toBeVisible();
    },
  },
  ...(
    [
      "off",
      "no_runner",
      "judging",
      "helper_failed",
      "codex_warning",
      "account_changed",
      "pending_login",
      "pending_quota",
      "quota_reserved",
    ] as const
  ).map((state): Screen => ({
    name:
      state === "off" ? "settings-preparation" : `settings-matching-${state}`,
    route: "settings?section=preparation",
    prepare: async (page) => {
      if (state === "codex_warning") {
        await showAi(page, { codex: program() });
        await showChecks(page, state, { harness: "codex", resume_at: null });
        return;
      }
      await showAi(page, state === "no_runner" ? {} : { claude: program() });
      await showChecks(
        page,
        state,
        state === "account_changed"
          ? { account: "previous@example.org" }
          : state === "quota_reserved"
            ? { plan: HELD }
            : {},
      );
    },
  })),
  {
    name: "settings-ai-background",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, { claude: program() });
      await showChecks(page, "off");
      await page.reload();
      await readWhatGoes(page);
      await page.getByText("Totals, counted").waitFor();
    },
  },
  {
    name: "settings-ai-unnamed",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, {
        codex: program("signed_in", {
          account: null,
          adds_global_instructions: true,
        }),
      });
    },
  },
  {
    name: "settings-ai-antigravity",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, {
        claude: program("signed_out"),
        antigravity: antigravity(),
      });
    },
  },
  {
    name: "settings-ai-two",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, {
        claude: program("signed_in", { account: "work@example.org" }),
        codex: program(),
      });
    },
  },
  {
    name: "settings-ai-model",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page);
      await showChecks(page, "judging", {
        models: { claude: "sonnet", codex: null, antigravity: null },
        efforts: { claude: "low", codex: null, antigravity: null },
      });
      await page.reload();
      await page
        .getByText("Other harnesses on this computer", { exact: true })
        .click();
      await page
        .getByLabel("Model for CVs, skills, chat and search suggestions, Codex")
        .selectOption("Another one…");
    },
  },
  {
    name: "settings-ai-recheck",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, { codex: program() });
      await showChecks(page, "judging", {
        harness: "codex",
        recheck: { jobs: 296, version: "a".repeat(64), later: true },
      });
    },
  },
  {
    name: "settings-ai-signed-out",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, { claude: program("signed_out") });
    },
  },
  {
    name: "settings-ai-usage",
    route: "settings?section=preparation",
    prepare: showUsage,
  },
  {
    name: "settings-ai-plan",
    route: "settings?section=preparation",
    prepare: async (page) => {
      await showAi(page, { claude: program() });
      await showChecks(page, "quota_reserved", { plan: HELD });
      await showPlan(page, [
        { minutes: 300, used_percent: 30, resets_at: HELD.short!.until },
        { minutes: 10_080, used_percent: 41, resets_at: HELD.long!.until },
      ]);
    },
  },
  { name: "settings-ai-none", route: "settings?section=preparation" },
  {
    name: "settings-matching-token",
    route: "settings?section=agents",
    prepare: async (page) => {
      await localOrigin(page);
      await page.route("**/api/v1/tokens", (route) =>
        route.fulfill({
          json: {
            total: 1,
            items: [
              {
                id: "example",
                name: "chai match",
                kind: "agent",
                scope: "matching",
                state: "active",
                created_at: "2026-12-22T09:00:00Z",
                expires_at: "2027-03-22T09:00:00Z",
              },
            ],
          },
        }),
      );
    },
  },
  { name: "settings-data", route: "settings?section=data" },
  {
    name: "settings-restore",
    route: "settings?section=data",
    open: async (page) => {
      await page.getByRole("button", { name: "Restore a backup" }).click();
      await expect(
        page.getByRole("dialog", { name: "Restore a backup" }),
      ).toBeVisible();
    },
  },
  {
    name: "settings-restore-unknown",
    route: "settings?section=data",
    sheet: true,
    open: async (page) => {
      await page.route("**/api/v1/backup/restore", (route) => route.abort());
      await page.getByRole("button", { name: "Restore a backup" }).click();
      const sheet = page.getByRole("dialog", { name: "Restore a backup" });
      await sheet.locator("input[type=file]").setInputFiles({
        name: "chai-backup.sqlite",
        mimeType: "application/vnd.sqlite3",
        buffer: Buffer.from("synthetic"),
      });
      await sheet.getByRole("checkbox").check();
      await sheet.getByRole("button", { name: "Replace everything" }).click();
      await expect(sheet).toContainText("Chai cannot tell");
    },
  },
  { name: "settings-advanced", route: "settings?section=advanced" },
  ...updateScreens("settings"),
];
