import type { Schema } from "../src/api/client";
import { goTimed, hold } from "./ads";
import { inRecovery } from "./directory";
import { showChecks } from "./matching";
import { test, expect, type Page } from "./fixtures";
import {
  answerAt,
  answersAgain,
  call,
  comeBack,
  connected,
  findings,
  fitsViewport,
  go,
  isPhone,
  oldLine,
  settled,
  stopAnswering,
  themes,
  useTheme,
} from "./session";

// Where jobs come from: the list of sources, the one that is open beside it,
// and what is said about all of them. The browser-test server runs no checks,
// so one stays queued until it is stopped. Nothing here reaches a job site.

const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
const row = (page: Page, name: string) => page.getByRole("row", { name });
const slip = (page: Page) => page.locator(".ch-slip");
const beside = (page: Page, name: string) =>
  page.getByRole("region", { name, exact: true });
const often = (page: Page) => page.getByRole("combobox", { name: "How often" });
const all = (page: Page) => page.getByRole("button", { name: "Check all now" });
/** The sentence about all sources. */
const band = (page: Page) => page.locator(".ch-trouble").first();

/** Open a source beside the list. */
async function open(page: Page, name: string) {
  await row(page, name)
    .getByRole("button", { name: `More about ${name}` })
    .click();
  const sheet = beside(page, name);
  await expect(sheet).toBeVisible();
  return sheet;
}

async function sourceNamed(page: Page, name: string) {
  return (await call(page, "/sources?limit=500")).items.find(
    (item: { name: string }) => item.name === name,
  );
}

/** A board that is checked for the first time as soon as it is saved. */
async function board(page: Page) {
  const name = unique("Synthetic company");
  await go(page, "today");
  await call(page, "/sources", "POST", {
    name,
    kind: "greenhouse",
    url: "https://boards.greenhouse.io/synthetic",
    enabled: true,
  });
  return name;
}

/** A paused feed that can still be checked by hand. */
function feed(
  number: number,
  more: Partial<Schema<"Source">> = {},
): Schema<"Source"> {
  const at = "2026-01-01T00:00:00Z";
  return {
    id: `S-${number}`,
    name: `Feed ${number}`,
    kind: "rss",
    url: `https://example.org/jobs/${number}.xml`,
    config: {},
    filters: {},
    counts: {},
    enabled: false,
    managed: false,
    automatic_collection: true,
    schedule: { kind: "interval", minutes: 30 },
    version: number,
    created_at: at,
    updated_at: at,
    ...more,
  };
}
const BLOCKED = "Public LinkedIn access is blocked (HTTP 403). Retry later.";
/**
 * Ten in the morning UTC, for a page whose clock is held there: a check of
 * two hours ago then never was yesterday.
 */
const MORNING = new Date().setUTCHours(10, 0, 0, 0);
/** A feed whose last check the site refused. */
const blocked = (number: number) =>
  feed(number, {
    enabled: true,
    last_outcome: "failed",
    last_error: BLOCKED,
    last_run: {
      id: "R-1",
      state: "failed",
      finished_at: new Date(MORNING - 7_200_000).toISOString(),
    },
  });

/** Serve these sources and block all but local reads and explicit answers. */
async function serve(
  page: Page,
  baseURL: string | undefined,
  items: Schema<"Source">[],
  total = items.length,
) {
  await page.route("**/*", async (route, request) => {
    const url = new URL(request.url());
    if (url.origin !== baseURL || request.method() !== "GET") {
      await route.abort();
      throw Error("Unexpected request from the sources");
    }
    if (url.pathname === "/api/v1/sources")
      return route.fulfill({ json: { items, total, limit: 500, offset: 0 } });
    return route.continue();
  });
}

test("a phone names the last check and the totals in each source", async ({
  page,
  baseURL,
}) => {
  test.skip(!isPhone(page), "A wide table has column headings.");
  await serve(page, baseURL, [feed(1, { counts: { found: 3 } })]);
  await go(page, "sources");
  const cells = row(page, "Feed 1").getByRole("cell");
  await expect(cells.first()).toBeVisible();
  expect(
    await cells.evaluateAll((items) =>
      items
        .slice(0, 2)
        .map((item) => getComputedStyle(item, "::before").content),
    ),
  ).toEqual(['"Last check"', '"So far"']);
});

test("check, stop, pause with Undo, and delete for good", async ({ page }) => {
  const name = await board(page);
  await go(page, "sources");
  // A new source is checked at once; that check can be stopped.
  await expect(row(page, name)).toContainText("Waiting for its turn");
  const sheet = await open(page, name);
  await sheet.getByRole("button", { name: "Stop" }).click();
  await expect(slip(page)).toContainText(
    `Stopped checking ${name}. The jobs it found stay.`,
  );
  await expect(row(page, name)).toContainText("Stopped just now");

  await sheet.getByRole("button", { name: "Check now" }).click();
  await expect(slip(page)).toContainText(`Checking ${name} now.`);
  await expect(row(page, name)).toContainText("Waiting for its turn");
  // The button waits in its place, so a second press asks for nothing.
  await expect(sheet.getByRole("button", { name: "Waiting" })).toBeDisabled();
  await sheet.getByRole("button", { name: "Stop" }).click();
  await expect(row(page, name)).toContainText("Stopped just now");

  await sheet.getByRole("button", { name: "Pause" }).click();
  await expect(slip(page)).toContainText(`Paused ${name}.`);
  await expect(row(page, name)).toContainText("Paused by you");
  expect((await sourceNamed(page, name)).enabled).toBe(false);
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect
    .poll(async () => (await sourceNamed(page, name)).enabled)
    .toBe(true);
  await expect(row(page, name)).not.toContainText("Paused");
  await expect(slip(page)).toContainText(`${name} goes on.`);

  // The list can show the saved pause before the last checks are read again.
  const checks = hold();
  await page.route(
    /\/api\/v1\/collection\/runs\?source_id=/,
    async (route) => {
      await checks.held;
      await route.continue();
    },
    { times: 1 },
  );
  await sheet.getByRole("button", { name: "Pause" }).click();
  await expect(row(page, name)).toContainText("Paused by you");
  await expect(sheet.getByRole("button", { name: "Pausing" })).toBeDisabled();
  checks.release();
  await sheet.getByRole("button", { name: "Go on" }).click();
  await expect(slip(page)).toContainText(`Chai looks into ${name} again.`);

  // Deleting asks first, and names what goes and what stays.
  const remove = sheet.getByRole("button", { name: "Delete, its jobs stay" });
  await remove.click();
  const ask = page.getByRole("dialog", { name: "Delete for good" });
  await expect(ask).toContainText(`Delete ${name}?`);
  await expect(ask).toContainText("All your jobs");
  await page.keyboard.press("Escape");
  await expect(ask).toBeHidden();
  await expect(remove).toBeFocused();
  await remove.click();
  await ask.getByRole("button", { name: "Delete for good" }).click();
  await expect(slip(page)).toContainText(`Deleted ${name}. Its jobs stay.`);
  await expect(row(page, name)).toHaveCount(0);
  await expect(sheet).toHaveCount(0);
  await expect(page.locator("#content")).toBeFocused();
  expect(await sourceNamed(page, name)).toBeUndefined();
  await fitsViewport(page);
});

test("a delete that is refused keeps the source and says so", async ({
  page,
}) => {
  const name = await board(page);
  await go(page, "sources");
  const sheet = await open(page, name);
  await page.route(/\/api\/v1\/sources\/[^/?]+\?/, (route, request) =>
    request.method() === "DELETE" ? route.abort() : route.fallback(),
  );
  await sheet.getByRole("button", { name: "Delete, its jobs stay" }).click();
  const ask = page.getByRole("dialog", { name: "Delete for good" });
  await ask.getByRole("button", { name: "Delete for good" }).click();
  await expect(ask.getByRole("alert")).toContainText(
    "Chai did not answer. It may be done already.",
  );
  await ask.getByRole("button", { name: "Close" }).click();
  await expect(row(page, name)).toBeVisible();
});

for (const state of ["added", "reviewed", "reviewed retry"] as const) {
  test(`a refused Personio board shows no schedule (${state})`, async ({
    page,
    baseURL,
  }) => {
    const managed = state !== "added";
    const queued = state === "reviewed retry";
    const previous = blocked(1);
    const source = {
      ...previous,
      name: "Example Works",
      kind: "personio",
      config: { board: "example" },
      url: "",
      managed,
      access_refused: true,
      last_error: "Personio refused access to the English job list.",
      last_run: queued ? { id: "R-2", state: "queued" } : previous.last_run,
    };
    await serve(page, baseURL, [source]);
    await page.route("/api/v1/collection", (route) =>
      route.fulfill({ json: { enabled: true, version: 1, next_run_at: null } }),
    );
    const run = {
      ...source.last_run,
      source_id: source.id,
      source_name: source.name,
      managed,
      created_at: new Date().toISOString(),
      tasks: [
        {
          id: "T-1",
          state: queued ? "queued" : "failed",
          error: queued ? null : source.last_error,
        },
      ],
    };
    await page.route(/\/api\/v1\/collection\/runs\?/, (route) =>
      route.fulfill({ json: { items: [run], total: 1 } }),
    );
    if (managed) await useTheme(page, "dark");
    await go(page, "sources");
    const sheet = queued
      ? await open(page, "Example Works")
      : beside(page, "Example Works");
    if (queued) {
      await expect(sheet.getByRole("button", { name: "Stop" })).toBeVisible();
    } else {
      await expect(band(page)).toContainText("Your source was blocked.");
      await expect(row(page, "Example Works")).toContainText(
        "Automatic checks paused",
      );
      await expect(sheet).toContainText(
        "Chai will not check this employer again on its own.",
      );
    }
    await expect(sheet).not.toContainText(/Chai tries again|Chai looks there/);
    await expect(
      page.getByText("Chai checks reviewed sources at their own times."),
    ).toHaveCount(0);
    const name = managed ? "Change it in the reviewed sources" : "Try now";
    await expect(
      sheet.getByRole(managed ? "link" : "button", { name }),
    ).toBeVisible();
    await fitsViewport(page);
    await expect(page.getByText(/^Next check /)).toHaveCount(0);
  });
}

test("a source that was blocked is open from the start and says what to do", async ({
  page,
  baseURL,
}) => {
  await page.clock.setFixedTime(MORNING);
  const run: Record<string, unknown> = {
    id: "R-1",
    source_id: "S-2",
    source_name: "Feed 2",
    managed: false,
    state: "failed",
    created_at: new Date(MORNING).toISOString(),
    counts: {},
    task_ids: ["T-1"],
    tasks: [{ id: "T-1", state: "failed", error: BLOCKED }],
  };
  await serve(page, baseURL, [feed(1), blocked(2)]);
  await page.route(/\/api\/v1\/collection\/runs\?/, (route) =>
    route.fulfill({ json: { items: [run], total: 1 } }),
  );
  await go(page, "sources");
  await expect(band(page)).toContainText(
    "None of 2 sources works right now. 1 was blocked, 1 is paused.",
  );
  // It comes before the ones that work, whatever its name is.
  await expect(row(page, "Feed").first()).toContainText(
    "Blocked by the site, 2 hours ago",
  );
  const sheet = beside(page, "Feed 2");
  await expect(sheet).toContainText("The site blocked the last check");
  await expect(sheet).toContainText("Your jobs are not affected.");
  await expect(sheet).toContainText("Blocked by the site");
  // The code is only in the list of checks.
  await expect(page.getByRole("table")).not.toContainText("403");

  const asked: string[] = [];
  await page.route(/\/(tasks\/T-1\/retry|sources\/S-2\/run)$/, (route) => {
    asked.push(new URL(route.request().url()).pathname);
    return route.fulfill({ json: { id: "R-2", state: "queued" } });
  });
  await sheet.getByRole("button", { name: /^Again/ }).click();
  await expect(slip(page)).toContainText("Checking Feed 2 again.");
  await sheet.getByRole("button", { name: "Try now" }).click();
  await expect(slip(page)).toContainText("Checking Feed 2 now.");
  expect(asked).toEqual(["/api/v1/tasks/T-1/retry", "/api/v1/sources/S-2/run"]);

  await sheet.getByRole("button", { name: "Close" }).click();
  await expect(sheet).toHaveCount(0);
  const why = page.getByRole("button", { name: "Why? Feed 2" });
  await expect(why).toBeFocused();
  await expect(why).toHaveAttribute("aria-expanded", "false");
  await why.click();
  await expect(sheet).toBeInViewport();
  await expect(page.locator(".chosen")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(why).toBeFocused();
  await fitsViewport(page);
});

test("the last checks of all sources, with one to stop and one that is gone", async ({
  page,
}) => {
  const name = await board(page);
  await go(page, "sources");
  await page
    .getByRole("button", { name: "See the last checks of all sources" })
    .click();
  const checks = page.getByRole("dialog", { name: "The last checks" });
  // The source of the seeded failed check is gone: nothing can be asked again.
  await expect(checks).toContainText(
    "Could not be read. The board did not answer",
  );
  await expect(checks.getByRole("button", { name: /^Again/ })).toHaveCount(0);
  await checks.getByRole("button", { name: `Stop checking ${name}` }).click();
  await expect(slip(page)).toContainText(`Stopped checking ${name}.`);
  await expect(
    checks.getByRole("button", { name: `Stop checking ${name}` }),
  ).toHaveCount(0);
  await fitsViewport(page);
});

test("a check that did not read everything says why, until a full one", async ({
  page,
}) => {
  await page.clock.setFixedTime(MORNING);
  const at = new Date(MORNING - 15 * 60_000).toISOString();
  const partial = {
    id: "R-1",
    source_id: "S-1",
    source_name: "Feed 1",
    state: "succeeded",
    created_at: at,
    finished_at: at,
    partial: true,
    counts: { received: 124, created: 4, unavailable_descriptions: 2 },
  };
  const runs = [partial];
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({
      json: {
        total: 1,
        items: [feed(1, { enabled: true, last_run: runs[0] })],
      },
    }),
  );
  await page.route(/\/api\/v1\/collection\/runs\?/, (route) =>
    route.fulfill({ json: { items: runs } }),
  );
  await go(page, "sources");
  await expect(row(page, "Feed 1")).toContainText(
    "15 minutes ago, 4 new. Not complete: 2 ads had no text.",
  );
  await expect(band(page)).toContainText("Your source works.");
  const sheet = await open(page, "Feed 1");
  const earlier = sheet.getByText("124 found, 4 new. Not complete:");
  await expect(earlier).toBeVisible();
  await expect(sheet.getByRole("button", { name: /^Again/ })).toHaveCount(0);

  const now = new Date(MORNING).toISOString();
  runs.unshift({
    ...partial,
    id: "R-2",
    created_at: now,
    finished_at: now,
    partial: false,
    counts: { received: 126, created: 2, unavailable_descriptions: 0 },
  });
  await page.reload();
  await expect(row(page, "Feed 1")).toContainText("Just now, 2 new");
  await open(page, "Feed 1");
  await expect(sheet.getByText("126 found, 2 new")).toBeVisible();
  await expect(earlier).toBeVisible();
});

test("a search shows what it found also when chai has all of it", async ({
  page,
}) => {
  const search = feed(1, {
    kind: "sites",
    enabled: true,
    config: { query: "library assistant", providers: ["indeed"] },
    last_run: {
      id: "R-1",
      state: "succeeded",
      finished_at: new Date(MORNING).toISOString(),
      counts: { received: 14, created: 0, existing: 12, invalid: 2 },
    },
  });
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ json: { total: 1, items: [search] } }),
  );
  await go(page, "sources");
  await expect(row(page, "Feed 1")).toContainText(
    "12 found, nothing new. 2 ads could not be read.",
  );
});

test("one interval for all reports what changed and what did not", async ({
  page,
  baseURL,
}) => {
  const items = [feed(1, { enabled: true }), feed(2)];
  await serve(page, baseURL, items);
  const schedule = { kind: "interval", minutes: 60 };
  const message = "This record changed. Reload it before saving.";
  await page.route(
    "/api/v1/sources/bulk",
    (route, request) => {
      expect(request.postDataJSON()).toEqual({
        action: "configure",
        items: [
          { id: "S-1", expected_version: 1 },
          { id: "S-2", expected_version: 2 },
        ],
        patch: { schedule },
      });
      items[0] = { ...items[0], schedule, version: 2 };
      items[1].version = 3;
      return route.fulfill({
        json: {
          total: 2,
          succeeded: 1,
          failed: 1,
          items: [
            { index: 0, id: "S-1", ok: true, version: 2 },
            {
              index: 1,
              id: "S-2",
              ok: false,
              error: { code: "conflict", status: 409, message },
            },
          ],
        } satisfies Schema<"BatchResult">,
      });
    },
    { times: 1 },
  );
  await go(page, "sources");
  await often(page).selectOption("60");
  await expect(page.getByRole("dialog")).toContainText("into your source more");
  await page.getByRole("button", { name: "Look every hour" }).click();
  await expect(slip(page)).toContainText(
    `Changed 1 source. Could not change 1 source. ${message}`,
  );
  // It stays until it is put away, and the list says which one kept its time.
  await slip(page).getByRole("button", { name: "Close" }).click();
  await expect(slip(page)).toHaveCount(0);
  await expect(often(page)).toHaveValue("mixed");
  await expect(row(page, "Feed 1")).toContainText("every hour");
  await expect(row(page, "Feed 2")).toContainText("every 30 minutes");
});

test("the counts of a large check come before a long refusal", async ({
  page,
  baseURL,
}) => {
  const sources = Array.from({ length: 401 }, (_, index) =>
    feed(index + 1, { enabled: true }),
  );
  await serve(page, baseURL, sources);
  let requests = 0;
  await page.route("/api/v1/sources/bulk", (route, request) => {
    const { items }: Schema<"SourceBulk"> = request.postDataJSON();
    expect(items).toHaveLength(200);
    if (++requests === 2) return route.abort();
    return route.fulfill({
      json: {
        items: items.map(({ id }, index) =>
          index === 0
            ? {
                id,
                index,
                ok: false,
                error: { message: "Invalid feed address " + "x".repeat(3000) },
              }
            : { id, index, ok: true },
        ),
        succeeded: 199,
        failed: 1,
        total: 200,
      },
    });
  });
  await go(page, "sources");
  await all(page).click();
  await expect(slip(page)).toContainText(
    "Checking 199 sources now. Could not check 1 source. No answer for 200 sources. Nothing sent for 1 source. Look at the list before you try again. Invalid feed address",
  );
  expect(requests).toBe(2);
  await expect(slip(page)).toBeInViewport({ ratio: 1 });
  await fitsViewport(page);
  await slip(page).getByRole("button", { name: "Close" }).click();
  await expect(slip(page)).toHaveCount(0);
});

test("an incomplete reviewed list makes no schedule promise", async ({
  page,
  baseURL,
}) => {
  await serve(page, baseURL, [feed(1, { managed: true, enabled: true })], 2);
  await go(page, "sources");
  await expect(band(page)).toContainText("1 of 2 sources are shown.");
  await expect(
    page.getByText("Chai checks reviewed sources at their own times."),
  ).toHaveCount(0);
});

test("a part of a very long list changes nothing for all of them", async ({
  page,
  baseURL,
}) => {
  const items = Array.from({ length: 500 }, (_, index) => feed(index + 1));
  await serve(page, baseURL, items, 501);
  await go(page, "sources");
  await expect(page.getByRole("row", { name: /^Feed/ })).toHaveCount(500);
  await expect(band(page)).toContainText("500 of 501 sources are shown.");
  await expect(all(page)).toBeDisabled();
  await expect(often(page)).toBeDisabled();
  await expect(often(page)).not.toHaveValue("30");
  // A source far down opens in sight, and Close goes back to its row.
  await open(page, "Feed 99");
  await expect(
    beside(page, "Feed 99").getByRole("button", { name: "Close" }),
  ).toBeInViewport();
  await beside(page, "Feed 99").getByRole("button", { name: "Close" }).click();
  await expect(
    page.getByRole("button", { name: "More about Feed 99" }),
  ).toBeInViewport();
});

test("Check all now leaves out what is paused, once, also from another page", async ({
  page,
  baseURL,
}) => {
  await serve(page, baseURL, [
    feed(1, { enabled: true }),
    feed(2),
    feed(3, { enabled: true, automatic_collection: false }),
  ]);
  await page.route("/api/v1/collection", (route) =>
    route.fulfill({ json: { enabled: false, version: 1 } }),
  );
  const release = Promise.withResolvers<void>();
  const requests: unknown[] = [];
  await page.route("/api/v1/sources/bulk", async (route, request) => {
    requests.push(request.postDataJSON());
    await release.promise;
    await route.fulfill({
      json: {
        items: [{ index: 0, id: "S-1", ok: true }],
        succeeded: 1,
        failed: 0,
        total: 1,
      },
    });
  });
  await go(page, "sources");
  await expect(page.getByText("All checks are paused")).toBeVisible();
  await expect(row(page, "Feed 3")).toContainText(
    "Chai cannot check it by itself",
  );
  try {
    await all(page).evaluate((button: HTMLButtonElement) => {
      button.click();
      button.click();
    });
    await expect.poll(() => requests.length).toBe(1);
    await go(page, "today");
    await go(page, "sources");
    await expect(page.getByRole("button", { name: "Starting" })).toBeDisabled();
    await go(page, "today");
  } finally {
    release.resolve();
  }
  await expect(slip(page)).toContainText("Checking 1 source now.");
  expect(requests).toEqual([
    { action: "run", items: [{ id: "S-1", expected_version: 1 }] },
  ]);
});

test("without a connection nothing is sent later", async ({
  page,
  context,
}) => {
  const name = await board(page);
  await go(page, "sources");
  let sheet = await open(page, name);
  await settled(page);
  // On the computer that runs chai a change may work, so it is tried once.
  await answerAt(page, new URL(page.url()).origin);
  await page.route("**/api/v1/**", (route, request) =>
    request.method() === "GET" ? route.fallback() : route.abort(),
  );
  await context.setOffline(true);
  await sheet.getByRole("button", { name: "Pause" }).click();
  await expect(slip(page)).toContainText(
    "it is not certain that this was done",
  );
  await all(page).click();
  await expect(slip(page)).toContainText(/No answer for \d+ sources?\./);
  await context.setOffline(false);
  await settled(page);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  expect((await sourceNamed(page, name)).enabled).toBe(true);

  // Under the name of another computer nothing can be pressed.
  const origin = "http://chai.example.test";
  await answerAt(page, origin);
  await page.goto(`${origin}/#sources`);
  sheet = await open(page, name);
  await settled(page);
  await context.setOffline(true);
  for (const control of [
    all(page),
    often(page),
    page.getByRole("button", { name: "Pause all" }),
    sheet.getByRole("button", { name: "Stop" }),
    sheet.getByRole("button", { name: "Pause" }),
    sheet.getByRole("button", { name: "Delete, its jobs stay" }),
  ])
    await expect(control).toBeDisabled();
  await context.setOffline(false);
  await expect(all(page)).toBeEnabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("a list that could not be read again says so and still works by hand", async ({
  page,
  baseURL,
}) => {
  await serve(page, baseURL, [
    feed(1, { last_run_at: "2026-01-01T00:00:00Z" }),
  ]);
  await go(page, "sources");
  await expect(often(page)).toHaveValue("30");
  await expect(all(page)).toBeDisabled();
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ status: 409, json: {} }),
  );
  await page.route("/api/v1/sources/S-1/run", (route, request) => {
    expect(request.postDataJSON()).toEqual({ expected_version: 1 });
    return route.fulfill({ json: { id: "R-1", state: "queued" } });
  });
  const sheet = await open(page, "Feed 1");
  await sheet.getByRole("button", { name: "Check it once" }).click();
  await expect(oldLine(page)).toContainText(
    "This page could not be read again.",
  );
  await expect(band(page)).toContainText("Your source is paused.");
  await expect(often(page)).toBeDisabled();
  // It is still every 30 minutes, as far as chai knows.
  await expect(often(page)).toHaveValue("30");
  await expect(row(page, "Feed 1")).toContainText("Paused by you");
  await expect(page.getByRole("button", { name: "Pause all" })).toBeEnabled();
});

test("when chai stops, the sources and their checks say from when they are", async ({
  page,
}) => {
  const name = await board(page);
  await goTimed(page, "sources");
  const sheet = await open(page, name);
  await expect(sheet).toContainText("Recent checks");
  await settled(page);
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  // One line in sight: the sheet has its own only below the list.
  await expect(oldLine(sheet)).toHaveCount(isPhone(page) ? 1 : 0);
  await expect(oldLine(page)).toHaveCount(isPhone(page) ? 2 : 1);
  await expect(row(page, name)).toContainText("Waiting for its turn");
  await expect(all(page)).toBeDisabled();
  await answersAgain(page);
  await expect(all(page)).toBeEnabled();

  // Only the checks of this source: the page has no line that says it.
  const checksOfOne = /\/collection\/runs\?source_id/;
  await page.route(checksOfOne, (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await comeBack(page);
  await expect(oldLine(page)).toHaveCount(1);
  await page.unroute(checksOfOne);
  await oldLine(sheet).getByRole("button", { name: "Try again" }).click();
  await expect(oldLine(page)).toHaveCount(0);

  await page
    .getByRole("button", { name: "See the last checks of all sources" })
    .click();
  const checks = page.getByRole("dialog", { name: "The last checks" });
  await expect(checks).toContainText(name);
  await stopAnswering(page);
  await expect(oldLine(checks)).toBeVisible();
  await expect(checks).toContainText(name);
});

test("the line of the sources is only about what this page reads", async ({
  page,
}) => {
  const show = (hash: string) =>
    page.evaluate((next) => {
      location.hash = next;
    }, hash);
  await goTimed(page, "settings?section=advanced");
  await expect(page.getByRole("main")).toContainText("visit");
  await page.route("**/api/v1/providers", (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await comeBack(page);
  await expect(oldLine(page)).toHaveCount(1);
  // No source is held back or paused, so the job sites are not asked.
  await show("#sources");
  await expect(row(page, "Northstar Labs")).toBeVisible();
  await expect(oldLine(page)).toHaveCount(0);
});

test("sources that were never read have no line that says from when they are", async ({
  page,
}) => {
  await goTimed(page, "preferences");
  await stopAnswering(page);
  await expect(oldLine(page)).toHaveCount(1);
  await page.evaluate(() => {
    location.hash = "#sources";
  });
  await expect(page.getByRole("main")).toContainText(
    "Could not load your sources",
  );
  await expect(oldLine(page)).toHaveCount(0);
});

test("a source is only called deleted when the list was read without it", async ({
  page,
  baseURL,
}) => {
  const answer = hold();
  let answers = false;
  await serve(page, baseURL, [feed(1)]);
  await page.route(/\/api\/v1\/sources\?/, async (route) => {
    if (answers) return route.fallback();
    await answer.held;
    return route.fulfill({ status: 403, json: {} });
  });
  await go(page, "sources/add?edit=S-1");
  const form = page.getByRole("dialog", { name: "Edit a source" });
  await expect(form).toContainText("Opening the source.");
  answer.release();
  await expect(form.getByRole("alert")).toContainText(
    "Could not load your sources",
  );
  await expect(form).not.toContainText("deleted");
  // Pressed with the keyboard, the button keeps the focus if it fails again.
  const again = form.getByRole("button", { name: "Try again" });
  const failed = page.waitForResponse(/\/api\/v1\/sources\?/);
  await again.press("Enter");
  await failed;
  await settled(page);
  await expect(again).toBeFocused();
  answers = true;
  await again.press("Enter");
  await expect(form.getByLabel("Address")).toHaveValue(/example.org/);

  await go(page, "sources/add?edit=S-2");
  await expect(form).toContainText("It may be deleted");
});

test("a list that cannot be read is no empty list, and Try again reads it", async ({
  page,
}) => {
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ status: 403, json: { message: "No." } }),
  );
  await go(page, "sources");
  const trouble = page.getByRole("alert").filter({ hasText: "sources" });
  await expect(trouble).toContainText("Could not load your sources");
  await expect(page.getByText("does not look anywhere")).toHaveCount(0);
  await page.unroute(/\/api\/v1\/sources\?/);
  await trouble.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("table")).toBeVisible();
});

test("without a source there are three ways to begin", async ({ page }) => {
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  );
  await go(page, "sources");
  await expect(page.getByText("Chai does not look anywhere yet")).toBeVisible();
  await page.getByRole("link", { name: "Follow a company" }).click();
  const form = page.getByRole("dialog", { name: "Add a source" });
  await expect(form.getByLabel("Their careers page")).toBeVisible();
  await form.getByRole("button", { name: "Close" }).click();
  await expect(page).toHaveURL(/#sources$/);
  await page.getByRole("link", { name: "See the reviewed sources" }).click();
  await expect(
    page.getByRole("heading", { name: "Reviewed sources" }),
  ).toBeVisible();
});

test("after a backup was put back, going on is one button on this page", async ({
  page,
}) => {
  await inRecovery(page);
  await go(page, "sources");
  const held = page.getByRole("group", { name: "A backup was put back" });
  await expect(held).toContainText("AI checks nothing.");
  await page.route("**/api/v1/recovery/complete", async (route) => {
    await page.unroute("**/api/v1/automation");
    await route.fulfill({ json: { paused: false, recovery: null } });
  });
  await held.getByRole("button", { name: "Go on with this data" }).click();
  await expect(held).toHaveCount(0);
  await expect(page.getByText("Chai goes on with this data")).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Confirm the reviewed sources" }),
  ).toBeVisible();
});

test("one interval and one switch hold for every source", async ({ page }) => {
  await go(page, "sources");
  await expect(often(page)).toHaveValue("1440");
  await often(page).selectOption("360");
  await expect(often(page)).toHaveValue("360");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const items = (await call(page, "/sources?limit=500")).items as {
    schedule: { minutes?: number };
  }[];
  await expect(slip(page)).toContainText(`Changed ${items.length} sources.`);
  expect(items.every((item) => item.schedule.minutes === 360)).toBe(true);
  await expect(page.getByText(/^Next check /)).toBeVisible();
  await page.getByRole("button", { name: "Pause all" }).click();
  await expect(page.getByText("All checks are paused").first()).toBeVisible();
  expect((await call(page, "/collection")).enabled).toBe(false);
  await page.getByRole("button", { name: "Go on" }).click();
  await expect
    .poll(async () => (await call(page, "/collection")).enabled)
    .toBe(true);
  // Two seeded searches are old records without a query: the server refuses
  // them, and the slip says so instead of claiming that they run.
  await all(page).click();
  await expect(slip(page)).toContainText(
    "Checking 2 sources now. Could not check 2 sources. Check the search settings and correct any missing or invalid values.",
  );
  const runs = (await call(page, "/collection/runs?limit=50")).items as {
    state: string;
  }[];
  expect(runs.filter((run) => run.state === "queued")).toHaveLength(2);
});

test("a choice that looks less often anywhere asks first and says where", async ({
  page,
  baseURL,
}) => {
  const every = (minutes: number) => ({
    schedule: { kind: "interval", minutes },
  });
  await serve(page, baseURL, [
    feed(1, { enabled: true, ...every(30) }),
    feed(2, {
      enabled: true,
      schedule: { kind: "daily", times: ["07:00", "19:00"] },
    }),
    feed(3, { enabled: true, ...every(1440) }),
    feed(4, { enabled: true, managed: true, ...every(15) }),
    // A paused one is changed too, but nothing is looked into less often.
    feed(5, every(30)),
  ]);
  const sent: { items: unknown[]; patch: unknown }[] = [];
  await page.route("/api/v1/sources/bulk", (route, request) => {
    sent.push(request.postDataJSON());
    return route.fulfill({ status: 503, json: {} });
  });
  await go(page, "sources");
  await expect(often(page).getByRole("option")).toContainText([
    "at different times",
    "every 15 minutes",
    "every 30 minutes",
    "every 1 hour",
  ]);
  await expect(row(page, "Feed 4")).toContainText("every 15 minutes");
  const ask = page.getByRole("dialog", { name: "Look less often?" });
  await often(page).selectOption("360");
  await expect(ask).toContainText(
    "Chai looks into 1 of your 3 sources more often now.",
  );
  await expect(ask).toContainText("The reviewed sources keep their own times.");
  expect(await findings(page)).toEqual([]);
  await ask.getByRole("button", { name: "Leave it as it is" }).click();
  await expect(ask).toHaveCount(0);
  await expect(often(page)).toHaveValue("mixed");
  expect(sent).toEqual([]);
  await often(page).selectOption("1440");
  await expect(ask).toContainText("2 of your 3 sources");
  await ask.getByRole("button", { name: "Look every 24 hours" }).click();
  await expect(ask).toHaveCount(0);
  await expect.poll(() => sent).toHaveLength(1);
  expect(sent[0].items).toHaveLength(4);
  expect(sent[0].patch).toEqual(every(1440));
});

test("a reviewed source is changed in its list, and waits with a reason", async ({
  page,
  baseURL,
}) => {
  await serve(page, baseURL, [
    feed(1, {
      kind: "arbeitnow",
      url: "",
      managed: true,
      enabled: true,
      schedule: { kind: "interval", minutes: 60 },
      last_run: { id: "R-1", state: "queued" },
    }),
  ]);
  const collection = { enabled: false, version: 1 };
  const writes: unknown[] = [];
  await page.route("/api/v1/collection", (route, request) => {
    if (request.method() === "PATCH") {
      writes.push(request.postDataJSON());
      collection.enabled = true;
    }
    return route.fulfill({ json: collection });
  });
  await go(page, "sources");
  const line = row(page, "Reviewed: Feed 1");
  await expect(line).toContainText("Waiting: all checks are paused");
  // Its terms ask for a link back.
  await expect(line.getByRole("link", { name: "Arbeitnow" })).toHaveAttribute(
    "href",
    "https://www.arbeitnow.com",
  );
  // Its times are its own: there is nothing to set for all.
  await expect(often(page)).toHaveCount(0);
  await expect(all(page)).toHaveCount(0);
  await line.getByRole("button", { name: "Reviewed: Feed 1" }).click();
  const sheet = beside(page, "Feed 1");
  await expect(sheet).toContainText("Chai looks there every hour.");
  for (const name of ["Edit", "Pause", "Copy it", "Delete, its jobs stay"])
    await expect(sheet.getByText(name, { exact: true })).toHaveCount(0);
  await expect(
    sheet.getByRole("link", { name: "Change it in the reviewed sources" }),
  ).toHaveAttribute("href", "#sources/reviewed");
  // The letters do nothing to it either: any write would fail this test.
  for (const key of ["e", "c", "p"]) await page.keyboard.press(key);
  await line.getByRole("button", { name: "Go on with all checks" }).click();
  await expect(line).toContainText("Waiting for its turn");
  expect(writes).toEqual([{ enabled: true, expected_version: 1 }]);
});

test("a reviewed source turned off before Start promises no visit", async ({
  page,
  baseURL,
}) => {
  await serve(page, baseURL, [feed(1, { managed: true })]);
  await showChecks(page, "off", {
    before_start: { collection_version: 0, sources: {} },
  });
  await go(page, "sources");
  await page.getByRole("button", { name: "More about Feed 1" }).click();
  const sheet = beside(page, "Feed 1");
  await expect(sheet).toContainText("Turned off");
  await expect(sheet).not.toContainText("Chai looks there");
});

test("keys: j and k move, e edits, and closing the form comes back", async ({
  page,
}) => {
  test.skip(isPhone(page), "The letters are for a keyboard.");
  await go(page, "sources");
  const more = page.getByRole("button", { name: /^More about/ });
  await more.first().focus();
  await page.keyboard.press("j");
  await expect(more.nth(1)).toBeFocused();
  await page.keyboard.press("k");
  await expect(more.first()).toBeFocused();
  await page.keyboard.press("j");
  const name = (await more.nth(1).getAttribute("aria-label"))!.replace(
    "More about ",
    "",
  );
  await page.keyboard.press("Enter");
  await expect(beside(page, name)).toBeVisible();
  await page.keyboard.press("e");
  const form = page.getByRole("dialog", { name: "Edit a source" });
  await expect(form).toBeVisible();
  // What was typed is not lost with one press of Escape.
  const field = form.getByLabel("Name of this source");
  await field.fill(`${name} draft`);
  await page.keyboard.press("Escape");
  await expect(form).toBeHidden();
  await expect(beside(page, name)).toBeVisible();
  await page.keyboard.press("e");
  await expect(field).toHaveValue(`${name} draft`);
  await form.getByRole("button", { name: "Take the saved one" }).click();
  await expect(field).toHaveValue(name);
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/#sources\?source=/);
  await expect(page.getByRole("table")).toBeVisible();
});

test("an address that a program saved is shown before it is started", async ({
  page,
}) => {
  await go(page, "today");
  const program = await connected(page);
  const feedName = unique("Saved feed");
  let pageName = unique("Saved page");
  await program("/sources", "POST", {
    name: feedName,
    kind: "rss",
    url: "https://ads.example.test/feed?name=Alex+Example",
    enabled: true,
  });
  await program("/sources", "POST", {
    name: pageName,
    url: "https://careers.example.test/jobs",
    enabled: true,
  });
  await go(page, "sources");
  await expect(row(page, feedName)).toContainText("Not started yet");
  await expect(row(page, pageName)).toContainText("careers.example.test");
  // The sites do not exist: a change that opened the address could not be saved.
  const edited = await open(page, pageName);
  await edited.getByRole("link", { name: "Edit" }).click();
  const form = page.getByRole("dialog", { name: "Edit a source" });
  pageName += " edited";
  await form.getByLabel("Name of this source").fill(pageName);
  await form.getByRole("button", { name: "Save", exact: true }).click();
  await expect(form).toBeHidden();
  await expect(row(page, pageName)).toContainText("Not started yet");
  await go(page, "sources");
  const sent: unknown[] = [];
  await page.route("**/api/v1/sources/*", async (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    sent.push(route.request().postDataJSON().enabled);
    if (sent.length === 1) return route.abort();
    const saved = await sourceNamed(page, feedName);
    await route.fulfill({ json: { ...saved, enabled: true } });
  });
  const second = await open(page, pageName);
  await expect(second).toContainText("https://careers.example.test/jobs");
  await expect(
    second.getByRole("button", { name: "Check it once" }),
  ).toHaveCount(0);
  if (!isPhone(page)) {
    // The key that starts others shows this one instead.
    await expect(page.locator(".chosen")).toBeFocused();
    await row(page, feedName).getByRole("button").focus();
    await page.keyboard.press("p");
    await expect(beside(page, feedName)).toBeVisible();
    expect(sent).toEqual([]);
  }
  const first = isPhone(page)
    ? await open(page, feedName)
    : beside(page, feedName);
  await expect(first).toContainText(
    "https://ads.example.test/feed?name=Alex+Example",
  );
  await expect(first.locator("p strong")).toHaveText("ads.example.test");
  await fitsViewport(page);
  const start = first.getByRole("button", { name: "Start it" });
  await start.click();
  await expect(slip(page)).toContainText(
    "Chai did not answer, so it is not certain that this was done.",
  );
  await start.click();
  await expect(slip(page)).toContainText("now.");
  expect(sent).toEqual([true, true]);
  await page.unrouteAll({ behavior: "wait" });
});

test("each source says what its jobs became, without zeros", async ({
  page,
}) => {
  await go(page, "sources");
  const sources = (await call(page, "/sources?limit=500")).items as {
    name: string;
    counts: Record<string, number>;
  }[];
  const words = { found: "found", shortlisted: "circled", applied: "applied" };
  const line = (counts: Record<string, number>) =>
    Object.entries(words)
      .filter(([key]) => counts[key] > 0)
      .map(([key, word]) => `${counts[key]} ${word}`)
      .join(", ");
  expect(sources.some((source) => line(source.counts))).toBe(true);
  for (const { name, counts } of sources) {
    await expect(row(page, name)).toContainText(line(counts));
    await expect(row(page, name)).not.toContainText(/\b0 /);
  }
});

test("a small phone and a large zoom keep everything in reach", async ({
  page,
  baseURL,
}) => {
  const long =
    "Pflegefachkraft-Praxisanleitungskoordinationsstelle Klinikverbund Oberschwaben-Donautal gGmbH";
  await serve(page, baseURL, [
    { ...blocked(1), name: long },
    feed(2, { enabled: true, counts: { found: 12_345, applied: 99 } }),
  ]);
  // 720 px wide is what a window of 1440 px holds at 200 %.
  for (const width of [320, 720, 1000]) {
    await page.setViewportSize({ width, height: 640 });
    await go(page, "sources");
    await expect(
      page.getByText(/Search job sites for each of your job titles/),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Search job sites" }),
    ).toHaveAttribute("href", "#sources/names");
    await fitsViewport(page);
    const sheet = await open(page, "Feed 2");
    await expect(sheet.getByRole("button", { name: "Close" })).toBeInViewport();
    await sheet.getByRole("button", { name: "Close" }).click();
    await page.getByRole("button", { name: `Why? ${long}` }).click();
    await expect(beside(page, long)).toBeInViewport();
    await fitsViewport(page);
  }
});

test("the page has no serious accessibility finding", async ({ page }) => {
  // Axe runs on every state of each theme, which outlasts the default timeout.
  test.setTimeout(90_000);
  const check = async () => expect(await findings(page)).toEqual([]);
  for (const theme of themes()) {
    await useTheme(page, theme);
    await page.goto("about:blank");
    await go(page, "sources");
    await settled(page);
    const more = page.getByRole("button", { name: /^More about/ }).first();
    await more.click();
    await expect(page.getByText("Recent checks")).toBeVisible();
    await settled(page);
    await check();
    await page.getByRole("button", { name: "Delete, its jobs stay" }).click();
    await check();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: /^See the last checks/ }).click();
    await settled(page);
    await check();
  }
});

test("a suggested search shows its terms before either keyboard shortcut can start it", async ({
  page,
}) => {
  await go(page, "today");
  const program = await connected(page);
  const name = unique("Suggested");
  await program("/sources", "POST", {
    name,
    kind: "sites",
    enabled: true,
    config: {
      providers: ["eleman", "indeed"],
      country: "türkiye",
      location: "İzmir",
      query: "Teknisyen",
    },
  });
  await go(page, "sources");
  const sent: string[] = [];
  page.on("request", (request) => {
    if (
      request.url().includes("/api/v1/sources/") &&
      ["PATCH", "POST"].includes(request.method())
    )
      sent.push(request.method());
  });
  const button = row(page, name).getByRole("button", {
    name: "More about " + name,
  });
  for (const key of ["c", "p"]) {
    await button.press(key);
    const sheet = beside(page, name);
    await expect(
      sheet.getByRole("link", { name: "Their terms: Eleman.net" }),
    ).toBeVisible();
    await expect(
      sheet.getByText(/Indeed.s terms do not allow programs/),
    ).toBeVisible();
    await expect(
      sheet.getByRole("button", { name: "Check it once" }),
    ).toBeEnabled();
    await expect(sheet.getByRole("button", { name: "Start it" })).toBeEnabled();
    expect(sent).toEqual([]);
  }
  await beside(page, name)
    .getByRole("button", { name: "Check it once" })
    .click();
  await expect(slip(page)).toContainText("Checking");
  expect(sent).toEqual(["POST"]);
});

test("a suggested search with an earlier run shows the new sites before Go on", async ({
  page,
  baseURL,
}) => {
  const source = feed(1, {
    name: "Teknisyen",
    kind: "sites",
    config: {
      providers: ["eleman"],
      country: "türkiye",
      location: "İzmir",
      query: "Teknisyen",
    },
    last_run_at: "2026-01-01T00:00:00Z",
  });
  await serve(page, baseURL, [source]);
  await go(page, "sources");
  await row(page, source.name)
    .getByRole("button", { name: "More about Teknisyen" })
    .press("p");
  const sheet = beside(page, source.name);
  await expect(sheet.getByText(/The site may limit or block/)).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Go on" })).toBeEnabled();
});

test("Workday names the office that may have changed", async ({
  page,
  baseURL,
}) => {
  const error = "The Munich office may have changed on Workday.";
  const source = feed(1, {
    name: "Example Works",
    schedule: { kind: "interval" as const, minutes: 1440 },
    enabled: true,
    managed: true,
    kind: "workday",
    config: { board: "example.wd7.myworkdayjobs.com/Careers" },
    url: "",
    last_run: {
      id: "R-1",
      state: "succeeded",
      finished_at: new Date().toISOString(),
      tasks: [{ provider: "workday", state: "succeeded", error }],
    },
  });
  await serve(page, baseURL, [source]);
  await go(page, "sources");
  const line = row(page, "Example Works");
  await expect(line).toBeVisible();
  await expect(line).toContainText(error);
});

test("putting away the search suggestion on Jobs lasts on both pages", async ({
  page,
}) => {
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  );
  await go(page, "jobs");
  const link = page.getByRole("link", { name: "Set up searches" });
  await expect(link).toHaveAttribute("href", "#sources/names");
  await page
    .getByRole("button", { name: "Hide this suggestion" })
    .press("Enter");
  await expect(link).toHaveCount(0);
  await go(page, "sources");
  await settled(page);
  await expect(link).toHaveCount(0);
  await page.reload();
  await settled(page);
  await expect(link).toHaveCount(0);
});

test("a paused search also keeps the offer off Jobs and Sources", async ({
  page,
}) => {
  await page.route(/\/api\/v1\/sources\?/, async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    const items = data.items.filter(
      (source: Schema<"Source">) => source.name === "Bakers",
    );
    await route.fulfill({ json: { ...data, items, total: items.length } });
  });
  await go(page, "jobs");
  await expect(
    page.getByRole("link", { name: "Set up searches" }),
  ).toBeVisible();
  await call(page, "/sources", "POST", {
    name: "Bakers",
    kind: "sites",
    enabled: false,
    config: { query: "Baker", providers: ["linkedin"] },
  });
  await page.reload();
  for (const address of ["jobs", "sources"]) {
    await go(page, address);
    await settled(page);
    await expect(
      page.getByRole("link", { name: "Set up searches" }),
    ).toHaveCount(0);
  }
});

/** One saved job on a company board that the Map found. */
async function suggestCompany(page: Page, area = "near Berlin") {
  await go(page, "today");
  const ad = await call(page, "/jobs", "POST", {
    title: "Baker",
    company: "Example Mill",
    location: "Berlin",
    posting: "Bake rye bread.",
  });
  const items = [
    feed(1, {
      kind: "sites",
      config: { query: "Baker", providers: ["indeed"] },
    }),
    feed(2, { kind: "career_ops", enabled: true, managed: true }),
  ];
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ json: { items, total: items.length } }),
  );
  await page.route("**/jobs/" + ad.id + "*", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    if (data.postings) data.postings[0].source_kind = "career_ops";
    return route.fulfill({ json: data });
  });
  const offer = {
    company: ad.company,
    title: ad.title,
    job_id: ad.id,
    digest: "a".repeat(64),
    area,
    url: "https://mill.softgarden.io/en/vacancies",
    terms: {
      site: "softgarden",
      name: "Softgarden",
      url: "https://example.org/terms",
      status: "unverified",
      note: "Check the terms before following.",
    },
  };
  const reads: string[] = [];
  const posts: unknown[] = [];
  const check = hold();
  await page.route("**/sources/company-offer*", async (route) => {
    const req = route.request();
    if (req.method() === "GET") {
      reads.push(new URL(req.url()).searchParams.get("job_id") ?? "");
      return route.fulfill({ json: posts.length ? null : offer });
    }
    posts.push(req.postDataJSON());
    await check.held;
    return route.fulfill({
      json: req.postDataJSON().follow ? feed(3, { name: offer.company }) : null,
    });
  });
  return { offer, posts, reads, check };
}

test("the company suggestion appears on Sources and the ad, never in the Jobs list", async ({
  page,
}) => {
  const { offer, posts, reads, check } = await suggestCompany(page);
  const link = page.getByRole("link", { name: "Example Mill · Baker" });
  await go(page, "jobs");
  await settled(page);
  expect(reads).toEqual([]);
  await expect(link).toHaveCount(0);
  await go(page, "sources");
  await expect(link).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Their terms: Softgarden" }),
  ).toBeVisible();
  await fitsViewport(page);
  await link.press("Enter");
  const follow = page.getByRole("button", { name: "Follow this company" });
  await expect(page).toHaveURL(new RegExp("job=" + offer.job_id));
  await expect(follow).toBeVisible();
  expect(reads.at(-1)).toBe(offer.job_id);
  await expect(
    page.getByRole("button", { name: "Hide company suggestions" }),
  ).toHaveCount(0);
  expect(posts).toHaveLength(0);
  await follow.press("Enter");
  await expect(page.getByText("This can take a minute.")).toBeVisible();
  check.release();
  await expect(slip(page)).toContainText("Added Example Mill.");
  expect(posts).toEqual([
    { job_id: offer.job_id, digest: offer.digest, follow: true },
  ]);
  await go(page, "sources");
  await settled(page);
  await expect(follow).toHaveCount(0);
});

for (const action of ["Hide company suggestions", "Not this company"])
  test(action + " survives reloading Sources", async ({ page }) => {
    const { posts, reads, check } = await suggestCompany(page);
    await go(page, "sources");
    check.release();
    const button = page.getByRole("button", { name: action });
    await button.press("Enter");
    await expect(button).toHaveCount(0);
    const n = reads.length;
    await page.reload();
    await settled(page);
    await expect(button).toHaveCount(0);
    expect(reads).toHaveLength(n);
    expect(posts).toHaveLength(action.startsWith("Hide") ? 0 : 1);
  });

for (const area of ["near Berlin", "within 25 km of Berlin"])
  test(
    "the company offer describes where chai looks " + area,
    async ({ page }) => {
      await suggestCompany(page, area);
      await go(page, "sources");
      const link = page.getByRole("link", { name: "Example Mill · Baker" });
      await expect(link).toBeVisible();
      await expect(link.locator("..")).toContainText(
        "Chai looks for jobs " + area + " at mill.softgarden.io.",
      );
    },
  );

for (const fromOffer of [false, true])
  test(
    "a country-wide offer keeps a different company draft started " +
      (fromOffer ? "on the offer" : "by hand"),
    async ({ page }) => {
      const { offer, posts } = await suggestCompany(page, "");
      const open = page.getByRole("link", { name: "Follow one company" });
      const dialog = page.getByRole("dialog", { name: "Add a source" });
      const address = dialog.getByLabel("Their careers page");
      const name = dialog.getByLabel("Name of this source");
      if (fromOffer) {
        await go(page, "sources");
        await open.press("Enter");
        await expect(address).toHaveValue(offer.url);
        await expect(name).toHaveValue(offer.company);
      } else {
        await go(page, "sources/add?kind=company");
        await dialog.getByText("Narrow it down").click();
      }
      const other = "https://boards.greenhouse.io/other";
      await address.fill(other);
      await name.fill("Other company");
      const close = dialog.getByRole("button", { name: "Close" });
      await close.click();
      await open.press("Enter");
      await expect(address).toHaveValue(offer.url);
      await expect(name).toHaveValue(offer.company);
      await close.click();
      await go(page, "sources/add?kind=company");
      await expect(address).toHaveValue(other);
      await expect(name).toHaveValue("Other company");
      expect(posts).toHaveLength(0);
    },
  );

test("reopening the same board keeps its edited name and title filter", async ({
  page,
}) => {
  await suggestCompany(page, "");
  await go(page, "sources");
  const open = page.getByRole("link", { name: "Follow one company" });
  const dialog = page.getByRole("dialog", { name: "Add a source" });
  const name = dialog.getByLabel("Name of this source");
  const words = dialog.getByLabel("The title must have one of these words");
  await open.click();
  await name.fill("My bakery search");
  await words.fill("Baker");
  await dialog.getByRole("button", { name: "Close" }).click();
  await open.click();
  await expect.soft(name).toHaveValue("My bakery search");
  await expect.soft(words).toHaveValue("Baker");
});

test("clearing an earlier draft leaves the offered board's filters in place", async ({
  page,
}) => {
  await suggestCompany(page, "");
  await go(page, "sources/add?kind=company");
  const dialog = page.getByRole("dialog", { name: "Add a source" });
  const close = dialog.getByRole("button", { name: "Close" });
  const open = page.getByRole("link", { name: "Follow one company" });
  const words = dialog.getByLabel("The title must have one of these words");
  await dialog
    .getByLabel("Their careers page")
    .fill("https://boards.greenhouse.io/other");
  await close.click();
  await open.click();
  await words.fill("Baker");
  await close.click();
  await go(page, "sources/add?kind=company");
  await dialog.getByRole("button", { name: "Begin again" }).click();
  await close.click();
  await open.click();
  await expect(words).toHaveValue("Baker");
});
