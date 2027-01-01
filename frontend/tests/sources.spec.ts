import type { Schema } from "../src/api/client";
import { hold } from "./ads";
import { test, expect, type Locator, type Page } from "./fixtures";
import { answerPlaces, FEW_PLACES, MANY_PLACES } from "./places";
import {
  call,
  fillStore,
  findings,
  fitsViewport,
  go,
  loseAnswerOf,
  settled,
  themes,
  useTheme,
} from "./session";

// The form of a source with its test. The list is in where.spec.ts. The
// browser-test server runs no collection worker, so a check stays queued until it is stopped,
// and what a test finds comes from a route: the tests never reach a job board.
// Each test starts from the seeded workspace (fixtures.ts).

const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
const slip = (page: Page) => page.locator(".ch-slip").last();
const form = (page: Page) => page.getByRole("dialog", { name: "Add a source" });

/** Open the form and choose what kind of source it adds. */
async function add(page: Page, kind: string) {
  await go(page, "sources");
  await page.getByRole("link", { name: "Add a source" }).first().click();
  await form(page).getByRole("radio", { name: kind }).check();
  await form(page).getByRole("button", { name: "Go on" }).click();
  return form(page);
}

/** Give the source a name of its own, among what narrows it down. */
async function nameIt(page: Page, name: string) {
  await form(page).getByText("Narrow it down").click();
  await form(page).getByLabel("Name of this source").fill(name);
}
const testIt = (page: Page) =>
  form(page).getByRole("button", { name: "Test it" }).click();

/**
 * The end of a wait of five minutes, also as the browser's own clock shows it. It would read
 * "tomorrow 00:01" across midnight, so the page's clock is fixed at 10:00 UTC, which keeps
 * the wait inside a day in any timezone.
 */
async function waitOf(page: Page) {
  await page.clock.setFixedTime(new Date("2026-06-15T10:00:00Z"));
  const until = "2026-06-15T10:05:00Z";
  const local = await page.evaluate(
    (value) =>
      new Date(value).toLocaleTimeString("en-GB", {
        hour: "2-digit",
        minute: "2-digit",
      }),
    until,
  );
  return { until, local };
}

async function sourceNamed(page: Page, name: string) {
  return (await call(page, "/sources?limit=500")).items.find(
    (item: { name: string }) => item.name === name,
  );
}

const PREVIEW = {
  kind: "sites",
  total: 12,
  preview_limit: 20,
  items: Array.from({ length: 12 }, (_, index) => ({
    title: `Synthetic data engineer ${index + 1}`,
    company: "Example Labs",
    location: "Zurich",
  })),
  diagnostics: [
    { provider: "indeed", message: "Indeed takes a little longer." },
  ],
};

test("add a search: the test shows the first ten jobs, then it is saved", async ({
  page,
}) => {
  const asked: unknown[] = [];
  await page.route("**/api/v1/sources/preview", (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill({ json: PREVIEW });
  });
  const name = unique("Synthetic search");
  await go(page, "sources");
  const before = (await call(page, "/sources?limit=1")).total;
  const dialog = await add(page, "Search job sites");
  // Going on asks for nothing yet and starts at the first field.
  await expect(dialog.getByLabel("Words", { exact: true })).toBeFocused();
  await expect(dialog.getByText("The words are missing.")).toBeHidden();
  // Indeed needs a country; the form says so before anything is asked.
  await dialog.getByLabel("Words", { exact: true }).fill("synthetic engineer");
  await testIt(page);
  await expect(dialog.getByText("Choose a country.")).toBeVisible();
  await expect(dialog.getByLabel("Country")).toBeFocused();
  expect(asked).toEqual([]);
  await dialog.getByLabel("Country").selectOption("switzerland");
  await dialog.getByLabel("Place").fill("Zurich");
  await nameIt(page, name);
  await dialog
    .getByLabel("The title must have one of these words")
    .fill("engineer, developer");
  await testIt(page);
  await expect(
    dialog.getByRole("heading", { name: "12 jobs found" }),
  ).toBeFocused();
  await expect(dialog).toContainText("These are the first 10.");
  await expect(dialog.getByRole("listitem")).toHaveCount(3 + 10);
  await expect(dialog).toContainText("Indeed takes a little longer.");
  expect(asked[0]).toMatchObject({
    kind: "sites",
    config: {
      query: "synthetic engineer",
      location: "Zurich",
      country: "switzerland",
      providers: ["linkedin", "indeed"],
    },
    filters: { titles: ["engineer", "developer"] },
  });
  // Nothing was saved by the test.
  expect((await call(page, "/sources?limit=1")).total).toBe(before);
  await fitsViewport(page);
  await dialog.getByRole("button", { name: "Save this search" }).click();
  await expect(slip(page)).toContainText(
    `Added ${name}. Chai looks there now.`,
  );
  await expect(dialog).toBeHidden();
  expect(await sourceNamed(page, name)).toMatchObject({
    kind: "sites",
    enabled: true,
    config: { query: "synthetic engineer", country: "switzerland" },
  });
  const line = page.getByRole("row").filter({ hasText: name });
  await expect(line).toContainText("“synthetic engineer”, Zurich");
  await expect(line).toContainText("LinkedIn and Indeed");
});

test("what was typed survives a closed form and can be begun again", async ({
  page,
}) => {
  const dialog = await add(page, "Search job sites");
  await dialog.getByLabel("Words", { exact: true }).fill("Pflegefachkraft");
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(dialog).toBeHidden();
  await page.reload();
  await page.getByRole("link", { name: "Add a source" }).first().click();
  await expect(
    dialog.getByRole("radio", { name: "Search job sites" }),
  ).toBeChecked();
  await dialog.getByRole("button", { name: "Go on" }).click();
  await expect(dialog.getByLabel("Words", { exact: true })).toHaveValue(
    "Pflegefachkraft",
  );
  await dialog.getByRole("button", { name: "Begin again" }).click();
  await expect(dialog.getByLabel("Words", { exact: true })).toHaveValue("");
});

test("after a lost answer a source is added once", async ({ page }) => {
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({ json: PREVIEW }),
  );
  const name = unique("Synthetic once");
  const dialog = await add(page, "Search job sites");
  await dialog.getByLabel("Words", { exact: true }).fill("synthetic once");
  await dialog.getByLabel("Country").selectOption("switzerland");
  await nameIt(page, name);
  await testIt(page);
  await loseAnswerOf(page, "**/api/v1/sources");
  const save = dialog.getByRole("button", { name: "Save this search" });
  await save.click();
  await expect(dialog.getByRole("alert")).toContainText("Chai did not answer");
  await save.click();
  await expect(slip(page)).toContainText(`Added ${name}.`);
  const { items } = await call(page, "/sources?limit=500");
  expect(
    items.filter((item: { name: string }) => item.name === name),
  ).toHaveLength(1);
});

test("a source that this browser cannot keep holds the form open", async ({
  page,
}) => {
  const dialog = await add(page, "Search job sites");
  await fillStore(page);
  await dialog.getByLabel("Words", { exact: true }).fill("Pflegefachkraft");
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "This browser has no room for your draft.",
  );
  await dialog.getByRole("button", { name: "Throw it away" }).click();
  await expect(dialog).toBeHidden();
});

test("add the HN Who is hiring thread: the test reads it, then it is followed", async ({
  page,
}) => {
  const asked: { kind?: string; details?: boolean }[] = [];
  await page.route("**/api/v1/sources/preview", (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill({
      json: {
        kind: "hnhiring",
        total: 2,
        listed: 2,
        preview_limit: 20,
        items: [
          {
            title: "Senior Backend Engineer",
            company: "Northwind Labs",
            location: "Berlin, Germany",
            posting: "Synthetic logistics software in Python.",
          },
          {
            title: "Data Scientist",
            company: "Example Robotics",
            location: "Remote",
            posting: "Model fleets of synthetic robots.",
          },
        ],
        diagnostics: [],
      },
    });
  });
  const name = unique("Synthetic HN");
  const dialog = await add(page, "Hacker News, once a month");
  await expect(dialog).toContainText("companies answer one thread there");
  await nameIt(page, name);
  await testIt(page);
  await expect(dialog).toContainText("2 jobs found");
  await expect(dialog).toContainText("Northwind Labs, Berlin, Germany");
  // One step: the thread carries every posting's text.
  expect(asked).toEqual([
    expect.objectContaining({ kind: "hnhiring", details: true }),
  ]);
  await fitsViewport(page);
  await dialog.getByRole("button", { name: "Follow this thread" }).click();
  await expect(slip(page)).toContainText(`Added ${name}`);
  expect(await sourceNamed(page, name)).toMatchObject({
    kind: "hnhiring",
    enabled: true,
    config: { max_results: 1000 },
  });
  await expect(page.getByRole("row").filter({ hasText: name })).toContainText(
    "Hacker News",
  );
});

test("the form says what each job site's terms allow", async ({ page }) => {
  const dialog = await add(page, "Search job sites");
  await expect(dialog).toContainText(
    "Chai never opens StepStone: their terms forbid it.",
  );
  await expect(dialog.getByRole("link", { name: "StepStone" })).toHaveAttribute(
    "href",
    /^https:\/\/www\.stepstone\.de\//,
  );
  // A new search asks LinkedIn and Indeed: both say what they risk.
  const linkedin = dialog.getByText(
    /LinkedIn's User Agreement forbids scraping/,
  );
  await expect(linkedin).toBeVisible();
  await expect(
    dialog.getByText(/do not allow programs to read its site/),
  ).toBeVisible();
  await dialog.getByRole("checkbox", { name: "LinkedIn" }).uncheck();
  await expect(linkedin).toBeHidden();
  const choice = dialog.getByRole("checkbox", { name: "Arbeitsagentur" });
  await expect(choice).not.toBeChecked();
  await choice.check();
  await expect(
    dialog.getByText(/Arbeitsagentur forbids automatic reading/),
  ).toContainText("block your internet address");
  await dialog.getByLabel("Indeed", { exact: true }).uncheck();
  await dialog.getByLabel("Place").fill("Munich");
  await dialog.getByLabel("Radius for Arbeitsagentur").selectOption("50");
  await dialog.getByLabel("Words", { exact: true }).fill("Baker");
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({ json: PREVIEW }),
  );
  const request = page.waitForRequest("**/api/v1/sources/preview");
  await testIt(page);
  expect((await request).postDataJSON().config).toMatchObject({
    providers: ["arbeitsagentur"],
    radius_km: 50,
  });
});

test("add Arbeitnow: the test reads its newest page, the row links back", async ({
  page,
}) => {
  const asked: { kind?: string; details?: boolean }[] = [];
  await page.route("**/api/v1/sources/preview", (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill({
      json: {
        kind: "arbeitnow",
        total: 1,
        listed: 1,
        preview_limit: 20,
        items: [
          {
            title: "Platform Engineer (m/w/d)",
            company: "Example GmbH",
            location: "Munich",
            posting: "Synthetic platform work in Python.",
          },
        ],
        diagnostics: [],
      },
    });
  });
  const name = unique("Synthetic Arbeitnow");
  const dialog = await add(page, "Arbeitnow");
  await expect(dialog).toContainText("Free for your own search");
  await nameIt(page, name);
  await testIt(page);
  await expect(dialog).toContainText("Example GmbH, Munich");
  // One step: the page carries every posting's text.
  expect(asked).toEqual([
    expect.objectContaining({ kind: "arbeitnow", details: true }),
  ]);
  await dialog.getByRole("button", { name: "Follow Arbeitnow" }).click();
  await expect(slip(page)).toContainText(`Added ${name}`);
  expect(await sourceNamed(page, name)).toMatchObject({
    kind: "arbeitnow",
    enabled: true,
    config: { max_pages: 2, visa_sponsorship: false },
  });
  await expect(
    page
      .getByRole("row")
      .filter({ hasText: name })
      .getByRole("link", { name: "Arbeitnow", exact: true }),
  ).toHaveAttribute("href", "https://www.arbeitnow.com");
});

test("the test lists the titles of a board first, then counts the texts it read", async ({
  page,
}) => {
  const held: (() => void)[] = [];
  const asked: { details?: boolean; only?: string[] }[] = [];
  const key = (index: number) => `greenhouse:syntheticlabs:${index}`;
  await page.route("**/api/v1/sources/preview", async (route) => {
    const body = route.request().postDataJSON();
    asked.push(body);
    if (body.only.length)
      await new Promise<void>((resolve) => held.push(resolve));
    return route.fulfill({
      json: {
        kind: "greenhouse",
        url: "https://boards.greenhouse.io/syntheticlabs",
        total: 3,
        listed: 254,
        preview_limit: 20,
        items: [1, 2, 3].map((index) => ({
          source_key: key(index),
          title: `Synthetic platform engineer ${index}`,
          company: "Syntheticlabs",
          posting: body.only?.includes(key(index))
            ? "Build reliable services."
            : "",
        })),
        diagnostics: [],
      },
    });
  });
  const dialog = await add(page, "Follow one company");
  await dialog
    .getByLabel("Their careers page")
    .fill("https://boards.greenhouse.io/syntheticlabs");
  await testIt(page);
  // The titles show as soon as the board's listing answers, then the count
  // of postings whose text arrived goes up one by one.
  await expect(dialog.getByText(/^Synthetic platform/)).toHaveCount(3);
  await expect(dialog).toContainText("254 jobs found");
  for (const fetched of [0, 1, 2]) {
    await expect(dialog).toContainText(
      `Chai reads their texts now, ${fetched} of 3 so far.`,
    );
    await expect.poll(() => held.length).toBe(1);
    held.shift()!();
  }
  await expect(dialog).not.toContainText("Chai reads their texts now");
  await expect(dialog).toContainText("These are the first 3.");
  expect(asked.map((body) => [body.details, body.only])).toEqual([
    [true, []],
    [true, [key(1)]],
    [true, [key(2)]],
    [true, [key(3)]],
  ]);
});

test("a refused search says why and when, and offers to follow a company", async ({
  page,
}) => {
  const { until, local } = await waitOf(page);
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({
      json: {
        kind: "sites",
        total: 0,
        preview_limit: 20,
        items: [],
        diagnostics: [
          {
            provider: "linkedin",
            state: "deferred",
            next_run_at: until,
            message:
              "LinkedIn refused this request from your network; chai waits until 10:05 UTC and tries again. Careers pages are not affected.",
          },
        ],
      },
    }),
  );
  const dialog = await add(page, "Search job sites");
  await dialog.getByLabel("Words", { exact: true }).fill("synthetic engineer");
  await dialog.getByLabel("Indeed", { exact: true }).uncheck();
  await testIt(page);
  await expect(dialog).toContainText("Chai could not look there now");
  await expect(dialog).toContainText(
    `Chai has to wait until ${local} before it asks LinkedIn again.`,
  );
  await expect(dialog).not.toContainText("UTC");
  await dialog
    .getByRole("button", { name: "Follow one company instead" })
    .click();
  await expect(dialog.getByLabel("Their careers page")).toBeFocused();
});

test("a company page names its job board from the address", async ({
  page,
}) => {
  const dialog = await add(page, "Follow one company");
  const address = dialog.getByLabel("Their careers page");
  await address.fill("https://example.softgarden.io/job/1/Cook");
  await expect(dialog).toContainText("Chai reads it through Softgarden.");
  await expect(
    dialog.getByRole("link", { name: "Their terms: Softgarden" }),
  ).toHaveAttribute("href", "https://softgarden.com/en/terms/");
  await address.fill("https://example.career.softgarden.de/jobs/1/Cook/");
  await expect(dialog).toContainText("Chai reads it through Softgarden.");
  await expect(dialog).toContainText("Good to know: Softgarden");
  await address.fill("https://boards.greenhouse.io/syntheticlabs");
  await expect(dialog).toContainText("Chai reads it through Greenhouse.");
  await address.fill("https://careers.example.test/jobs");
  await expect(dialog).toContainText("The page that lists their open jobs.");
  await address.fill("https://jobs.lever.co/syntheticlabs");
  await expect(dialog).toContainText("Chai reads it through Lever.");
  // Saved, the server finds the same board; unnamed, it is named after it. A
  // site that cannot be read today can be followed all the same.
  await page.route("**/api/v1/sources/preview", (route) => route.abort());
  await testIt(page);
  await expect(dialog).toContainText("Chai could not look there now");
  await dialog.getByRole("button", { name: "Follow this company" }).click();
  await expect(slip(page)).toContainText("Added Syntheticlabs");
  expect(await sourceNamed(page, "Syntheticlabs")).toMatchObject({
    kind: "lever",
    config: { board: "syntheticlabs" },
  });
  await expect(
    page.getByRole("row").filter({ hasText: "Syntheticlabs" }),
  ).toContainText("Lever");
});

test("a careers page that chai cannot read is not offered to follow", async ({
  page,
}) => {
  const why =
    "This page does not lead to one list of jobs that chai can read. Open their list in your browser and paste its address.";
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({
      status: 422,
      json: { error: { code: "unsupported_source", message: why } },
    }),
  );
  const dialog = await add(page, "Follow one company");
  const address = dialog.getByLabel("Their careers page");
  await address.fill("https://careers.example.test/jobs");
  await testIt(page);
  await expect(
    dialog.getByRole("heading", { name: "Chai could not find jobs there" }),
  ).toBeFocused();
  await expect(dialog.getByText(why)).toHaveCount(1);
  await expect(dialog).not.toContainText("tries again later");
  await expect(
    dialog.getByRole("button", { name: "Follow this company" }),
  ).toHaveCount(0);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  // One job can still be added; the address waits behind that sheet.
  const byHand = dialog.getByRole("button", { name: "Add one job" });
  await byHand.click();
  const job = page.getByRole("dialog", { name: "Add a job" });
  await expect(job).toBeVisible();
  await job.getByRole("button", { name: "Close" }).click();
  await expect(byHand).toBeFocused();
  await dialog.getByRole("button", { name: "Change the address" }).click();
  await expect(address).toBeFocused();
  await expect(address).toHaveValue("https://careers.example.test/jobs");
  await expect(dialog.getByText(why)).toHaveCount(0);
});

test("a company list that is too large gives the advice once", async ({
  page,
}) => {
  const message =
    "This job list is too large for chai, so add single jobs by hand.";
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({
      status: 422,
      json: { error: { code: "source_too_large", message } },
    }),
  );
  const dialog = await add(page, "Follow one company");
  await dialog
    .getByLabel("Their careers page")
    .fill("https://careers.example.test/jobs");
  await testIt(page);
  await expect(dialog).toContainText(`${message} Nothing is saved.`);
  await expect(dialog.getByText(/add single jobs by hand/i)).toHaveCount(1);
  await expect(
    dialog.getByRole("button", { name: "Add one job" }),
  ).toBeVisible();
});

test("the texts of a test come from the board, not from the careers page again", async ({
  page,
}) => {
  const asked: Record<string, unknown>[] = [];
  const url = "https://careers.example.test/jobs";
  const config = { board: "careers.example.test/", max_results: 100 };
  const item = { title: "Synthetic nurse", location: "Zurich" };
  await page.route("**/api/v1/sources/preview", (route) => {
    const body = route.request().postDataJSON();
    asked.push(body);
    const posting = body.only.length ? "Synthetic text" : "";
    return route.fulfill({
      json: {
        ...{ kind: "recruitee", url, config, total: 1, preview_limit: 20 },
        items: [{ ...item, source_key: "1", posting }],
        diagnostics: [],
      },
    });
  });
  const dialog = await add(page, "Follow one company");
  await dialog.getByLabel("Their careers page").fill(url);
  await testIt(page);
  await expect(dialog).toContainText("1 job found");
  await expect(dialog).toContainText("Too many that do not fit?");
  expect(asked).toMatchObject([
    { kind: "auto", url, only: [] },
    { kind: "recruitee", url, config, details: true, only: ["1"] },
  ]);
});

/** Test the page of the invented company with these places. */
async function testCompany(page: Page, byName = false) {
  const dialog = await add(page, "Follow one company");
  await dialog.getByLabel("Their careers page").fill(COMPANY);
  await testIt(page);
  if (byName)
    await dialog.getByRole("button", { name: "Choose by name" }).click();
  await expect(dialog.getByText("Where could you work?")).toBeVisible();
  return dialog;
}
const COMPANY = "https://boards.greenhouse.io/halcyon";
const headingOf = (dialog: Locator) =>
  dialog.getByRole("heading", { level: 2 });
const place = (dialog: Locator, name: string) =>
  dialog.getByRole("checkbox", { name });
/** The filters of each question about the places. */
const locationsOf = (asked: Schema<"SourceTest">[]) =>
  asked.map(({ filters }) => filters?.locations);

test("a person sees where a company has jobs and ticks where they could work", async ({
  page,
}) => {
  const asked = await answerPlaces(page, MANY_PLACES, {
    yours: ["München"],
    around: ["München"],
  });
  const dialog = await testCompany(page);
  // Their own place is ticked before they see anything.
  await expect(headingOf(dialog)).toHaveText("350 of 920 jobs fit");
  await expect(headingOf(dialog)).toBeFocused();
  await expect(dialog).toContainText(
    "Chai ticked München, because you look for work there. Nothing ticked means every place.",
  );
  await expect(place(dialog, "München and towns around it 350")).toBeChecked();
  await expect(dialog).toContainText("The first 10 of them:");
  expect(asked).toMatchObject([
    { kind: "auto", url: COMPANY, only: [] },
    {
      ...{ kind: "greenhouse", url: COMPANY, only: [] },
      config: { board: "halcyon" },
      filters: { locations: ["München"] },
    },
  ]);

  // Eight stand there. The keyboard goes through them as they are read.
  const ticks = dialog.getByRole("checkbox");
  await expect(ticks).toHaveCount(8);
  await place(dialog, "München").focus();
  await page.keyboard.press("Tab");
  const berlin = place(dialog, "Berlin 159");
  await expect(berlin).toBeFocused();
  await page.keyboard.press("Space");
  await expect(headingOf(dialog)).toHaveText("509 of 920 jobs fit");
  await expect(berlin).toBeFocused();
  await place(dialog, "München").uncheck();
  await expect(headingOf(dialog)).toHaveText("159 of 920 jobs fit");
  await expect(dialog.getByRole("listitem").nth(3)).toContainText("Berlin");
  // No tick moves a place.
  await expect(dialog.locator(".where-ticks > *").first()).toHaveText(
    "München and towns around it 350",
  );

  // The others are hidden behind their number, and come from A to Z.
  await dialog.getByRole("button", { name: "Show 35 more places" }).click();
  await expect(ticks).toHaveCount(43);
  await expect(place(dialog, "Aachen")).toBeFocused();
  await place(dialog, "Gilching").check();
  await berlin.uncheck();
  await expect(headingOf(dialog)).toHaveText("12 of 920 jobs fit");
  expect(await findings(page)).toEqual([]);
  await page.setViewportSize({ width: 360, height: 740 });
  await fitsViewport(page);

  // Back and forth: what they chose stays, and chai ticks nothing again.
  await dialog.getByRole("button", { name: "Back" }).click();
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText("12 of 920 jobs fit");
  await expect(dialog.locator(".where-ticks > *").first()).toHaveText(
    "Gilching 12",
  );
  await place(dialog, "Gilching").uncheck();
  await expect(headingOf(dialog)).toHaveText("920 jobs found");
  await dialog.getByRole("button", { name: "Back" }).click();
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText("920 jobs found");
  await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(0);

  await place(dialog, "München").check();
  await dialog.getByRole("button", { name: "Follow this company" }).click();
  await expect(slip(page)).toContainText("Added");
  const { filters } = (await call(page, "/sources?limit=500")).items.find(
    ({ url }: { url: string }) => url === COMPANY,
  );
  expect(filters.locations).toEqual(["München"]);
  await expect(page.getByRole("main")).toContainText(
    "Keeps ads in München and towns around it.",
  );
});

test("changing a place shows why its job could not be read", async ({
  page,
}) => {
  const message = "Chai could not read 1 ad on this list.";
  const url = "https://careers.example.org/";
  await page.route("**/api/v1/sources/preview", (route) => {
    const chosen = route.request().postDataJSON().filters.locations?.[0];
    return route.fulfill({
      json: {
        kind: "successfactors",
        url,
        config: { board: "careers.example.org/" },
        total: chosen ? 0 : 3,
        listed: chosen ? 0 : 4,
        on_list: 4,
        read: chosen ? 3 : 4,
        whole_list: !chosen,
        places: [
          { name: "Bonn", jobs: 3, chosen: null },
          { name: "Aachen", jobs: chosen ? 0 : 1, chosen: chosen ?? null },
        ],
        items: [],
        diagnostics: chosen
          ? [{ provider: "successfactors", skipped_ads: 1, message }]
          : [],
      },
    });
  });
  const dialog = await add(page, "Follow one company");
  await dialog.getByLabel("Their careers page").fill(url);
  await testIt(page);
  await dialog.getByRole("button", { name: "Choose by name" }).click();
  await place(dialog, "Aachen").check();
  await expect(dialog).toContainText(message);
  await place(dialog, "Aachen").uncheck();
  await expect(dialog).not.toContainText(message);
});

test("the last of several quick ticks counts", async ({ page }) => {
  const asked = await answerPlaces(page, FEW_PLACES);
  const dialog = await testCompany(page, true);
  await expect(headingOf(dialog)).toHaveText("31 jobs found");
  await expect(dialog).not.toContainText("Chai ticked");
  const slow = hold();
  let asking = false;
  await page.route(
    "**/api/v1/sources/preview",
    async (route) => {
      asking = true;
      await slow.held;
      await route.fallback();
    },
    { times: 1 },
  );
  await place(dialog, "München").check();
  await expect.poll(() => asking).toBe(true);
  // The old number stays while the new one is counted.
  await expect(headingOf(dialog)).toHaveText("31 jobs found");
  await place(dialog, "Berlin").check();
  await expect(headingOf(dialog)).toHaveText("25 of 31 jobs fit");
  slow.release();
  await expect
    .poll(() => locationsOf(asked))
    .toEqual([undefined, ["München", "Berlin"], ["München"]]);
  await expect(headingOf(dialog)).toHaveText("25 of 31 jobs fit");
  await expect(place(dialog, "Berlin")).toBeChecked();
});

test("an edited company keeps its places, in the words they were written in", async ({
  page,
}) => {
  await go(page, "sources");
  const { id, version } = await call(page, "/sources", "POST", {
    name: unique("Halcyon"),
    kind: "greenhouse",
    url: COMPANY,
    config: { board: "halcyon" },
    filters: { locations: ["Munich", "Gilching"] },
  });
  const asked = await answerPlaces(page, FEW_PLACES, { yours: ["Berlin"] });
  await page.goto("about:blank");
  await go(page, `sources/add?edit=${id}`);
  const dialog = page.getByRole("dialog", { name: "Edit a source" });
  await dialog.getByRole("button", { name: "Test it" }).click();
  await expect(headingOf(dialog)).toHaveText("14 of 31 jobs fit");
  // What was ticked stands first, also a place without a job today.
  await expect(dialog.locator(".where-ticks > *")).toHaveText([
    "München 14",
    "Gilching 0",
    "Berlin 11",
    "Remote, Germany 6",
  ]);
  await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(2);
  await expect(dialog).not.toContainText("Chai ticked");
  await place(dialog, "München").uncheck();
  await expect(headingOf(dialog)).toHaveText(
    "None of the 31 jobs is in this place",
  );
  await expect(dialog).toContainText(
    "You can still follow this company. Chai looks there again and keeps the ones that fit.",
  );
  await place(dialog, "Gilching").uncheck();
  await expect(headingOf(dialog)).toHaveText("31 jobs found");
  await expect(place(dialog, "Gilching 0")).toBeFocused();
  await place(dialog, "München").check();
  await expect(headingOf(dialog)).toHaveText("14 of 31 jobs fit");
  expect(locationsOf(asked)).toEqual([
    ["Munich", "Gilching"],
    ["Gilching"],
    [],
    ["Munich"],
  ]);
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(slip(page)).toContainText("Saved");
  expect(await call(page, `/sources/${id}`)).toMatchObject({
    version: version + 1,
    filters: { locations: ["Munich"] },
  });
});

test("of a list that is read in part, the page says so and a place can be added", async ({
  page,
}) => {
  await answerPlaces(
    page,
    { München: 14, Berlin: 4, "Remote, Germany": 2 },
    {
      yours: ["München", "Gilching"],
      ...{ on_list: 920, read: 20, whole_list: false },
    },
  );
  const dialog = await testCompany(page);
  await expect(headingOf(dialog)).toHaveText("14 of the first 20 jobs fit");
  await expect(dialog).toContainText(
    "Chai has read the first 20 of 920 ads for this list. Add a place that is missing.",
  );
  const field = dialog.getByLabel("Another place");
  await field.fill(" Gilching");
  await field.press("Enter");
  await expect(field).toHaveValue("");
  // Nobody knows how many jobs are there: no number, and never a 0.
  await expect(dialog.locator(".where-ticks > *").last()).toHaveText(
    "Gilching",
  );
  await expect(place(dialog, "Gilching")).toBeChecked();
  await expect(dialog).toContainText("Chai ticked München, because");
  // One of the list is ticked there.
  await field.fill("berlin");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(place(dialog, "Berlin 4")).toBeChecked();
  await expect(dialog.getByRole("checkbox")).toHaveCount(4);
  await expect(headingOf(dialog)).toHaveText("18 of the first 20 jobs fit");
});

test("places that chai cannot count are kept all the same", async ({
  page,
}) => {
  await answerPlaces(page, FEW_PLACES);
  const dialog = await testCompany(page, true);
  await dialog.getByRole("button", { name: "Add another place" }).click();
  const field = dialog.getByLabel("Another place");
  await expect(field).toBeFocused();
  await page.route(
    "**/api/v1/sources/preview",
    (route) => route.fulfill({ status: 500, json: {} }),
    { times: 1 },
  );
  await field.fill("Gilching");
  await field.press("Enter");
  await expect(dialog.getByRole("alert")).toHaveText(
    "Chai could not count the jobs. The ticks stay as they are.",
  );
  await expect(headingOf(dialog)).toHaveText("31 jobs found");
  await expect(place(dialog, "Gilching")).toBeChecked();
  await place(dialog, "Berlin").check();
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  await expect(headingOf(dialog)).toHaveText("11 of 31 jobs fit");
  await expect(place(dialog, "Gilching 0")).toBeChecked();
});

/** Let the next question of a test wait until it is released. */
async function slowTest(page: Page) {
  const slow = hold();
  await page.route(
    "**/api/v1/sources/preview",
    async (route) => {
      await slow.held;
      await route.fallback();
    },
    { times: 1 },
  );
  return slow;
}
/** What a saved company keeps ads for. */
const savedPlaces = async (page: Page) =>
  (await call(page, "/sources?limit=500")).items.find(
    ({ url }: { url: string }) => url === COMPANY,
  ).filters.locations;

test("a company is saved with the places that the page shows", async ({
  page,
}) => {
  await answerPlaces(page, FEW_PLACES, { yours: ["München"] });
  const dialog = await add(page, "Follow one company");
  await dialog.getByLabel("Their careers page").fill(COMPANY);
  const listing = await slowTest(page);
  await testIt(page);
  // Their places are not ticked yet, so there is nothing to follow.
  await expect(headingOf(dialog)).toHaveText("Looking there now");
  const follow = dialog.getByRole("button", { name: "Follow this company" });
  await expect(follow).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "Back" })).toBeEnabled();
  listing.release();
  await expect(place(dialog, "München")).toBeChecked();

  // Typed and not added is meant all the same.
  await dialog.getByRole("button", { name: "Add another place" }).click();
  await dialog.getByLabel("Another place").fill("Ulm");
  const saving = hold();
  await page.route("**/api/v1/sources", async (route) => {
    if (route.request().method() === "POST") await saving.held;
    await route.fallback();
  });
  await follow.click();
  await expect(dialog.getByRole("button", { name: "Saving" })).toBeVisible();
  await expect(place(dialog, "Berlin")).toBeDisabled();
  await expect(dialog.getByRole("button", { name: "Back" })).toBeDisabled();
  saving.release();
  await expect(slip(page)).toContainText("Added");
  expect(await savedPlaces(page)).toEqual(["München", "Ulm"]);
  await expect(page.getByRole("main")).toContainText(
    "Keeps ads in München and Ulm, and in towns around München.",
  );
});

test("two versions of a company are compared in sight, with the place that is typed", async ({
  page,
}) => {
  await go(page, "sources");
  const { id, version } = await call(page, "/sources", "POST", {
    name: unique("Halcyon"),
    kind: "greenhouse",
    url: COMPANY,
    config: { board: "halcyon" },
    filters: { locations: ["Ort 100"] },
  });
  const many = Array.from({ length: 60 }, (_, at) => [`Ort ${100 + at}`, 1]);
  await answerPlaces(page, Object.fromEntries(many));
  await page.goto("about:blank");
  await go(page, `sources/add?edit=${id}`);
  const dialog = page.getByRole("dialog", { name: "Edit a source" });
  await dialog.getByRole("button", { name: "Test it" }).click();
  await dialog.getByRole("button", { name: "Show 52 more places" }).click();
  await dialog.getByRole("button", { name: "Add another place" }).click();
  const field = dialog.getByLabel("Another place");
  await field.fill("Ulm".repeat(51));
  await field.press("Enter");
  await expect(dialog.getByRole("checkbox")).toHaveCount(60);
  await field.fill("Ulm");
  await call(page, `/sources/${id}`, "PATCH", {
    expected_version: version,
    filters: { locations: ["Ort 101"] },
  });
  await dialog.getByRole("button", { name: "Save" }).click();
  const both = dialog.getByRole("alert");
  await expect(both).toContainText("Places: Ort 100, Ulm");
  await expect(both).toContainText("Places: Ort 101");
  const mine = both.getByRole("button", { name: "Keep mine" });
  await expect(mine).toBeInViewport({ ratio: 1 });
  await expect(place(dialog, "Ort 102")).toBeDisabled();
  await mine.click();
  await expect(both).toHaveCount(0);
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(slip(page)).toContainText("Saved");
  expect((await call(page, `/sources/${id}`)).filters.locations).toEqual([
    "Ort 100",
    "Ulm",
  ]);
});

test("the person's own places are ticked also when chai cannot count them", async ({
  page,
}) => {
  await answerPlaces(page, FEW_PLACES, { yours: ["München"] });
  let asked = 0;
  await page.route("**/api/v1/sources/preview", (route) =>
    ++asked === 2 ? route.fulfill({ status: 500, json: {} }) : route.fallback(),
  );
  const dialog = await testCompany(page);
  await expect(headingOf(dialog)).toHaveText("31 jobs found");
  await expect(place(dialog, "München 14")).toBeChecked();
  await expect(dialog).toContainText("Chai ticked München, because");
  await expect(dialog.getByRole("alert")).toHaveText(
    "Chai could not count the jobs. The ticks stay as they are.",
  );
  // The jobs of the first answer are not all in München.
  await expect(dialog.locator(".ch-rows")).toHaveCount(0);
  await place(dialog, "Berlin").check();
  await expect(headingOf(dialog)).toHaveText("25 of 31 jobs fit");

  // The next test finds nothing. What would be kept is still said.
  await dialog.getByRole("button", { name: "Back" }).click();
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({
      status: 502,
      json: {
        error: { code: "source_format", message: "Chai could not read it." },
      },
    }),
  );
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText("Chai could not look there now");
  await expect(dialog).toContainText(
    "From this company, chai keeps only ads in München and Berlin.",
  );
  await dialog.getByRole("button", { name: "Follow this company" }).click();
  await expect(slip(page)).toContainText("Added");
  expect(await savedPlaces(page)).toEqual(["München", "Berlin"]);
});

test("the buttons at the lower edge cover no place with the focus", async ({
  page,
}) => {
  const many = Object.fromEntries(
    Array.from({ length: 60 }, (_, at) => [`Ort ${100 + at}`, 1]),
  );
  await answerPlaces(page, many);
  const dialog = await testCompany(page, true);
  await dialog.getByRole("button", { name: "Show 52 more places" }).click();
  await expect(dialog).toContainText(
    "These are the 60 places with the most jobs. You can add another one.",
  );
  const { width } = page.viewportSize()!;
  await page.setViewportSize({ width, height: 650 });
  const edge = dialog.locator(".foot.edge");
  await dialog.getByRole("checkbox").first().focus();
  for (let at = 0; at < 60; at++) {
    const box = page.locator(":focus");
    const [{ y, height }, foot] = await Promise.all([
      box.boundingBox().then((found) => found!),
      edge.boundingBox().then((found) => found!),
    ]);
    expect(y + height, await box.getAttribute("id")).toBeLessThanOrEqual(
      foot.y,
    );
    await page.keyboard.press("Tab");
  }
});

test("the job titles are put in only when the person asks for it", async ({
  page,
}) => {
  await go(page, "sources");
  const { sections } = await call(page, "/preferences");
  const { version } = sections.find(
    ({ section }: { section: string }) => section === "looking_for",
  );
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: version,
    items: [{ text: "Roles: Baker or confectioner" }],
  });
  await go(page, "sources/add?from=setup&kind=company");
  await form(page).getByText("Narrow it down").click();
  const titles = form(page).getByLabel(
    "The title must have one of these words",
  );
  await expect(titles).toHaveValue("");
  await form(page).getByRole("button", { name: "Use my job titles" }).click();
  await expect(titles).toHaveValue("Baker, confectioner");
  await expect(titles).toBeFocused();
});

test("a careers page that does not answer now can be tested again", async ({
  page,
}) => {
  const { until, local } = await waitOf(page);
  const answers = [
    {
      status: 422,
      code: "unreachable_url",
      message:
        "Chai could not find the site. Check the address and your internet connection.",
    },
    {
      status: 429,
      code: "provider_cooldown",
      message:
        "Manual URL / board detection asked chai to slow down; it waits until 10:05 UTC and tries again.",
      details: { provider: "manual", next_run_at: until },
      said: `Chai has to wait until ${local} before it asks this site again.`,
    },
    {
      status: 502,
      code: "source_unavailable",
      message: "The site could not be reached. Try again later.",
    },
    {
      status: 502,
      code: "source_http",
      message:
        "Chai could not get the page from the site (HTTP 503). Check the address or try again later.",
      details: { http_status: 503 },
    },
    {
      status: 409,
      code: "automation_paused",
      message:
        "Chai is paused. The owner can resume it to open job sites again.",
    },
  ];
  const left = [...answers];
  await page.route("**/api/v1/sources/preview", (route) => {
    const error = left.shift();
    return route.fulfill(
      error
        ? { status: error.status, json: { error } }
        : { json: { ...PREVIEW, kind: "recruitee", total: 1, items: [] } },
    );
  });
  const dialog = await add(page, "Follow one company");
  await dialog
    .getByLabel("Their careers page")
    .fill("https://careers.example.test/jobs");
  await testIt(page);
  const heading = dialog.getByRole("heading", { level: 2 });
  const again = dialog.getByRole("button", { name: "Test it again" });
  for (const { message, said = message } of answers) {
    await expect(dialog.getByText(said)).toBeVisible();
    await expect(heading).toHaveText("Chai could not look there now");
    await expect(heading).toBeFocused();
    await expect(dialog).toContainText(`${said} Nothing is saved.`);
    // Following it opens the page too, so it would fail the same way.
    await expect(
      dialog.getByRole("button", { name: "Follow this company" }),
    ).toHaveCount(0);
    await expect(
      dialog.getByRole("button", { name: "Change the address" }),
    ).toHaveCount(0);
    await fitsViewport(page);
    await again.click();
  }
  await expect(heading).toHaveText("1 job found");
  await expect(
    dialog.getByRole("button", { name: "Follow this company" }),
  ).toBeVisible();
});

test("a site that does not answer programs is not asked again and again", async ({
  page,
}) => {
  const silence = {
    status: 502,
    code: "source_unavailable",
    message: "The site could not be reached. Try again later.",
  };
  const http = (http_status: number) => ({
    status: 502,
    code: "source_http",
    message: `Chai could not get the page from the site (HTTP ${http_status}).`,
    details: { http_status },
  });
  let error: typeof silence = silence;
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({ status: error.status, json: { error } }),
  );
  const first = "https://careers.example.test/";
  const dialog = await add(page, "Follow one company");
  const address = dialog.getByLabel("Their careers page");
  const heading = dialog.getByRole("heading", { level: 2 });
  const again = dialog.getByRole("button", { name: "Test it again" });
  const change = dialog.getByRole("button", { name: "Change the address" });
  /** It says so and what helps, in place of a third try. */
  const shut = async (why: string) => {
    await expect(heading).toHaveText("This site does not answer chai");
    await expect(heading).toBeFocused();
    await expect(dialog.getByRole("alert")).toContainText(why);
    await expect(dialog).toContainText("Open their list of jobs in your");
    await expect(dialog).not.toContainText("Try again later");
    await expect(again).toHaveCount(0);
    await expect(dialog.locator(".foot").getByRole("button")).toHaveText([
      "Add one job",
      "Change the address",
    ]);
  };
  const open = async () => {
    await expect(heading).toHaveText("Chai could not look there now");
    await expect(change).toHaveCount(0);
    await expect(again).toBeVisible();
  };

  await address.fill(first);
  await testIt(page);
  await open();
  await again.click();
  await shut("Chai asked more than once.");
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);

  // The words of a second silence belong to one address.
  await change.click();
  await expect(address).toBeFocused();
  await expect(address).toHaveValue(first);
  await address.fill(`${first}jobs`);
  await testIt(page);
  await open();
  // An answer in between, though an error, is a sign of life.
  error = http(503);
  await again.click();
  await expect(dialog).toContainText("(HTTP 503)");
  await open();
  error = silence;
  await again.click();
  await expect(dialog).toContainText("could not be reached");
  await open();
  await again.click();
  await shut("Chai asked more than once.");

  // A refusal is clear the first time.
  for (const status of [401, 403, 999]) {
    error = http(status);
    await change.click();
    await address.fill(`https://careers.example.test/${status}`);
    await testIt(page);
    await shut("It does not let programs read this page.");
  }
});

test("the form of a source has no serious accessibility finding", async ({
  page,
}) => {
  // Axe runs on every state of each theme, which outlasts the default timeout.
  test.setTimeout(90000);
  await page.route("**/api/v1/sources/preview", (route) =>
    route.fulfill({ json: PREVIEW }),
  );
  const check = async () => expect(await findings(page)).toEqual([]);
  for (const theme of themes()) {
    await useTheme(page, theme);
    await page.goto("about:blank");
    await go(page, "sources/add");
    await settled(page);
    const dialog = form(page);
    await dialog.getByRole("radio", { name: "Search job sites" }).check();
    await check();
    await dialog.getByRole("button", { name: "Go on" }).click();
    await check();
    await dialog.getByLabel("Words", { exact: true }).fill("synthetic");
    await dialog.getByLabel("Country").selectOption("switzerland");
    await testIt(page);
    await expect(dialog.getByText("12 jobs found")).toBeVisible();
    await check();
  }
});

test("the first company test uses the saved distance and a changed distance needs another test", async ({
  page,
}) => {
  await inStuttgart(page);
  const matches = [
    "Stuttgart",
    "Stuttgart-Vaihingen",
    "Esslingen",
    "Stuttgart",
    "Stuttgart",
    "Stuttgart-Vaihingen",
    "Stuttgart",
    "Baden-Württemberg",
    "",
    "Aachen",
    "Berlin",
    "Bonn",
    "Dortmund",
    "Dresden",
  ].map((location, i) => ({
    title:
      [
        "Antenna engineer",
        "Backend engineer, ground segment",
        "Buyer, mechanical parts",
        "Data engineer, telemetry",
        "Electronics technician",
        "Integration engineer",
        "Payroll specialist",
      ][i] ?? "Engineer " + i,
    location,
    match:
      i < 7
        ? ("near" as const)
        : i < 9
          ? ("unclear" as const)
          : ("away" as const),
    lost: false,
  }));
  const asked = await answerPlaces(
    page,
    { Stuttgart: 7, Berlin: 5 },
    { place_matches: matches },
  );
  const dialog = await add(page, "Follow one company");
  await dialog.getByLabel("Their careers page").fill(COMPANY);
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText(
    "7 jobs within 30 km of Stuttgart",
  );
  expect(asked[0].filters?.circles).toEqual([{ id: 2825297, km: 30 }]);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await dialog.getByText("5 jobs are farther away").click();
  await expect(
    dialog.getByRole("listitem").filter({ hasText: "Dresden" }),
  ).toBeVisible();
  await dialog.getByText("2 jobs with unclear places").click();
  await expect(dialog.getByText("No place given")).toBeVisible();
  const km = dialog.getByLabel("Within (km)");
  await km.fill("201");
  const follow = dialog.getByRole("button", { name: "Follow this company" });
  await expect(follow).toHaveCount(0);
  await expect(
    dialog.getByRole("button", { name: "Test it again" }),
  ).toBeDisabled();
  await km.fill("40");
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText(
    "7 jobs within 40 km of Stuttgart",
  );
  await follow.click();
  await expect(slip(page)).toContainText("Added");
  await expect(page.getByRole("main")).toContainText(
    "Within 40 km of Stuttgart",
  );
});

test("replacing old places shows the lost jobs even if none are near", async ({
  page,
}) => {
  await go(page, "sources");
  const { id } = await call(page, "/sources", "POST", {
    name: unique("Halcyon"),
    kind: "greenhouse",
    url: COMPANY,
    config: { board: "halcyon" },
    filters: { locations: ["Berlin"] },
  });
  const asked = await answerPlaces(page, FEW_PLACES, {
    whole_list: false,
    read: 20,
    on_list: 53,
    place_matches: [
      { title: "Operator", location: "Berlin", match: "away", lost: true },
      { title: "Dispatcher", location: "", match: "unclear", lost: false },
    ],
  });
  await page.goto("about:blank");
  await go(page, `sources/add?edit=${id}`);
  const dialog = page.getByRole("dialog", { name: "Edit a source" });
  await dialog.getByRole("button", { name: "Test it" }).click();
  await expect(place(dialog, "Berlin")).toBeChecked();
  await dialog.getByRole("button", { name: "Choose by distance" }).click();
  await dialog.getByLabel("City", { exact: true }).fill("Paris");
  await dialog
    .getByRole("button", { name: "Paris, Île-de-France, France", exact: true })
    .click();
  await dialog.getByRole("button", { name: "Test it again" }).click();
  await expect(headingOf(dialog)).toHaveText("0 jobs within 30 km of Paris");
  await expect(dialog).toContainText(
    "Chai counted only the first 20 of 53 ads.",
  );
  await expect(dialog).toContainText("1 job would no longer match");
  await expect(dialog).toContainText("OperatorBerlin");
  await expect(dialog).toContainText("1 job with unclear places");
  expect(asked.at(-1)?.previous_filters?.locations).toEqual(["Berlin"]);
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(slip(page)).toContainText("Saved");
  expect(await savedPlaces(page)).toEqual([]);
});

test("the site keeps its market while chai checks the chosen distance", async ({
  page,
}) => {
  const dialog = await add(page, "Search job sites");
  await dialog.getByLabel("Words", { exact: true }).fill("Backend engineer");
  await dialog.getByRole("button", { name: "Choose by distance" }).click();
  const city = dialog.getByLabel("City", { exact: true });
  await city.fill("Amsterdam");
  await dialog
    .getByRole("button", {
      name: "Amsterdam, North Holland, Netherlands",
      exact: true,
    })
    .click();
  await expect(dialog.getByLabel("Country", { exact: true })).toHaveValue(
    "netherlands",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await dialog.getByLabel("Within (km)").fill("201");
  await testIt(page);
  await expect(
    dialog.getByText("Give a whole number from 0 to 200 km."),
  ).toBeVisible();
  await dialog.getByLabel("Within (km)").fill("17");
  await dialog.getByLabel("Country", { exact: true }).selectOption("germany");
  await dialog.getByLabel("Arbeitsagentur", { exact: true }).check();
  const requests: Schema<"SourceTest">[] = [];
  await page.route("**/api/v1/sources/preview", (r) => {
    requests.push(r.request().postDataJSON());
    return r.fulfill({
      json: {
        ...PREVIEW,
        read: 3,
        whole_list: false,
        place_matches: [
          {
            title: "Engineer",
            location: "Amsterdam",
            match: "near",
            lost: false,
          },
          { title: "Operator", location: "", match: "unclear", lost: false },
          { title: "Baker", location: "London", match: "away", lost: false },
        ],
      },
    });
  });
  await testIt(page);
  await expect(headingOf(dialog)).toHaveText("1 job within 17 km of Amsterdam");
  await expect(dialog).toContainText("1 job with unclear places");
  await expect(dialog).toContainText("1 job is farther away");
  expect(requests[0]).toMatchObject({
    filters: { circles: [{ id: 2759794, km: 17 }] },
    config: {
      query: "Backend engineer",
      country: "germany",
      location: "Amsterdam",
      radius_km: 17,
    },
  });
  await dialog.getByRole("button", { name: "Save this search" }).click();
  await expect(slip(page)).toContainText("Added");
  expect(await sourceNamed(page, "Backend engineer, Amsterdam")).toMatchObject({
    filters: { circles: [{ id: 2759794, km: 17 }] },
    config: { country: "germany", location: "Amsterdam", radius_km: 17 },
  });
});

for (const [what, answer] of [
  ["a job site makes chai wait", "deferred"],
  ["a job site fails", "error"],
  ["the whole test fails", "none"],
])
  test(`a search with a distance can be saved when ${what}`, async ({
    page,
  }) => {
    const { until } = await waitOf(page);
    await inStuttgart(page);
    await page.route("**/api/v1/sources/preview", (route) =>
      answer === "none"
        ? route.fulfill({ status: 503, json: { detail: "Not now" } })
        : route.fulfill({
            json: {
              ...PREVIEW,
              place_matches: [
                {
                  title: "Synthetic planner",
                  location: "Stuttgart",
                  match: "near",
                  lost: false,
                },
              ],
              diagnostics: [
                {
                  provider: "linkedin",
                  state: answer,
                  next_run_at: answer === "deferred" ? until : null,
                  message: "LinkedIn did not answer.",
                },
              ],
            },
          }),
    );
    const dialog = await add(page, "Search job sites");
    const words = unique("Synthetic planner");
    await dialog.getByLabel("Words", { exact: true }).fill(words);
    await testIt(page);
    await expect(dialog).toContainText(
      {
        deferred: "before it asks LinkedIn again",
        error: "LinkedIn did not answer.",
        none: "save it as it is and chai tries again later",
      }[answer]!,
    );
    await dialog.getByRole("button", { name: "Save this search" }).click();
    await expect(slip(page)).toContainText("Added");
    expect(await sourceNamed(page, `${words}, Stuttgart`)).toMatchObject({
      filters: { circles: [{ id: 2825297, km: 30 }] },
    });
  });

/** Start a fresh visit after choosing a distance in First steps. */
async function inStuttgart(page: Page) {
  await go(page, "sources");
  const { settings } = await call(page, "/preferences");
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    city: { id: 2825297, km: 30 },
  });
  await page.goto("about:blank");
}

for (const clear of [false, true])
  test(`a company can switch from the First steps city to names ${clear ? "after clearing it" : "directly"}`, async ({
    page,
  }) => {
    await inStuttgart(page);
    const asked = await answerPlaces(page, FEW_PLACES, { place_matches: [] });
    const dialog = await add(page, "Follow one company");
    await dialog.getByLabel("Their careers page").fill(COMPANY);
    await testIt(page);
    await expect(dialog.getByLabel("City", { exact: true })).toHaveValue(
      "Stuttgart",
    );
    if (clear) {
      await dialog.getByRole("button", { name: "Clear city" }).click();
      await testIt(page);
    }
    await dialog.getByRole("button", { name: "Choose by name" }).click();
    await place(dialog, "Berlin").check();
    await expect
      .poll(() => asked.at(-1)?.filters?.locations)
      .toEqual(["Berlin"]);
    expect(asked.at(-1)?.filters?.circles ?? []).toEqual([]);
    await dialog.getByRole("button", { name: "Add another place" }).click();
    await dialog.getByLabel("Another place").fill("Example town");
    await dialog.getByRole("button", { name: "Follow this company" }).click();
    await expect(slip(page)).toContainText("Added");
    expect(await savedPlaces(page)).toEqual(["Berlin", "Example town"]);
  });

test("a slow First steps answer still supplies the city to a new search", async ({
  page,
}) => {
  await inStuttgart(page);
  const slow = hold();
  await page.route("**/api/v1/preferences", async (route) => {
    await slow.held;
    await route.fallback();
  });
  await go(page, "sources");
  await page.getByRole("link", { name: "Add a source" }).first().click();
  const dialog = form(page);
  const search = dialog.getByRole("radio", { name: "Search job sites" });
  await expect(dialog.getByText("Opening the source.")).toBeVisible();
  slow.release();
  await search.check();
  await dialog.getByRole("button", { name: "Go on" }).click();
  await expect(dialog.getByLabel("City", { exact: true })).toHaveValue(
    "Stuttgart",
  );
  await expect(dialog.getByLabel("Within (km)")).toHaveValue("30");
});

for (const [id, label] of [
  ["eleman", "Eleman.net"],
  ["kariyer", "Kariyer.net"],
]) {
  test(`${label} shows the terms before testing a Turkish search`, async ({
    page,
  }) => {
    const dialog = await add(page, "Search job sites");
    const site = dialog.getByRole("checkbox", { name: label });
    await expect(site).toBeHidden();
    await dialog.getByLabel("Country").selectOption("türkiye");
    await expect(site).not.toBeChecked();
    await site.check();
    await expect(
      dialog.getByText(/The site may limit or block these checks/),
    ).toBeVisible();
    await dialog.getByLabel("Words", { exact: true }).fill("Teknisyen");
    await testIt(page);
    await expect(
      dialog.getByText(`Choose Türkiye and enter a city for ${label}.`),
    ).toBeVisible();
    await dialog.getByLabel("Place", { exact: true }).fill("İzmir");
    await page.route("**/api/v1/sources/preview", (route) =>
      route.fulfill({ json: PREVIEW }),
    );
    const request = page.waitForRequest("**/api/v1/sources/preview");
    await testIt(page);
    expect((await request).postDataJSON().config).toMatchObject({
      providers: ["linkedin", "indeed", id],
      location: "İzmir",
      country: "türkiye",
    });
  });
}
