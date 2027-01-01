import type { Schema } from "../src/api/client";
import { goTimed, hold } from "./ads";
import {
  ABROAD,
  fakeDirectory,
  inRecovery,
  MANY,
  PHENOM,
  withMap,
  WITH_AVATURE,
  WITH_TERMS,
} from "./directory";
import { showChecks } from "./matching";
import { test, expect, type Page } from "./fixtures";
import { startServer, type Server } from "./server";
import {
  answerAt,
  answersAgain,
  call,
  describeSearch,
  findings,
  fitsViewport,
  go,
  isPhone,
  oldLine,
  settled,
  stopAnswering,
  tabKey,
  themes,
  useTheme,
} from "./session";

// The page of the reviewed sources: what chai proposes, one confirmation, and
// the sources it runs. The synthetic server serves a fixed Arbeitnow directory
// unless a test intercepts the requests. Checks use a fake provider.

const PASSWORD = "synthetic-browser-password";
const NAME = "Arbeitnow Germany";
const CONFIRM = "**/api/v1/sources/directory/confirm";

const list = (page: Page) => page.getByRole("main");
const box = (page: Page) =>
  page.getByRole("group", { name: "What happens when you confirm" });
const tick = (page: Page, name = NAME) =>
  page.getByRole("checkbox", { name, exact: true });
const confirmButton = (page: Page) =>
  list(page).getByRole("button", { name: /^Confirm/ });
const slip = (page: Page) => page.locator(".ch-slip").last();
const sources = (page: Page) =>
  page.getByRole("table", { name: "Your sources" });
const row = (page: Page, name: string) =>
  sources(page).getByRole("row").filter({ hasText: name });

/**
 * Open the page and wait until it says what a confirmation would do, at
 * `origin` as from another computer.
 */
async function openDirectory(page: Page, origin = "") {
  await go(page, "sources/reviewed");
  if (origin) {
    await answerAt(page, origin);
    await page.goto(`${origin}/#sources/reviewed`);
  }
  await expect(
    page.getByRole("heading", { name: "Reviewed sources" }),
  ).toBeVisible();
  await expect(box(page)).not.toContainText("Looking at what starts");
  await expect(box(page).getByRole("status")).not.toBeEmpty();
  const change = list(page).getByRole("button", {
    name: "Change",
    exact: true,
    expanded: false,
  });
  if (isPhone(page) && (await change.isVisible())) await change.click();
}
/** Confirm what is on screen; the list of sources follows. */
async function confirm(page: Page) {
  await confirmButton(page).click();
  await expect(sources(page)).toBeVisible();
  await expect(page).toHaveURL(/#sources$/);
}

/** Come back to the tab, which reads what is on screen again. */
const refocus = (page: Page) =>
  page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
const reviewAgain = (page: Page) =>
  box(page).getByRole("button", { name: "Look again" }).click();

/** Every confirmation the page sends. */
function confirmations(page: Page) {
  const sent: string[] = [];
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      request.url().endsWith("/directory/confirm")
    )
      sent.push(request.url());
  });
  return sent;
}

/** Confirm the whole release over REST, as the test's own setup. */
async function confirmAll(page: Page) {
  await go(page, "today");
  const state = await call(page, "/sources/directory/selection");
  const body = {
    expected_version: state.version,
    expected_generation: state.generation,
    expected_directory_revision: state.directory_revision,
    selection: {
      country: "DE",
      cities: null,
      kinds: ["arbeitnow"],
      excluded_keys: [],
    },
  };
  const review = await call(page, "/sources/directory/review", "POST", body);
  await call(page, "/sources/directory/confirm", "POST", {
    ...body,
    expected_confirmation_version: review.expected_confirmation_version,
    review_digest: review.review_digest,
  });
}

/** A source of the person's own for the board the directory proposes. */
const addOwn = (page: Page, enabled = true) =>
  call(page, "/sources", "POST", {
    name: "My German board",
    kind: "arbeitnow",
    config: {},
    enabled,
  });

test.describe("a new workspace", () => {
  // Its own first-run server: only the password is set, nothing else.
  test.use({ signedIn: false });
  let server: Server;
  test.beforeAll(async () => {
    test.setTimeout(120_000);
    server = await startServer({ empty: true, timeout: 110_000 });
  });
  test.afterAll(async () => server?.stop());

  test("a confirmed source waits for Start even outside First steps", async ({
    page,
  }) => {
    const sent = confirmations(page);
    await page.goto(server.url + "/");
    await page.locator("input[name=password]").fill(PASSWORD);
    await page
      .getByRole("button", { name: "Open the door", exact: true })
      .click();
    await page.goto(server.url + "/#sources");
    await page.getByRole("link", { name: "See the reviewed sources" }).click();
    await expect(list(page)).toContainText(
      "We read the rules of each site before it came on this list.",
    );
    await expect(tick(page)).toBeChecked();
    const line = page.getByRole("row").filter({ hasText: NAME });
    await expect(line).toContainText("Every hour.");
    await expect(line).toContainText("All of Germany");
    await expect(line).toContainText("Only the newest two pages are checked.");
    await line.getByRole("button", { name: /^Their terms/ }).click();
    const terms = page.getByRole("dialog", { name: "Their terms" });
    await expect(
      terms.getByRole("link", { name: /^Their terms/ }),
    ).toHaveAttribute("href", "https://www.arbeitnow.com/terms");
    await terms.getByRole("button", { name: "Close" }).click();
    await expect(box(page)).toContainText("1 source to save.");
    await expect(list(page)).toContainText(
      "When we add sources that fit your choice, chai tells you. None starts by itself.",
    );
    expect(sent).toEqual([]);

    await confirmButton(page).click();
    await expect(slip(page)).toContainText("Your choice is confirmed.");
    expect(sent).toHaveLength(1);
    expect((await call(page, "/collection/runs")).total).toBe(0);
    await page.goto(server.url + "/#setup?step=done");
    await page.getByRole("button", { name: "Start looking" }).click();
    await expect(page).toHaveURL(/#today$/);
    await page.goto(server.url + "/#sources");
    await expect(row(page, NAME)).toContainText("Waiting for its turn");
    // The list sets its own schedule, so there is none to change here.
    await expect(page.getByLabel("How often")).toBeHidden();

    // The fake provider answers the check with one synthetic job.
    const collected = await fetch(server.url + "/__e2e__/collect", {
      method: "POST",
    });
    expect(collected.status).toBe(204);
    await page.reload();
    await expect(row(page, NAME)).toContainText("1 new");
    await page.goto(server.url + "/#sources/reviewed");
    await expect(box(page)).toContainText("This choice is confirmed");
    await expect(box(page)).toContainText("1 read, 1 new job.");
    await page.goto(server.url + "/#jobs");
    await expect(page.locator("#content")).toContainText(
      "Synthetic platform engineer",
    );
  });
});

test("First steps shows the Map words and sends them only with Confirm", async ({
  page,
}) => {
  const release = withMap();
  const sent = await fakeDirectory(page, release);
  await showChecks(page, "off", {
    before_start: { collection_version: 0, sources: {} },
  });
  await go(page, "setup?step=jobs");
  await page.getByRole("button", { name: "See the list" }).click();
  await expect(page).toHaveURL(/#sources\/reviewed\?from=setup$/);
  const line = list(page)
    .getByRole("row")
    .filter({ has: tick(page, "career-ops Map") });
  await expect(tick(page, "career-ops Map")).toBeChecked();
  if (isPhone(page)) {
    await expect(list(page)).toContainText("Munich, Germany");
    await list(page)
      .getByRole("button", { name: "Change", exact: true })
      .click();
  }
  await expect(tick(page, "career-ops")).toBeChecked();
  if (isPhone(page))
    await list(page)
      .getByRole("button", { name: "Show list", exact: true })
      .click();
  await expect(line).toContainText(
    "Once a day. Sends your search words and city to mcp.career-ops.org.",
  );
  await expect(line).toContainText("Germany, last 14 days. No CV is sent.");
  for (const { query } of release.plan.searches)
    await expect(line.getByText(query, { exact: true })).toBeVisible();
  await expect(box(page)).toContainText("3 sources to save.");
  await expect(box(page)).toContainText(
    "Choose Start in First steps when you are ready.",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await line.getByRole("button", { name: "Hide details" }).click();
  await expect(line).not.toContainText("Backend engineer Munich");
  expect(sent).toHaveLength(0);
  await confirmButton(page).click();
  await expect(page).toHaveURL(/#setup\?step=done$/);
  expect(sent).toHaveLength(1);
  expect(sent[0].map_search).toEqual(release.plan);
});

test("the Map shows the chosen city even when the nearby offices differ", async ({
  page,
}) => {
  const release = withMap();
  const circles = [{ id: 2867714, km: 18 }];
  const area = { country: "DE", cities: ["Garching"], circles };
  const sent = await fakeDirectory(page, {
    ...release,
    saved: { ...area, kinds: ["career_ops"], excluded_keys: [] },
  });
  await page.route("**/api/v1/sources/directory/places", (route) =>
    route.fulfill({
      json: {
        ...area,
        centres: [
          {
            ...circles[0],
            name: "Munich",
            state: "Bavaria",
            country: "Germany",
          },
        ],
      },
    }),
  );
  await openDirectory(page);
  await expect(cities(page)).toContainText("Within 18 km");
  const map = list(page)
    .getByRole("row")
    .filter({ has: tick(page, "career-ops Map") });
  await expect(map.getByText("Backend engineer Munich")).toBeVisible();
  await expect(map).not.toContainText("Garching");
  await confirm(page);
  expect(sent[0].selection.circles).toEqual(circles);
  expect(sent[0].map_search).toEqual(release.plan);
});

test("an added Map waits and a changed search needs a new review", async ({
  page,
}) => {
  const release = withMap();
  const sent = await fakeDirectory(page, {
    ...release,
    mapAdded: true,
    saved: {
      country: "DE",
      cities: ["Munich"],
      kinds: ["arbeitnow", "ashby"],
      excluded_keys: [],
    },
  });
  await openDirectory(page);
  await expect(list(page)).toContainText(
    "You already follow 2 sources. Confirm to start the new one.",
  );
  await expect(box(page)).toContainText("1 source starts when you confirm.");
  await expect(tick(page, "career-ops Map")).toBeChecked();
  await expect(list(page).getByText("Backend engineer Munich")).toBeVisible();
  await expect(
    list(page).getByRole("link", { name: "What I look for" }),
  ).toHaveAttribute("href", "#preferences");
  await list(page)
    .getByRole("button", { name: "Their terms: career-ops Map" })
    .click();
  const terms = page.getByRole("dialog", { name: "Their terms" });
  await expect(terms.getByRole("link")).toHaveAttribute(
    "href",
    "https://example.org/career_ops/terms",
  );
  await page.keyboard.press("Escape");
  await list(page).getByRole("button", { name: "Hide details" }).click();
  await expect(list(page)).not.toContainText("Backend engineer Munich");
  await settled(page);
  release.plan.searches[0].query = "minimum pay EUR 70000 Berlin";
  await refocus(page);
  await expect(box(page)).toContainText(
    "The searches on the career-ops Map changed.",
  );
  await expect(confirmButton(page)).toHaveCount(0);
  await reviewAgain(page);
  await expect(
    list(page).getByText("minimum pay EUR 70000 Berlin"),
  ).toBeVisible();
  await tick(page, "career-ops Map").uncheck();
  await expect(box(page)).toContainText("Nothing starts and nothing stops.");
  await confirm(page);
  expect(sent[0].map_search).toBeUndefined();
  await openDirectory(page);
  await expect(tick(page, "career-ops Map")).not.toBeChecked();
});

test("changed Map words stay visible while finding an employer, then replace the old searches", async ({
  page,
}) => {
  const release = withMap();
  const sent = await fakeDirectory(page, release);
  await openDirectory(page);
  await confirm(page);
  const source = row(page, "career-ops Map");
  await expect(source).toContainText("Just now, 1 new");
  await expect(source).not.toContainText("One company");
  release.plan.searches[0].query = "Baker Munich";
  await openDirectory(page);
  await list(page).getByLabel("Find one").fill("Works");
  const map = list(page)
    .getByRole("row")
    .filter({ has: tick(page, "career-ops Map") });
  await expect(map).toContainText(
    "Chai keeps the previous searches until you confirm.",
  );
  await expect(map.getByText("Baker Munich")).toBeVisible();
  expect(sent).toHaveLength(1);
  await confirm(page);
  expect(sent[1].map_search).toEqual(release.plan);
});

test("Job sites shows the confirmed Map and where to turn it off", async ({
  page,
}) => {
  await fakeDirectory(page, withMap());
  await openDirectory(page);
  await page.route("**/api/v1/providers", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "career_ops",
            name: "career-ops Map",
            capability: { kind: "search", supported: true },
            policy: { enabled: true, min_interval_seconds: 5 },
            runtime: { requests_day: 2 },
          },
        ],
      },
    }),
  );
  await confirm(page);
  await go(page, "settings?section=advanced");
  const site = page
    .getByRole("table", { name: "Job sites" })
    .getByRole("row")
    .filter({ hasText: "career-ops Map" });
  await expect(site).toContainText("Once a day");
  await expect(
    site.getByRole("cell", { name: "5 seconds (fixed)", exact: true }),
  ).toBeVisible();
  await expect(site).toContainText("2 visits");
  await expect(
    site.getByRole("link", { name: "Reviewed sources" }),
  ).toHaveAttribute("href", "#sources/reviewed");
  await expect(site.getByRole("textbox")).toHaveCount(0);
});

test("the Map waits without a title and leaves the other sources ready", async ({
  page,
}) => {
  const release = withMap();
  release.plan.searches = [];
  await fakeDirectory(page, release);
  await openDirectory(page);
  await expect(
    list(page).getByRole("link", { name: "Names of your work", exact: true }),
  ).toHaveAttribute("href", "#sources/names");
  await expect(box(page)).toContainText("2 sources start when you confirm.");
  await expect(list(page)).not.toContainText("Stays on");
});

test("an edit is reviewed before it can be confirmed", async ({ page }) => {
  await confirmAll(page);
  const sent = confirmations(page);
  await openDirectory(page);
  await expect(box(page)).toContainText("This choice is confirmed");
  await expect(confirmButton(page)).toHaveCount(0);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    "**/directory/review",
    async (route) => {
      await held;
      await route.continue();
    },
    { times: 1 },
  );
  await tick(page).uncheck();
  await expect(box(page)).toContainText("Looking at what starts.");
  await expect(confirmButton(page)).toHaveCount(0);
  release();
  await expect(box(page)).toContainText(
    `${NAME} stops. The jobs you already have stay.`,
  );
  await expect(box(page)).toContainText(
    "Until then your earlier choice counts: Arbeitnow, all of Germany.",
  );
  await expect(confirmButton(page)).toHaveText("Confirm");
  // What is not confirmed is still here after leaving, and says so.
  await go(page, "sources");
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await expect(list(page)).toContainText(
    "You changed this list and did not confirm it yet.",
  );
  await expect(tick(page)).not.toBeChecked();
  await page.getByRole("button", { name: "Undo my changes" }).click();
  await expect(tick(page)).toBeChecked();
  await expect(box(page)).toContainText("This choice is confirmed");
  expect(sent).toEqual([]);
  await tick(page).uncheck();
  // The browser hands out what a request carries only while it is held.
  await page.route(CONFIRM, (route) => {
    const { selection } = route.request().postDataJSON();
    expect(selection.excluded_keys).toEqual(["arbeitnow-de"]);
    return route.continue();
  });
  await confirm(page);
  await expect(slip(page)).toContainText("Your choice is confirmed.");
  expect(sent).toHaveLength(1);
  await expect(row(page, NAME)).toContainText("Turned off");
  expect(
    (await call(page, "/sources/directory/selection")).confirmed.excluded_keys,
  ).toEqual(["arbeitnow-de"]);
});

test("a refused confirmation takes a new review, not a second click", async ({
  page,
}) => {
  const sent = confirmations(page);
  let reviews = 0;
  page.on("requestfinished", (request) => {
    if (request.url().endsWith("/directory/review")) reviews++;
  });
  await openDirectory(page);
  // Opening reviews twice, and the second must not see the change below.
  await expect.poll(() => reviews).toBe(2);
  await addOwn(page, false);
  await confirmButton(page).dblclick();
  await expect(box(page)).toContainText(
    "Not confirmed: this list changed since you read it",
  );
  await expect(confirmButton(page)).toHaveCount(0);
  await expect(box(page)).toContainText(
    `${NAME}: Your own source for it is paused. Before: Starts when you confirm.`,
  );
  await reviewAgain(page);
  await expect(box(page)).toContainText(
    `You already follow ${NAME} with “My German board” (paused), so chai does not add it twice.`,
  );
  await expect(tick(page)).toBeChecked();
  expect(sent).toHaveLength(1);
  expect(
    (await call(page, "/sources/directory/selection")).confirmed,
  ).toBeNull();
  await confirm(page);
  await expect(row(page, NAME)).toHaveCount(0);
});

test("a change behind the review locks it instead of replacing it", async ({
  page,
}) => {
  // The person's own paused source holds the board back.
  await go(page, "today");
  const own = await addOwn(page, false);
  await openDirectory(page);
  await expect(confirmButton(page)).toBeEnabled();
  await call(page, `/sources/${own.id}?expected_version=1`, "DELETE");
  await refocus(page);
  const changed = "This list changed since you read it";
  await expect(box(page)).toContainText(changed);
  await expect(box(page)).toContainText(
    `${NAME}: Starts when you confirm. Before: Your own source for it is paused.`,
  );
  await expect(confirmButton(page)).toHaveCount(0);
  await expect(tick(page)).toBeDisabled();
  // The way out is also at the top, before 40 sources that do not answer.
  await expect(list(page)).toContainText(
    "Your ticks wait until you look at this list again.",
  );

  // Another look cannot release the lock, even if it never gets an answer.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  const selection = "**/directory/selection";
  await page.route(selection, async (route) => {
    await held;
    await route.abort();
  });
  const reading = page.waitForRequest(selection);
  await refocus(page);
  await reading;
  await expect(box(page)).toContainText(changed);
  await expect(tick(page)).toBeDisabled();
  release();
  await settled(page);
  await expect(box(page)).toContainText(changed);
  await expect(confirmButton(page)).toHaveCount(0);
  await expect(tick(page)).toBeDisabled();
  await page.unroute(selection);
  // Keep the comparison through a failed explicit retry as well.
  let fail = () => {};
  const retry = new Promise<void>((resolve) => (fail = resolve));
  await page.route(
    selection,
    async (route) => {
      await retry;
      await route.fulfill({ status: 403, json: {} });
    },
    { times: 1 },
  );
  await reviewAgain(page);
  await expect(box(page)).toContainText("Looking");
  fail();
  await expect(
    box(page).getByRole("button", { name: "Look again" }),
  ).toBeEnabled();
  await expect(box(page)).toContainText(
    `${NAME}: Starts when you confirm. Before: Your own source for it is paused.`,
  );
  await reviewAgain(page);
  await expect(box(page)).toContainText("1 source starts");
  await expect(confirmButton(page)).toBeEnabled();
});

test("a confirmed choice that another tab narrows is not called confirmed", async ({
  page,
}) => {
  await confirmAll(page);
  await openDirectory(page);
  await expect(box(page)).toContainText("This choice is confirmed");
  const state = await call(page, "/sources/directory/selection");
  await call(page, "/sources/directory/selection", "PUT", {
    expected_version: state.version,
    expected_generation: state.generation,
    expected_directory_revision: state.directory_revision,
    selection: { ...state.selection, excluded_keys: ["arbeitnow-de"] },
  });
  await refocus(page);
  await expect(box(page)).not.toContainText("This choice is confirmed");
  await expect(box(page)).toContainText("This list changed since you read it");
  await expect(confirmButton(page)).toHaveCount(0);
  // The choice of this tab stays, and would start the source again.
  await reviewAgain(page);
  await expect(box(page)).toContainText("1 source starts");
  await expect(box(page)).toContainText(
    "Until then your earlier choice counts",
  );
});

test("a failed read afterwards cannot undo a successful confirmation", async ({
  page,
}) => {
  await confirmAll(page);
  await openDirectory(page);
  await tick(page).uncheck();
  await expect(box(page)).toContainText(`${NAME} stops.`);
  await page.route("**/directory/selection", (route) => route.abort());
  await confirm(page);
  await expect(slip(page)).toContainText("Your choice is confirmed.");
  // Without an answer the page does not guess what holds.
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await expect(
    page.getByText("Could not load the reviewed sources"),
  ).toBeVisible({ timeout: 15_000 });
  await page.unroute("**/directory/selection");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(box(page)).toContainText("This choice is confirmed");
  await expect(tick(page)).not.toBeChecked();
});

test("leaving during a second look keeps an unanswered confirmation", async ({
  page,
}) => {
  await confirmAll(page);
  const sent = confirmations(page);
  await openDirectory(page);
  await tick(page).uncheck();
  await expect(box(page)).toContainText(`${NAME} stops.`);
  await page.route(CONFIRM, async (route) => {
    await route.fetch();
    await route.abort();
  });
  const selection = "**/directory/selection";
  // A refused lookup is not retried, so the next read is the person's.
  await page.route(
    selection,
    (route) => route.fulfill({ status: 403, json: {} }),
    { times: 1 },
  );
  const failed = page.waitForResponse(selection);
  await confirmButton(page).click();
  await failed;
  await expect(box(page)).toContainText("It may have worked.", {
    timeout: 15_000,
  });
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(selection, async (route) => {
    await held;
    await route.continue();
  });
  const reading = page.waitForRequest(selection);
  await reviewAgain(page);
  await reading;
  await go(page, "sources");
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await expect(box(page)).toContainText("It may have worked.");
  release();
  await expect(box(page)).toContainText("This choice is confirmed");
  await expect(tick(page)).not.toBeChecked();
  expect(sent).toHaveLength(1);
});

test("a lost answer says what is confirmed now and is never sent again", async ({
  page,
}) => {
  const sent = confirmations(page);
  await openDirectory(page);
  // The confirmation never arrives.
  await page.route(CONFIRM, (route) => route.abort(), { times: 1 });
  await confirmButton(page).click();
  await expect(box(page)).toContainText("Chai did not answer");
  await expect(box(page)).toContainText("Confirmed now: nothing.");
  await expect(confirmButton(page)).toHaveCount(0);
  await reviewAgain(page);
  await expect(confirmButton(page)).toBeEnabled();
  expect(sent).toHaveLength(1);
  // It arrives, but its answer and the first looks are lost.
  let lost = true;
  await page.route("**/directory/selection", (route) =>
    lost ? route.abort() : route.continue(),
  );
  await page.route(
    CONFIRM,
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await confirmButton(page).click();
  await expect(box(page)).toContainText("It may have worked.");
  await expect(tick(page)).toBeDisabled();
  lost = false;
  await reviewAgain(page);
  await expect(box(page)).toContainText("This choice is confirmed");
  expect(sent).toHaveLength(2);
  await go(page, "sources");
  await expect(row(page, NAME)).toHaveCount(1);
});

test("leaving the page keeps a confirmation without a result", async ({
  page,
}) => {
  await confirmAll(page);
  const sent = confirmations(page);
  await openDirectory(page);
  await tick(page).uncheck();
  await expect(box(page)).toContainText(`${NAME} stops.`);
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(
    CONFIRM,
    async (route) => {
      await held;
      await route.abort();
    },
    { times: 1 },
  );
  await confirmButton(page).click();
  await expect(box(page)).toContainText("Confirming your choice.");
  await page.getByRole("link", { name: "Back to the sources" }).click();
  await expect(sources(page)).toBeVisible();
  answer();
  await settled(page);
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await expect(box(page)).toContainText("Chai did not answer");
  await expect(box(page)).toContainText(
    "Confirmed now: Arbeitnow, all of Germany.",
  );
  await expect(tick(page)).not.toBeChecked();
  await expect(confirmButton(page)).toHaveCount(0);
  await go(page, "sources");
  await page.getByRole("link", { name: "Reviewed sources" }).click();
  await reviewAgain(page);
  await expect(confirmButton(page)).toBeEnabled();
  expect(sent).toHaveLength(1);
});

test("a refused review can be asked for again", async ({ page }) => {
  let refused = true;
  await page.route("**/directory/review", (route) =>
    refused
      ? route.fulfill({
          status: 409,
          json: {
            error: {
              code: "directory_conflict",
              status: 409,
              message: "This release reuses a saved board.",
            },
          },
        })
      : route.continue(),
  );
  await go(page, "sources/reviewed");
  await expect(box(page)).toContainText("Chai could not look at what starts");
  await expect(box(page)).toContainText("This release reuses a saved board.");
  // The choices are still there, because changing them can be the way out.
  await expect(tick(page)).toBeEnabled();
  refused = false;
  await reviewAgain(page);
  await expect(box(page)).toContainText("1 source starts");
  await expect(confirmButton(page)).toBeEnabled();
});

test("offline nothing is confirmed, then or on reconnect", async ({
  page,
  context,
}) => {
  const sent = confirmations(page);
  await openDirectory(page, "http://chai.example.test");
  await expect(confirmButton(page)).toBeEnabled();
  await context.setOffline(true);
  await expect(box(page)).toContainText("You are offline");
  await expect(confirmButton(page)).toHaveCount(0);
  await context.setOffline(false);
  await expect(confirmButton(page)).toBeEnabled();
  await settled(page);
  expect(sent).toEqual([]);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("on the computer that runs chai a choice is confirmed without a network", async ({
  page,
  context,
}) => {
  await openDirectory(page);
  await expect(confirmButton(page)).toBeEnabled();
  await answerAt(page, new URL(page.url()).origin);
  await context.setOffline(true);
  await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(false);
  await expect(confirmButton(page)).toBeEnabled();
  const sent = confirmations(page);
  await confirmButton(page).click();
  await expect(sources(page)).toBeVisible();
  expect(sent).toHaveLength(1);
  await context.setOffline(false);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("a double click confirms once", async ({ page }) => {
  const sent = confirmations(page);
  await openDirectory(page);
  await expect(confirmButton(page)).toBeEnabled();
  await confirmButton(page).dblclick();
  await expect(sources(page)).toBeVisible();
  await settled(page);
  expect(sent).toHaveLength(1);
});

/** The cities to take jobs from. */
const cities = (page: Page) =>
  list(page).getByRole("group", { name: "Cities" });
const city = (page: Page, name: string) =>
  cities(page).getByRole("checkbox", { name });

test("All cities shows each starting site's terms before confirming", async ({
  page,
}) => {
  const sent = await fakeDirectory(page, { entries: WITH_TERMS });
  await openDirectory(page);
  await expect(city(page, "All cities")).toBeChecked();
  await expect(tick(page, "Example Terms 0")).toHaveCount(0);
  for (const site of ["Workable", "Softgarden"]) {
    await expect(
      list(page).getByText(
        `${site} has not said whether automatic checks are allowed.`,
        { exact: false },
      ),
    ).toHaveCount(1);
    await expect(
      list(page).getByRole("link", { name: `Their terms: ${site}` }),
    ).toHaveAttribute(
      "href",
      `https://example.org/${site.toLowerCase()}/terms`,
    );
  }
  await fitsViewport(page);
  await confirm(page);
  expect(sent).toHaveLength(1);
  expect(sent[0].selection.kinds).toEqual(
    expect.arrayContaining(["workable", "softgarden"]),
  );
});

test("a choice without a starting site with unclear terms shows no notice", async ({
  page,
}) => {
  const sent = await fakeDirectory(page, {
    entries: WITH_TERMS,
    yours: ["Leipzig"],
  });
  await openDirectory(page);
  await expect(list(page).getByText("Good to know:")).toHaveCount(0);
  await confirm(page);
  expect(sent).toHaveLength(1);
  expect(sent[0].selection.kinds).not.toContain("workable");
  expect(sent[0].selection.kinds).not.toContain("softgarden");
});

test("cities, kinds and one source off are sent as they were reviewed", async ({
  page,
}) => {
  const confirmed = await fakeDirectory(page, {
    stopping: true,
    yours: ["Munich"],
  });
  await openDirectory(page);
  // What the person looks for is ticked, and the page says so.
  await expect(city(page, "Munich 1")).toBeChecked();
  await expect(cities(page)).toContainText(
    "Chai ticked Munich, because you look for work there.",
  );
  await expect(cities(page)).toContainText(
    "1 source for all of Germany stays in the list.",
  );
  await expect(tick(page, "Example Bakeries")).toHaveCount(0);
  await expect(box(page)).toContainText("2 sources start when you confirm.");
  await expect(list(page)).not.toContainText("You changed this list");
  await expect(box(page)).toContainText("Example Depot stops.");
  await expect(list(page)).toContainText(
    "Only jobs in Munich or for all of Germany.",
  );

  await city(page, "All of Germany 3").check();
  await expect(city(page, "Munich 1")).not.toBeChecked();
  await expect(cities(page)).not.toContainText("Chai ticked");
  await expect(box(page)).toContainText("3 sources start when you confirm.");
  await city(page, "Munich 1").check();
  await expect(city(page, "All of Germany 3")).not.toBeChecked();
  await city(page, "Leipzig 1").check();
  await expect(list(page)).toContainText(
    "Only jobs in Munich and Leipzig or for all of Germany.",
  );
  await tick(page, "Example Board Germany").uncheck();
  await expect(box(page)).toContainText("2 sources start when you confirm.");
  // What was ticked is still there after another page.
  await go(page, "today");
  await openDirectory(page);
  await expect(city(page, "Leipzig 1")).toBeChecked();
  await expect(list(page)).toContainText("You changed this list");
  await city(page, "Leipzig 1").uncheck();
  await expect(box(page)).toContainText("1 source starts when you confirm.");
  await fitsViewport(page);
  await confirmButton(page).click();
  await expect(sources(page)).toBeVisible();
  expect(confirmed).toHaveLength(1);
  expect(confirmed[0].selection).toEqual({
    country: "DE",
    cities: ["Munich"],
    kinds: ["arbeitnow", "personio"],
    excluded_keys: ["example-board"],
  });
  expect(confirmed[0].review_digest).toBe(
    JSON.stringify([0, confirmed[0].selection]),
  );
  // What is confirmed was ticked by the person.
  await openDirectory(page);
  await expect(city(page, "Munich 1")).toBeChecked();
  await expect(cities(page)).not.toContainText("Chai ticked");
});

test("a city without a source on the list is said", async ({ page }) => {
  await fakeDirectory(page, { yours: ["Passau"] });
  await openDirectory(page);
  await expect(city(page, "Passau 0")).toBeChecked();
  await expect(cities(page)).toContainText(
    "No source on this list is in Passau. 1 source for all of Germany stays in the list.",
  );
  await expect(box(page)).toContainText("1 source starts when you confirm.");
  // Without any city the same source is left, and the last tick can come back.
  await city(page, "Passau 0").uncheck();
  await expect(
    cities(page).getByRole("checkbox", { checked: true }),
  ).toHaveCount(0);
  await expect(cities(page)).not.toContainText("No source on this list");
  await expect(box(page)).toContainText("1 source starts when you confirm.");
  await page.getByRole("button", { name: "Undo my changes" }).click();
  await expect(city(page, "Passau 0")).toBeChecked();
});

test("a town that chai does not know is said, and all of Germany is ticked", async ({
  page,
}) => {
  await fakeDirectory(page);
  await openDirectory(page);
  const said = cities(page).getByText(
    "Chai found no city it knows in What I look for. It cannot say which of these sources are near you, so it ticked all of Germany.",
  );
  await expect(said).toBeVisible();
  await expect(
    cities(page).getByRole("link", { name: "What I look for" }),
  ).toHaveAttribute("href", "#preferences");
  await expect(city(page, "All of Germany 3")).toBeChecked();
  await expect(box(page)).toContainText("3 sources start when you confirm.");
  await city(page, "Munich 1").check();
  await expect(said).toHaveCount(0);
  await expect(box(page)).toContainText("2 sources start when you confirm.");
});

test("many cities: yours first, then the most, and the others on request", async ({
  page,
}) => {
  await fakeDirectory(page, { entries: MANY, yours: ["Kiel"] });
  await openDirectory(page);
  const ticks = cities(page).locator(".ch-check");
  await expect(ticks).toHaveText([
    "All of Germany 40",
    "Kiel 3",
    "Munich 11",
    "Berlin 4",
    "Kassel 4",
    "Leipzig 4",
    "Bremen 3",
    "Cologne 3",
    "Dresden 3",
  ]);
  const more = cities(page).getByRole("button", { name: "Show 2 more cities" });
  await more.focus();
  await page.keyboard.press("Enter");
  await expect(ticks).toHaveCount(11);
  await expect(city(page, "Hamburg 3")).toBeFocused();
  await page.keyboard.press("Space");
  await expect(city(page, "Hamburg 3")).toBeChecked();
  // No tick changes the order. An employer in two cities starts once.
  await city(page, "Munich 11").check();
  await expect(ticks.nth(1)).toHaveText("Kiel 3");
  await expect(box(page)).toContainText("16 sources start when you confirm.");
  // A row stays short, however many cities are ticked.
  await city(page, "Berlin 4").check();
  await expect(list(page)).toContainText(
    "Only jobs in Kiel, Hamburg and 2 more or for all of Germany.",
  );
  // The sources of a site that is taken off do not stay. A city keeps its number.
  await expect(cities(page)).toContainText(
    "2 sources for all of Germany stay in the list.",
  );
  await list(page).getByRole("checkbox", { name: "Greenhouse" }).uncheck();
  await expect(cities(page)).toContainText(
    "1 source for all of Germany stays in the list.",
  );
  await expect(city(page, "Munich 11")).toBeChecked();
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
});

test("a running source with new places is not announced as a new board", async ({
  page,
}) => {
  await page.route("**/api/v1/sources/directory/selection", (route) =>
    route.fulfill({
      json: {
        waiting: 1,
        confirmed: { pending: { harbor: { ids: [2759794], offices: [] } } },
      },
    }),
  );
  await go(page, "sources");
  await expect(list(page)).toContainText(
    "Changes to 1 reviewed source need your confirmation.",
  );
});

test("new sources of the list are told and start after one more confirmation", async ({
  page,
}) => {
  await fakeDirectory(page, { waiting: 2 });
  await go(page, "sources");
  const told = list(page).getByText(
    "The reviewed list has 2 new sources for you.",
  );
  await expect(told).toBeVisible();
  await page.getByRole("link", { name: "Look at them" }).click();
  await expect(box(page)).toContainText("3 sources start when you confirm.");
  await confirm(page);
  await expect(told).toHaveCount(0);
});

test("a new Avature provider needs its own confirmation", async ({ page }) => {
  const confirmations = await fakeDirectory(page, {
    entries: WITH_AVATURE,
    avatureAdded: true,
    saved: {
      country: "DE",
      cities: ["Munich"],
      kinds: ["personio"],
      excluded_keys: [],
    },
  });
  await go(page, "sources");
  await expect(list(page)).toContainText(
    "The reviewed list has 1 new source for you.",
  );
  await page.getByRole("link", { name: "Look at it" }).click();
  await openDirectory(page);
  await expect(
    list(page).getByRole("checkbox", { name: "Avature" }),
  ).toBeChecked();
  await expect(list(page)).toContainText("Example Grid");
  await expect(box(page)).toContainText("1 source starts when you confirm.");
  expect(confirmations).toHaveLength(0);
  await confirm(page);
  expect(confirmations[0].selection.kinds).toEqual(["personio", "avature"]);
});

test("new employers follow the chosen fields and wait for confirmation", async ({
  page,
}) => {
  await go(page, "today");
  await describeSearch(page, { looking_for: ["Roles: Energy"], ruled_out: [] });
  const confirmations = await fakeDirectory(page, {
    entries: [...WITH_AVATURE, PHENOM],
    avatureAdded: true,
    phenomAdded: true,
    saved: {
      country: "DE",
      cities: ["Munich"],
      kinds: ["personio"],
      excluded_keys: [],
    },
  });
  await openDirectory(page);
  await expect(list(page)).toContainText(
    "Employers in fields you named in What I look for come first.",
  );
  const employers = list(page)
    .getByRole("row")
    .filter({ hasText: /Example Grid|Example Works/ });
  await expect(employers.first()).toContainText("Example Grid");
  await expect(tick(page, PHENOM.name)).toBeChecked();
  await expect(employers.last()).toContainText(
    "Only jobs that name a city you chose",
  );
  await expect(box(page)).toContainText(
    "Chai sends the city name Munich to Example Grid and the city name Munich to Example Works.",
  );
  await fitsViewport(page);
  expect(confirmations).toHaveLength(0);
  await confirm(page);
  expect(confirmations[0].selection.kinds).toEqual([
    "personio",
    "avature",
    "phenom",
  ]);
});

test("confirmation names city searches outside the visible employers", async ({
  page,
}) => {
  const grid = {
    ...WITH_AVATURE.at(-1)!,
    cities: ["Berlin", "Frankfurt", "Munich"],
  };
  const foundry = {
    ...grid,
    key: "example-foundry",
    name: "Example Foundry",
    cities: ["Munich"],
  };
  await fakeDirectory(page, {
    entries: [...MANY, grid, foundry],
    avatureAdded: true,
    saved: {
      country: "DE",
      cities: null,
      kinds: ["greenhouse", "personio"],
      excluded_keys: [],
    },
  });
  await openDirectory(page);
  await expect(tick(page, grid.name)).toHaveCount(0);
  await expect(box(page)).toContainText(
    "Chai sends the city names Berlin, Frankfurt and Munich to Example Grid and the city name Munich to Example Foundry.",
  );
  await list(page).getByLabel("Find one").fill("nobody");
  await expect(tick(page, grid.name)).toHaveCount(0);
  await expect(box(page)).toContainText(
    "Berlin, Frankfurt and Munich to Example Grid",
  );
  await confirm(page);
  await openDirectory(page);
  await city(page, "Munich").check();
  await expect(box(page)).toContainText(
    "Chai sends the city name Munich to Example Grid.",
  );
  await list(page).getByLabel("Find one").fill(grid.name);
  const gridRow = list(page)
    .getByRole("row")
    .filter({ has: tick(page, grid.name) });
  await expect(gridRow).toContainText("Only jobs in Munich.");
  await fitsViewport(page);
});

test("a source of the person's own keeps its board", async ({ page }) => {
  await go(page, "today");
  await addOwn(page);
  await openDirectory(page);
  await expect(list(page)).toContainText(
    "You follow it with a source of your own",
  );
  await expect(box(page)).toContainText(
    `You already follow ${NAME} with “My German board”, so chai does not add it twice.`,
  );
  await expect(box(page)).toContainText("Nothing starts and nothing stops.");
  // Off on this list, the site is still checked.
  await tick(page).uncheck();
  await expect(list(page)).toContainText(
    "Off here. You follow it with a source of your own",
  );
  await expect(box(page)).toContainText(
    `${NAME} is off on this list only. You follow it with “My German board”, which stays as it is.`,
  );
});

/** The reviewed source is beyond the list that is read, once `held` is over. */
const beyond = (page: Page, held?: Promise<void>) =>
  page.route(/\/api\/v1\/sources\?/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await held;
    return route.fulfill({
      response,
      json: {
        ...body,
        items: body.items.filter((item: { managed: boolean }) => !item.managed),
        total: 501,
      },
    });
  });

test("a source beyond the loaded list is not passed over", async ({ page }) => {
  await confirmAll(page);
  await beyond(page);
  await openDirectory(page);
  await expect(list(page)).toContainText("1 not loaded here.");
  await expect(list(page)).toContainText(
    "It is on. How its check stands is not loaded",
  );
});

test("while the list of sources is read, nothing is said about the checks", async ({
  page,
}) => {
  await confirmAll(page);
  const answer = hold();
  await beyond(page, answer.held);
  const asked = page.waitForRequest(/\/api\/v1\/sources\?/);
  await openDirectory(page);
  await asked;
  await expect(box(page)).toContainText("This choice is confirmed");
  await expect(tick(page)).toBeChecked();
  await expect(list(page)).not.toContainText("not loaded");
  answer.release();
  await expect(box(page)).toContainText("1 not loaded here.");
  await expect(list(page)).toContainText(
    "It is on. How its check stands is not loaded",
  );
});

test("a list of sources that cannot be read is called not loaded", async ({
  page,
}) => {
  await confirmAll(page);
  await page.route(/\/api\/v1\/sources\?/, (route) =>
    route.fulfill({ status: 500, json: {} }),
  );
  await openDirectory(page);
  await expect(box(page)).toContainText("1 not loaded here.", {
    timeout: 15_000,
  });
  await expect(list(page)).toContainText(
    "It is on. How its check stands is not loaded",
  );
});

test("when chai stops, the checks of the reviewed sources say from when they are", async ({
  page,
}) => {
  await confirmAll(page);
  await goTimed(page, "sources/reviewed");
  await expect(box(page)).toContainText("1 waiting for their first look");
  // The page reads its list once more, 300 ms after it took what is chosen now.
  await page.clock.fastForward(300);
  await settled(page);
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  await expect(oldLine(page)).toBeVisible();
  await expect(box(page)).toContainText("1 waiting for their first look");
  // The line is enough.
  await expect(box(page)).not.toContainText("could not read this list again");
  await answersAgain(page);

  // Only the choice itself could not be read again.
  await page.route("**/sources/directory/**", (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await page.evaluate(() => dispatchEvent(new Event("visibilitychange")));
  await expect(oldLine(page)).toContainText(
    "This page could not be read again.",
  );
  await page.unroute("**/sources/directory/**");
  await answersAgain(page);
});

test("the places a source keeps are visible before confirming and later", async ({
  page,
}) => {
  await fakeDirectory(page, { entries: MANY });
  await openDirectory(page);
  const source = page
    .getByRole("row")
    .filter({ has: tick(page, "Example Employer 1") });
  const rule =
    "On Ashby, Lever, Personio and Greenhouse boards with jobs abroad, chai skips jobs that only say “Remote” or “Anywhere”. It keeps jobs without a place and those open to all of Europe or the world.";
  await expect(source).toContainText("Only jobs in Germany.");
  await expect(list(page)).toContainText(rule);
  await fitsViewport(page);
  await confirmButton(page).click();
  await expect(sources(page)).toBeVisible();
  await openDirectory(page);
  await expect(box(page)).toContainText("This choice is confirmed");
  await expect(source).toContainText("Only jobs in Germany.");
  await expect(list(page)).toContainText(rule);
});

test("a list of 40 sources comes 20 at a time and finds one by its name", async ({
  page,
}) => {
  await fakeDirectory(page, { entries: MANY });
  await openDirectory(page);
  await expect(box(page)).toContainText("40 sources start when you confirm.");
  await expect(list(page)).toContainText("1 to 20 of 40");
  const last = tick(page, "Example Employer 39");
  await expect(last).toHaveCount(0);
  await page.getByRole("button", { name: "Show 20 more" }).click();
  await expect(last).toBeVisible();
  await list(page).getByLabel("Find one").fill("employer 39");
  await expect(page.getByRole("row").filter({ has: last })).toHaveCount(1);
  await expect(tick(page, "Example Employer 2")).toHaveCount(0);
  await last.uncheck();
  // The one that is found goes; the ones out of sight stay in.
  await expect(box(page)).toContainText("39 sources start when you confirm.");
  await list(page).getByLabel("Find one").fill("nobody");
  await expect(list(page)).toContainText("No source has this name.");
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
});

test("a reviewed source leads to its list and refuses the letters", async ({
  page,
}) => {
  await confirmAll(page);
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET" && !request.url().endsWith("/review"))
      writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
  });
  await go(page, "sources");
  const line = row(page, NAME);
  await expect(line).toContainText("Reviewed:");
  await expect(line).toContainText("Waiting for its turn");
  await line.getByRole("button", { name: `More about ${NAME}` }).click();
  const sheet = page.getByRole("region", { name: new RegExp(NAME) });
  await expect(sheet.getByRole("button", { name: "Edit" })).toHaveCount(0);
  await expect(sheet.getByRole("button", { name: /^Delete/ })).toHaveCount(0);
  if (!isPhone(page)) {
    await sheet.focus();
    for (const key of ["e", "c", "p"]) await page.keyboard.press(key);
    await expect(page.locator("dialog[open]")).toHaveCount(0);
  }
  expect(writes).toEqual([]);

  // Check all now leaves the reviewed source out: it has its own schedule.
  const bulk: { items: { id: string }[] }[] = [];
  await page.route("**/api/v1/sources/bulk", (route, request) => {
    bulk.push(request.postDataJSON());
    return route.abort();
  });
  await page.getByRole("button", { name: "Check all now" }).click();
  await expect.poll(() => bulk.length).toBe(1);
  expect(bulk[0].items.filter(({ id }) => id.startsWith("managed_"))).toEqual(
    [],
  );
  await page.unroute("**/api/v1/sources/bulk");

  // A check that waits can still be stopped.
  await sheet.getByRole("button", { name: /^Stop/ }).first().click();
  await expect(slip(page)).toContainText("Stopped checking");
  await expect(line).toContainText("Stopped");
});

test("a failed check of a reviewed source offers no retry", async ({
  page,
}) => {
  await confirmAll(page);
  const failed = { state: "failed", error: "Blocked by the site." };
  await page.route(/\/api\/v1\/(sources|collection\/runs)\?/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items) {
      if (!item.managed) continue;
      const run = item.last_run ?? item;
      Object.assign(run, { state: "failed" });
      Object.assign(run.tasks[0], failed);
      if (item.last_run)
        Object.assign(item, {
          last_outcome: "failed",
          last_error: failed.error,
        });
    }
    return route.fulfill({ response, json: body });
  });
  await go(page, "sources");
  await expect(row(page, NAME)).toContainText("Blocked by the site");
  const sheet = page.getByRole("region", { name: new RegExp(NAME) });
  await expect(sheet).toContainText("The site blocked the last check");
  await expect(
    sheet.getByRole("button", { name: /^(Try now|Again)/ }),
  ).toHaveCount(0);
  await expect(
    sheet.getByRole("link", { name: /reviewed sources/i }),
  ).toHaveAttribute("href", "#sources/reviewed");
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("a check that waits says why, and automatic checks can resume", async ({
  page,
}) => {
  await go(page, "sources");
  await call(page, "/collection", "PATCH", {
    enabled: false,
    expected_version: (await call(page, "/collection")).version,
  });
  await page.reload();
  await openDirectory(page);
  await expect(box(page)).toContainText(
    "The checks wait: all checks are paused.",
  );
  await expect(box(page)).not.toContainText("in a few minutes");
  await confirm(page);
  await expect(row(page, NAME)).toContainText("Waiting: all checks are paused");
  await openDirectory(page);
  await box(page).getByRole("button", { name: "Let all checks go on" }).click();
  await expect(box(page)).not.toContainText("The checks wait");
  expect((await call(page, "/collection")).enabled).toBe(true);
});

test("a provider that starts to cool down is noticed while the page is open", async ({
  page,
}) => {
  await page.clock.install();
  await openDirectory(page);
  await expect(box(page)).not.toContainText("The checks wait");
  await page.route("**/api/v1/providers", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items)
      if (item.id === "arbeitnow")
        item.runtime.cooldown_until = new Date(
          Date.now() + 3_600_000,
        ).toISOString();
    return route.fulfill({ response, json: body });
  });
  await expect(async () => {
    await page.clock.runFor(31_000);
    await expect(box(page)).toContainText(
      "Arbeitnow asked chai to wait until",
      { timeout: 1000 },
    );
  }).toPass();
});

test("recovery comes before any confirmation", async ({ page }) => {
  // The service refuses it even when the read came too early to know.
  await page.route(CONFIRM, (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "recovery_required",
          status: 409,
          message:
            "The owner must check the data and choose to go on with it before confirming these sources.",
        },
      },
    }),
  );
  await openDirectory(page);
  await confirmButton(page).click();
  await expect(box(page)).toContainText("Your data was put back");
  await expect(confirmButton(page)).toHaveCount(0);
  await inRecovery(page);
  await page.reload();
  await openDirectory(page);
  await expect(box(page)).toContainText("First look at your data");
  await expect(confirmButton(page)).toHaveCount(0);
  // It is finished on this page, and then the list can be confirmed.
  await page.route("**/api/v1/recovery/complete", async (route) => {
    await page.unroute("**/api/v1/automation");
    await route.fulfill({ json: { paused: false, recovery: null } });
  });
  await list(page)
    .getByRole("button", { name: "Go on with this data" })
    .click();
  const next = list(page).getByText("Chai goes on with this data");
  await expect(next).toBeVisible();
  await expect(next.locator("..")).toBeFocused();
  await expect(confirmButton(page)).toBeEnabled();
});

test("the keyboard chooses and confirms", async ({ page }) => {
  test.skip(isPhone(page), "The phone has no keyboard.");
  const tab = tabKey(page);
  await openDirectory(page);
  await expect(confirmButton(page)).toBeEnabled();
  const kind = tick(page, "Arbeitnow");
  await kind.focus();
  await page.keyboard.press("Space");
  await expect(list(page)).toContainText("Tick at least one name");
  await page.keyboard.press("Space");
  await expect(confirmButton(page)).toBeEnabled();
  for (const next of [
    list(page).getByLabel("Find one"),
    tick(page),
    list(page).getByRole("button", { name: /^Their terms/ }),
    confirmButton(page),
  ]) {
    await page.keyboard.press(tab);
    await expect(next).toBeFocused();
  }
  // What a person must read next takes the focus of the button.
  await page.route(CONFIRM, (route) => route.abort(), { times: 1 });
  await page.keyboard.press("Enter");
  await expect(box(page)).toContainText("Chai did not answer");
  await expect(box(page)).toBeFocused();
});

test("the reviewed sources have no serious accessibility finding", async ({
  page,
}) => {
  // Axe runs on every state of each theme, which outlasts the default timeout.
  test.setTimeout(90000);
  await fakeDirectory(page, { stopping: true });
  for (const theme of themes()) {
    await useTheme(page, theme);
    await page.goto("about:blank");
    await openDirectory(page);
    expect(await findings(page)).toEqual([]);
    await page.route(CONFIRM, (route) => route.abort(), { times: 1 });
    await confirmButton(page).click();
    await expect(list(page)).toContainText("Chai did not answer");
    await fitsViewport(page);
    expect(await findings(page)).toEqual([]);
  }
});

test("a directory of 135 sources fits after every row is shown", async ({
  page,
}) => {
  const entries = Array.from({ length: 135 }, (_, i) => ({
    ...MANY[2 + (i % 38)],
    key: `example-${i}`,
    name: `Example Robotics and Industrial Automation ${i}`,
  }));
  await fakeDirectory(page, { entries });
  await openDirectory(page);
  await expect(list(page)).toContainText("1 to 20 of 135");
  await fitsViewport(page);
  for (let count = 20; count < 135; count += 20) {
    await page.getByRole("button", { name: /^Show \d+ more$/ }).click();
  }
  await expect(tick(page, entries[134].name)).toBeVisible();
  await fitsViewport(page);
});

for (const [visit, yours, names] of [
  ["munich", ["Munich"], ["Example Board Germany", "Klinikum Example"]],
  ["amsterdam", ["Amsterdam"], ["Klinikum Example", "Example Harbor"]],
  [
    "mixed",
    ["Munich", "İstanbul"],
    ["Example Board Germany", "Klinikum Example", "Example Studio"],
  ],
  ["all", null, ABROAD.map((entry) => entry.name)],
  ["ankara", ["Ankara"], ["Example Labs"]],
] as const) {
  test(`reviewed employers across countries: ${visit}`, async ({ page }) => {
    const sent = await fakeDirectory(page, {
      entries: ABROAD,
      yours: yours ? [...yours] : null,
    });
    await openDirectory(page);
    await expect(city(page, "All of Germany 3")).not.toBeChecked();
    for (const name of yours ?? ["All cities"])
      await expect(city(page, name)).toBeChecked();
    for (const entry of ABROAD)
      await expect(tick(page, entry.name)).toHaveCount(
        names.some((name) => name === entry.name) ? 1 : 0,
      );
    await fitsViewport(page);
    if (!yours) {
      await expect(cities(page)).toContainText("all cities in all countries");
      await city(page, "All of Germany 3").check();
      await expect(tick(page, "Example Harbor")).toHaveCount(0);
      await city(page, "Amsterdam 2").check();
      await expect(tick(page, "Klinikum Example")).toHaveCount(1);
      await expect(tick(page, "Example Harbor")).toBeChecked();
    }
    expect(sent).toHaveLength(0);
    await confirm(page);
    expect(sent[0].selection.other_countries).toEqual(
      visit === "mixed"
        ? { TR: ["İstanbul"] }
        : visit === "all"
          ? { NL: ["Amsterdam"] }
          : undefined,
    );
  });
}

test("a new wish does not replace a saved choice", async ({ page }) => {
  await fakeDirectory(page, {
    entries: ABROAD,
    yours: ["Amsterdam"],
    saved: {
      country: "DE",
      cities: null,
      kinds: ["personio", "arbeitnow"],
      excluded_keys: [],
    },
  });
  await openDirectory(page);
  await expect(city(page, "All of Germany 3")).toBeChecked();
  await expect(city(page, "Amsterdam 2")).not.toBeChecked();
  await expect(tick(page, "Example Harbor")).toHaveCount(0);
});
test("a known city with no employers offers another city", async ({ page }) => {
  await fakeDirectory(page, {
    entries: ABROAD,
    yours: ["Exampletown"],
    uncovered: { TR: ["Exampletown"] },
  });
  await go(page, "sources/reviewed");
  await expect(list(page)).toContainText(
    "Chai has no reviewed employers in Exampletown yet.",
  );
  await expect(confirmButton(page)).toHaveCount(0);
  await city(page, "İstanbul 1").check();
  await expect(tick(page, "Example Studio")).toBeChecked();
});

test("a draft with two countries survives a reload", async ({ page }) => {
  await fakeDirectory(page, { entries: ABROAD, yours: ["Munich"] });
  await openDirectory(page);
  await city(page, "Amsterdam 2").check();
  await page.reload();
  await expect(city(page, "Amsterdam 2")).toBeChecked();
  await expect(city(page, "Munich 1")).toBeChecked();
});

test("visible city boxes keep focus for a second press", async ({ page }) => {
  const entries = [
    ...MANY,
    ...ABROAD.filter((entry) => entry.country !== "DE"),
  ];
  await fakeDirectory(page, {
    entries,
    saved: {
      country: "DE",
      cities: null,
      other_countries: { NL: null, TR: null, IE: null },
      kinds: [...new Set(entries.map((entry) => entry.kind))],
      excluded_keys: [],
    },
  });
  await openDirectory(page);

  /** Reverse a change with the keyboard without finding the control again. */
  async function reverse(name: string) {
    const control = city(page, name);
    const checked = await control.isChecked();
    await control.focus();
    for (const state of [!checked, checked]) {
      await page.keyboard.press("Space");
      await expect(control).toBeFocused();
      await expect(control).toBeChecked({ checked: state });
    }
  }

  await expect(city(page, "All cities")).toBeChecked();
  await reverse("All cities");
  await reverse("All of Germany");
  await cities(page)
    .getByRole("button", { name: /Show .* more cities/ })
    .press("Enter");
  await reverse("Amsterdam");
});

test("the country box stays when only a nationwide source is listed", async ({
  page,
}) => {
  await fakeDirectory(page, {
    entries: [ABROAD[0]],
    saved: {
      country: "DE",
      cities: [],
      kinds: ["arbeitnow"],
      excluded_keys: [],
    },
  });
  await openDirectory(page);
  const germany = city(page, "All of Germany");
  await germany.press("Space");
  await expect(germany).toBeFocused();
  await page.keyboard.press("Space");
  await expect(germany).not.toBeChecked();
});

test("the first review takes the city alone and confirms the distances on screen", async ({
  page,
}) => {
  await go(page, "sources");
  const settings = (await call(page, "/preferences")).settings;
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    city: { id: 2867714, km: 18 },
  });
  await openDirectory(page);
  await expect(cities(page)).toContainText("Munich, Bavaria, Germany");
  await expect(cities(page)).toContainText("Within 18 km");
  await expect(tick(page)).toBeChecked();
  await cities(page).getByRole("button", { name: "Change" }).click();
  const dialog = page.getByRole("dialog", { name: "Choose a city" });
  await dialog.getByLabel("Within (km)").fill("30");
  await dialog.getByRole("button", { name: "See the sources" }).click();
  await expect(cities(page)).toContainText("Within 30 km");
  await page.getByRole("button", { name: "Add another city" }).click();
  await dialog.getByLabel("City", { exact: true }).fill("Amsterdam");
  await dialog
    .getByRole("button", {
      name: "Amsterdam, North Holland, Netherlands",
      exact: true,
    })
    .click();
  await dialog.getByRole("button", { name: "See the sources" }).click();
  await expect(cities(page)).toContainText(
    "Amsterdam, North Holland, Netherlands",
  );
  await expect(confirmButton(page)).toBeEnabled();
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await confirm(page);
  const state = await call(page, "/sources/directory/selection");
  expect(state.confirmed.circles).toEqual([
    { id: 2867714, km: 30 },
    { id: 2759794, km: 30 },
  ]);
  const { items } = await call(page, "/sources?limit=500");
  expect(
    items.find((entry: Schema<"Source">) => entry.managed).filters.circles,
  ).toEqual([{ id: 2867714, km: 30 }]);
});

test("the old list stays until the person sees what a shorter distance leaves out", async ({
  page,
}) => {
  await fakeDirectory(page, {
    entries: ABROAD,
    saved: {
      country: "DE",
      cities: ["Munich", "Leipzig"],
      kinds: ["personio", "greenhouse", "arbeitnow"],
      excluded_keys: [],
    },
  });
  await page.route("**/api/v1/sources/directory/places", (route) =>
    route.fulfill({
      json: {
        circles: [{ id: 2867714, km: 30 }],
        country: "DE",
        cities: ["Munich"],
        centres: [
          {
            id: 2867714,
            name: "Munich",
            state: "Bavaria",
            country: "Germany",
            km: 30,
          },
        ],
      },
    }),
  );
  await page.route("**/api/v1/sources/directory/review", async (route) => {
    const { selection } = route.request().postDataJSON();
    if (!selection.circles) return route.fallback();
    return route.fulfill({
      json: {
        selection,
        version: 0,
        generation: 0,
        directory_revision: 7,
        items: [],
        stopping: [],
        lost: [{ title: "Baker", location: "Leipzig" }],
        expected_confirmation_version: 0,
        review_digest: "changed",
      },
    });
  });
  const sent = confirmations(page);
  await openDirectory(page);
  await expect(tick(page, "Example Bakeries")).toBeChecked();
  await page.getByRole("button", { name: "Choose by distance" }).click();
  const dialog = page.getByRole("dialog", { name: "Choose a city" });
  await dialog.getByLabel("City", { exact: true }).fill("Munich");
  await dialog
    .getByRole("button", { name: "Munich, Bavaria, Germany", exact: true })
    .click();
  await dialog.getByRole("button", { name: "See the sources" }).click();
  await expect(list(page)).toContainText(
    "1 job would no longer match the changed sources",
  );
  await expect(list(page)).toContainText("BakerLeipzig");
  await expect(tick(page, "Example Bakeries")).toHaveCount(0);
  expect(sent).toEqual([]);
  await page.getByRole("button", { name: "Choose a whole country" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Germany" })
    .click();
  await expect(tick(page, "Example Bakeries")).toBeChecked();
  await expect(list(page)).not.toContainText("BakerLeipzig");
  expect(sent).toEqual([]);
});

for (const distance of [false, true]) {
  test(`Workday covers only reviewed offices with a ${distance ? "distance" : "city"}`, async ({
    page,
  }) => {
    const office = {
      ...ABROAD[1],
      name: "Example Works",
      schedule: { kind: "interval" as const, minutes: 1440 },
      kind: "workday" as const,
      other_countries: {},
      terms: {
        ...ABROAD[1].terms,
        site: "workday",
        name: "Workday",
        status: "risk" as const,
        note: "Workday’s terms restrict automated reading. The site may block Chai.",
      },
    };
    const area = {
      country: "DE",
      cities: ["Munich"],
      ...(distance ? { circles: [{ id: 2867714, km: 18 }] } : {}),
    };
    await fakeDirectory(page, {
      entries: [office],
      saved: { ...area, kinds: ["workday"], excluded_keys: [] },
    });
    if (distance)
      await page.route("**/api/v1/sources/directory/places", (route) =>
        route.fulfill({
          json: {
            ...area,
            centres: [
              {
                id: 2867714,
                km: 18,
                name: "Munich",
                state: "Bavaria",
                country: "Germany",
              },
            ],
          },
        }),
      );
    await openDirectory(page);
    if (isPhone(page) && !distance)
      await list(page)
        .getByRole("button", { name: "Show list", exact: true })
        .click();
    const line = list(page)
      .getByRole("row")
      .filter({ has: tick(page, office.name) });
    await expect(line).toBeVisible();
    await expect(line).toContainText(
      distance
        ? "Those clearly outside your distance are left out."
        : "Only jobs that name a city you chose",
    );
    await expect(line).not.toContainText("for all of Germany");
  });
}
