import { dayText } from "../src/screens/jobs/summary";
import {
  ad,
  ads,
  answerOn,
  decisionsOf,
  goTimed,
  group,
  groups,
  hold,
  job,
  jobs,
  keptAt,
  loseAnswer,
  rule,
  search,
  sign,
  slip,
  sayWhy,
  titleOf,
  triageOf,
  unique,
} from "./ads";
import { test, expect, type Page } from "./fixtures";
import { showChecks } from "./matching";
import {
  answerAt,
  answersAgain,
  call,
  findings,
  fitsViewport,
  go,
  isPhone,
  judge,
  judgedJobs,
  localDay,
  oldLine,
  outdate,
  settled,
  stopAnswering,
  themes,
  useTheme,
  poll,
} from "./session";

// Jobs while something else happens: answers that come late or never,
// changes made in another window or by an agent, and sources that fail. A
// decision hits the job as the person saw it, or nothing. Each test starts
// from the seeded workspace (fixtures.ts).
test.beforeEach(async ({ page }) => {
  await go(page, "today");
});

const KEYBOARD = "The keyboard flow is the desktop's.";
const title = (page: Page) => page.getByRole("heading", { level: 1 });
const note = (page: Page) =>
  page.getByRole("complementary", { name: "What to make of it" });
const picked = (page: Page) =>
  page.getByRole("group", { name: "With what is picked" });
/** What an earlier decision says after a later one. */
const said = (page: Page, words: string) => page.getByText(words);
/** Jobs change their list in another window. */
const move = async (page: Page, action: string, some: { id: string }[]) => {
  for (const { id } of some) {
    const { version } = await call(page, `/jobs/${id}`);
    await call(page, "/jobs/bulk", "POST", {
      action,
      items: [{ id, expected_version: version }],
    });
  }
};
/** The decision on the opened job, at the side or at the thumb. */
const decide = (page: Page, name: string) =>
  page
    .getByRole("main")
    .getByRole("button", { name, exact: true })
    .filter({ visible: true });
const inHidden = (tag: string) => `${search(tag)}&verdict=hidden`;
const LONG =
  "Northwind Data builds forecasting tools for regional water networks. You will build and " +
  "run the pipelines that feed our demand forecasts, model sensor data in PostgreSQL and " +
  "work with analysts on data quality every week. We look for three years of data " +
  "engineering with Python and SQL, experience with a workflow scheduler and clear written " +
  "English.";

/* ------------------------------------------------- sources and the list */

test("advertising filters leave job titles, Pick and the posting visible", async ({
  page,
}) => {
  const name = "Bakery equipment technician";
  const posting = "Maintain the ovens and teach the team how to use them.";
  await job(page, name, { posting });
  await go(page, search(name));
  await page.evaluate(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(
      ".ad-title, .ad, .ads, #ads, .ad-text, .ad-name, [data-ad] { display: none !important }",
    );
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  });
  await expect(titleOf(page, name)).toBeVisible();
  await expect(ad(page, name).getByText("Pick", { exact: true })).toBeVisible();
  await titleOf(page, name).click();
  await expect(page.getByText(posting, { exact: true })).toBeVisible();
});

/** Open the new jobs with an answer about the sources the test can change. */
async function openWithSources(page: Page, hash: string) {
  const collection = await call(page, "/collection");
  Object.assign(collection, { source_count: 2, sources_failing: 0 });
  await page.route(/\/api\/v1\/collection(\?.*)?$/, (route) =>
    route.fulfill({ json: collection }),
  );
  await goTimed(page, hash);
  return collection;
}
/** The next question about the sources is refused. */
const refuseSources = (page: Page) =>
  page.route(
    "**/api/v1/collection",
    (route) =>
      route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
    { times: 1 },
  );
/** There is no new job. */
async function noNewJobs(page: Page) {
  const { counts } = await call(
    page,
    "/jobs?triage=new&limit=1&include_counts=true",
  );
  await page.route(
    (url) =>
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("triage") === "new",
    (route) => route.fulfill({ json: { items: [], total: 0, counts } }),
  );
}

test("an empty page never says that is all when the sources are not known", async ({
  page,
}) => {
  await noNewJobs(page);
  const collection = await openWithSources(page, "jobs");
  const all = sign(page, "That is all for today");
  const next = page.getByText(/Your sources are checked next/);
  collection.next_run_at = "2030-01-02T10:00:00Z";
  await poll(page);
  await expect(all).toBeVisible();
  await expect(next).toBeVisible();
  await expect(
    page.getByRole("main").getByRole("button", { name: "Add a job" }),
  ).toBeVisible();

  await refuseSources(page);
  await poll(page);
  await expect(sign(page, "No new jobs here")).toBeVisible();
  await expect(
    page.getByText("Chai could not read your sources, so there may be more."),
  ).toBeVisible();
  await expect(all).toBeHidden();
  await expect(next).toBeHidden();

  Object.assign(collection, { source_count: 0, next_run_at: null });
  await poll(page);
  await expect(page.getByText("You have no sources yet")).toBeVisible();
  await expect(page.getByRole("link", { name: "Add a source" })).toBeVisible();
});

test("an empty list says that hidden jobs are checked again, and not that they do not fit", async ({
  page,
}) => {
  const verdicts = { relevant: 0, unchecked: 0, hidden: 3, hidden_outdated: 3 };
  await page.route(
    (url) =>
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("triage") === "new",
    async (route) => {
      const { counts } = await (await route.fetch()).json();
      Object.assign(counts?.verdicts ?? {}, verdicts);
      await route.fulfill({ json: { items: [], total: 0, counts } });
    },
  );
  const checks = await showChecks(page, "judging", {
    again: { jobs: 3, now: 3, next_at: null, settling: false },
    resume_at: null,
  });
  await openWithSources(page, "jobs?verdict=relevant");
  await expect(
    page.getByText(
      "3 jobs have an answer from before a change. Claude checks them again, those worth a look first.",
    ),
  ).toBeVisible();
  await expect(sign(page, "No new jobs here")).toBeVisible();
  await expect(
    page.getByText(
      "3 jobs are hidden. 3 were checked before the ad, your search, your profile or chai changed.",
    ),
  ).toBeVisible();
  await expect(page.getByText("not fit what you look for")).toHaveCount(0);

  checks.again.jobs = verdicts.hidden_outdated = 0;
  await page.reload();
  await expect(sign(page, "That is all for today")).toBeVisible();
  await expect(
    page.getByText("3 jobs are hidden.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("from before a change")).toHaveCount(0);
});

test("without internet the page says so, and blames no source", async ({
  page,
}) => {
  await noNewJobs(page);
  const collection = await openWithSources(page, "jobs");
  await page.clock.setFixedTime(new Date("2026-11-13T10:00:00Z"));
  Object.assign(collection, {
    queued_tasks: 1,
    next_run_at: "2026-11-13T10:01:00Z",
    fetches: {
      queued: [
        {
          result: {
            attempt_history: [
              { reason: null },
              { reason: "network_unavailable" },
            ],
          },
        },
      ],
    },
  });
  await poll(page);
  await expect(sign(page, "Chai could not reach the internet")).toBeVisible();
  await expect(
    page.getByText("It tries again in a minute.").filter({ visible: true }),
  ).not.toHaveCount(0);
  await expect(page.getByText("could not be read")).toHaveCount(0);
  await expect(page.getByText("That is all for today")).toHaveCount(0);
});

test("the ads stay while a source fails, and what was picked stays picked", async ({
  page,
}) => {
  const name = unique("Bakery assistant");
  await job(page, name);
  const collection = await openWithSources(page, search(name));
  await expect(ads(page)).toHaveCount(1);
  await job(page, `${name} arrival`);
  collection.sources_failing = 1;
  await poll(page);
  // Beside the ads, or in the row above them.
  const failed = page
    .getByText(/^1 source could not be read\.$|^Sources, 1 not read$/)
    .filter({ visible: true });
  await expect(failed).toBeVisible();
  const arrivals = page.getByRole("status").filter({ hasText: "1 new job" });
  await expect(arrivals).toBeVisible();
  await expect(ads(page)).toHaveCount(1);

  await titleOf(page, name).focus();
  await page.keyboard.press("x");
  await expect(picked(page)).toContainText("1 picked");
  await refuseSources(page);
  await poll(page);
  await expect(picked(page)).toBeVisible();
  await expect(titleOf(page, name)).toBeVisible();
  await expect(arrivals).toBeVisible();
  await arrivals.getByRole("button", { name: "Show them" }).click();
  await expect(ads(page)).toHaveCount(2);
});

test("only the list of the group that is shown is asked for", async ({
  page,
}) => {
  await judgedJobs(page, unique("Asked"));
  const asked = new Set<string>();
  page.on("request", (request) => {
    const { pathname, searchParams: query } = new URL(request.url());
    // The counts and the frame ask for one row.
    if (pathname === "/api/v1/jobs" && query.get("limit") !== "1")
      asked.add(`${query.get("verdict")} ${query.get("sort")}`);
  });
  await page.goto("about:blank");
  await go(page, "jobs");
  await expect(ads(page)).toHaveCount(2);
  expect([...asked]).toEqual(["relevant best"]);
});

test("a search without a hit in this group leads to the group that has one", async ({
  page,
}) => {
  const tag = unique("Hidden only");
  const [made, other] = await jobs(page, tag, 2);
  await rule(page, [made.id, other.id], "no_fit");
  await go(page, search(tag));
  await expect(sign(page, "Nothing worth a look matches")).toBeVisible();
  await expect(sign(page, "No ad matches")).toHaveCount(0);
  await page.getByRole("button", { name: "Look at the 2 hidden" }).click();
  await expect(group(page, "Hidden")).toHaveAttribute("aria-selected", "true");
  await expect(ads(page)).toHaveCount(2);
  // Nothing has these words: then all ads are the way back.
  await go(page, search("no job has this title"));
  await expect(sign(page, "No ad matches")).toBeVisible();
  await page.getByRole("button", { name: "Show all again" }).click();
  await expect(page).not.toHaveURL(/q=/);
});

test("when the last verdict leaves, the new jobs are one list again", async ({
  page,
}) => {
  const [fits, ...others] = await jobs(page, unique("Last verdict"), 3);
  await rule(page, [fits.id], "fits");
  await go(page, "jobs");
  await expect(group(page, "Worth a look")).toBeVisible();
  await ad(page, fits.title).getByRole("button", { name: "Put aside" }).click();
  await expect(groups(page)).toHaveCount(0);
  for (const other of others) await expect(ad(page, other.title)).toBeVisible();
});

test("the opened group brings its own counts, and nothing asks for them twice", async ({
  page,
}) => {
  await judgedJobs(page);
  await go(page, "jobs");
  await settled(page);
  const asked: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (
      url.pathname === "/api/v1/jobs" &&
      url.searchParams.get("limit") === "1" &&
      url.searchParams.get("include_counts") === "true"
    )
      asked.push(request.url());
  });
  await page.evaluate(() =>
    window.dispatchEvent(new Event("visibilitychange")),
  );
  await settled(page);
  // One is the frame's, for the number beside Jobs.
  expect(asked.length).toBeLessThanOrEqual(1);
});

/* -------------------------------------------------------- picked and aside */

test("shift and the keys pick a row of ads, and Undo brings all of them back", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Row");
  const made = await jobs(page, tag, 4);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(4);
  await page.keyboard.press("j");
  await expect(titleOf(page, made[0].title)).toBeFocused();
  await page.keyboard.press("j");
  await expect(titleOf(page, made[1].title)).toBeFocused();
  await page.keyboard.press("k");
  await expect(titleOf(page, made[0].title)).toBeFocused();
  await page.keyboard.press("x");
  await page.keyboard.press("Shift+J");
  await page.keyboard.press("Shift+J");
  await expect(picked(page)).toContainText("3 picked");
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText("Put aside 3 jobs.");
  await expect(ads(page)).toHaveCount(1);
  for (const item of made.slice(0, 3))
    await expect.poll(() => triageOf(page, item.id)).toBe("dismissed");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(ads(page)).toHaveCount(4);
  for (const item of made.slice(0, 3))
    await expect.poll(() => triageOf(page, item.id)).toBe("new");
});

test("what an agent put aside has its group, and several are taken back at once", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Agent batch");
  const agent = await call(page, "/tokens", "POST", {
    name: unique("Triage agent"),
    kind: "agent",
  });
  const made = await jobs(page, tag, 3);
  await call(
    page,
    "/jobs/triage",
    "POST",
    {
      items: made.map((item) => ({
        job_id: item.id,
        to: "dismissed",
        reason: "Outside of what you look for.",
      })),
    },
    agent.token,
  );
  await go(page, `jobs?section=dismissed&q=${encodeURIComponent(tag)}`);
  const rows = page.locator("[data-job]");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText(`By ${agent.name}, today`);
  await expect(rows.first()).toContainText("Outside of what you look for.");
  // One goes back by its key, the others as picked.
  await page.keyboard.press("r");
  await expect(slip(page)).toContainText("Taken back");
  await expect(rows).toHaveCount(2);
  // Its Undo says who has put it aside from here on.
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText("is put aside again, now by you.");
  await expect(rows).toHaveCount(3);
  await expect(rows.filter({ hasText: "By you, today" })).toHaveCount(1);
  await page.keyboard.press("r");
  await expect(slip(page)).toContainText("Taken back");
  await expect(rows).toHaveCount(2);
  await page
    .getByRole("tablist", { name: "Put aside" })
    .getByRole("tab", { name: "By AI" })
    .click();
  await expect(page).toHaveURL(/dismissed_by=agent/);
  await expect(rows).toHaveCount(2);
  await rows.first().getByRole("link").focus();
  await page.keyboard.press("x");
  await page.keyboard.press("Shift+J");
  await picked(page).getByRole("button", { name: "Take back" }).click();
  await expect(rows).toHaveCount(0);
  for (const item of made)
    await expect.poll(() => triageOf(page, item.id)).toBe("new");
  await call(page, `/tokens/${agent.id}`, "DELETE");
});

test("picked ads that leave stay picked, and are never replaced by another ad", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Picked");
  await judgedJobs(page);
  const [first, second, third] = await jobs(page, tag, 3);
  await goTimed(page, `${search(tag)}&verdict=unchecked`);
  await expect(ads(page)).toHaveCount(3);
  await page.keyboard.press("j");
  await page.keyboard.press("x");
  await page.keyboard.press("j");
  await page.keyboard.press("x");
  await page.keyboard.press("j");
  await expect(picked(page)).toContainText("2 picked");
  await rule(page, [first.id, second.id], "maybe");
  await poll(page);
  await expect(ads(page).getByText("Now in Worth a look")).toHaveCount(2);
  await expect(ads(page)).toHaveCount(3);
  await expect(picked(page)).toContainText("2 picked");
  // They are not what was picked any more, and d does not fall back to the
  // third ad.
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText("Nothing was done");
  for (const item of [first, second, third])
    expect(await triageOf(page, item.id)).toBe("new");
});

test("a picked ad that gets another verdict is not decided on", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Verdict since");
  const [made] = await jobs(page, tag, 1);
  await rule(page, [made.id], "no_fit");
  await goTimed(page, `${search(tag)}&verdict=all`);
  await expect(ads(page)).toHaveCount(1);
  await page.keyboard.press("x");
  await expect(picked(page)).toContainText("1 picked");
  await rule(page, [made.id], "fits");
  await poll(page);
  await expect(ads(page)).toContainText("Fits");
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText("Nothing was done");
  expect(await triageOf(page, made.id)).toBe("new");
});

test("picks stay when the groups go away by themselves", async ({ page }) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Regrouped");
  const [first, second, judged] = await jobs(page, tag, 3);
  await rule(page, [judged.id], "fits");
  await goTimed(page, `${search(tag)}&verdict=unchecked`);
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("x");
  await page.keyboard.press("j");
  await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    items: [{ id: judged.id, expected_version: judged.version }],
  });
  await poll(page);
  await expect(groups(page)).toHaveCount(0);
  await expect(picked(page)).toContainText("1 picked");
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${first.title}.`);
  await expect.poll(() => triageOf(page, first.id)).toBe("dismissed");
  expect(await triageOf(page, second.id)).toBe("new");
});

/* ------------------------------------------- the session and the service */

test("jobs without a verdict say what holds the check, and promise nothing", async ({
  page,
}) => {
  const made = await judgedJobs(page, unique("Held"));
  const checks = await showChecks(page, "pending_login");
  await page.reload();
  await go(page, "jobs?verdict=unchecked");
  const main = page.getByRole("main");
  await expect(main).toContainText(
    "Claude does not check new jobs now. It is signed out.",
  );
  await expect(main).not.toContainText("Claude checks up to");
  await titleOf(page, made.bakery.title).click();
  await expect(note(page)).toContainText("It is signed out. You decide.");
  await note(page).getByRole("link", { name: "See how to sign in" }).click();
  await expect(page).toHaveURL(/#settings\?section=preparation/);
  // Once it checks, it says in which order and no place in it.
  checks.state = "judging";
  await page.reload();
  await go(page, `jobs?verdict=unchecked&job=${made.bakery.id}`);
  await expect(note(page)).toContainText(
    "Chai uses your job titles and profile to choose which new ads to check first.",
  );
  await expect(note(page)).not.toContainText("in line");
});

test("an ad too old for the automatic check does not promise one", async ({
  page,
}) => {
  const tag = unique("Publication");
  const posted = (age: number) => ({
    metadata: { date_posted: localDay(-age) },
  });
  const recent = await job(page, `${tag} recent`, posted(10));
  const old = await job(page, `${tag} old`, posted(20));
  // The groups are there once one job has a verdict.
  await rule(page, [(await job(page, `${tag} judged`)).id], "fits");
  await showChecks(page, "judging");
  await page.reload();
  await go(page, "jobs?verdict=unchecked");
  await expect(page.getByRole("main")).toContainText(
    "Claude checks up to 150 a day, unless you let it go on.",
  );
  await go(page, search(old.title) + "&verdict=unchecked");
  const main = page.getByRole("main");
  await expect(
    main.getByText(/^1 ad over 14\sdays old stays unchecked\./),
  ).toBeVisible();
  await expect(main).not.toContainText(
    /All fresh ads|waiting for a first check|Check it now/,
  );
  await go(page, "jobs?verdict=unchecked");
  const TOO_OLD = "Older than 14 days, not checked by itself";
  await expect(ad(page, old.title)).toContainText(TOO_OLD);
  await expect(ad(page, recent.title)).not.toContainText(TOO_OLD);
  // In small print it stands once, above all of them.
  await jobs(page, unique("Small print"), 20);
  await page.reload();
  await expect(page.locator(".lines")).toContainText(old.title);
  await expect(page.getByRole("main")).toContainText(
    "1 ad over 14 days old stays unchecked.",
  );
  await expect(page.getByText(TOO_OLD)).toHaveCount(0);
  await go(page, `jobs?verdict=unchecked&job=${old.id}`);
  await expect(note(page)).toContainText(
    "This ad is older than 14 days, so AI does not check it by itself.",
  );
  await go(page, `jobs?verdict=unchecked&job=${recent.id}`);
  await expect(note(page)).toContainText(
    "Chai uses your job titles and profile to choose which new ads to check first.",
  );
});

test("after a new sign-in in another window this one decides on", async ({
  page,
}) => {
  const [made] = await jobs(page, unique("Two windows"), 2);
  await go(page, search(made.title));
  await expect(ads(page)).toHaveCount(1);
  // The other window: the browser has another session from here on.
  await page.evaluate(async () => {
    const answer = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: "synthetic-browser-password" }),
    });
    if (!answer.ok) throw Error(await answer.text());
  });
  const sent = decisionsOf(page);
  await ad(page, made.title).getByRole("button", { name: "Circle it" }).click();
  await expect(slip(page)).toContainText(`Circled ${made.title}.`);
  expect(sent).toHaveLength(2);
  expect(await triageOf(page, made.id)).toBe("shortlisted");
});

test("when chai stops, what was read stays, with the line that says from when", async ({
  page,
}) => {
  const tag = unique("Stopped");
  const [made] = await jobs(page, tag, 2);
  await goTimed(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  // These ads say nothing about pay, and a card does not claim that either.
  await expect(ads(page).first()).not.toContainText(/pay/i);
  const old = page.getByRole("status").filter({
    hasText: /^Chai does not answer\. This is from (yesterday, )?\d\d:\d\d\./,
  });
  await expect(old).toHaveCount(0);
  await page.route("**/api/v1/**", (route) => route.abort());
  await poll(page);
  await expect(old).toBeVisible();
  await expect(ads(page)).toHaveCount(2);
  await expect(ads(page).first()).toContainText(made.title);
  await page.unroute("**/api/v1/**");
  await old.getByRole("button", { name: "Try again" }).click();
  await expect(old).toHaveCount(0);
  await expect(ads(page)).toHaveCount(2);
});

test("the line over an opened job goes by itself too", async ({ page }) => {
  const [made] = await jobs(page, unique("Opened"), 1);
  await goTimed(page, `jobs?verdict=all&job=${made.id}`);
  await expect(note(page)).toBeVisible();
  await stopAnswering(page);
  await expect(oldLine(page)).toHaveCount(1);
  await answersAgain(page);
});

test("without a page of ads the keys decide nothing", async ({ page }) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Unseen");
  await jobs(page, tag, 2);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("j");
  await page.route("**/api/v1/jobs?**", (route) => route.abort());
  await page.evaluate((hash) => (location.hash = hash), `jobs?q=other`);
  await expect(page.getByText("Could not load your jobs")).toBeVisible();
  const sent = decisionsOf(page);
  await page.keyboard.press("s");
  await page.keyboard.press("d");
  await settled(page);
  expect(sent).toEqual([]);
});

/* ------------------------------------------------------------- the dates */

/** Show a job as one its source no longer lists. */
const unlist = (page: Page, id: string) =>
  page.route(
    (url) => ["/api/v1/jobs", `/api/v1/jobs/${id}`].includes(url.pathname),
    async (route) => {
      const response = await route.fetch();
      const body = await response.json();
      for (const item of body.items ?? [body])
        if (item.id === id) item.signals.no_longer_listed = true;
      await route.fulfill({ response, json: body });
    },
  );

test("an ad that is no longer listed says its age, not when it closes", async ({
  page,
}) => {
  const name = unique("Gone");
  const made = await job(page, name, {
    metadata: { application_deadline: localDay(2) },
  });
  await unlist(page, made.id);
  await go(page, search(name));
  await expect(ad(page, name)).toContainText(
    `Found on ${dayText(localDay(0))}. No date given`,
  );
  await expect(ad(page, name)).toContainText("No longer listed");
  await expect(ad(page, name)).not.toContainText("Closes");
  await page.unrouteAll({ behavior: "wait" });
});

test("a date that passed closes an ad only once its source dropped it", async ({
  page,
}) => {
  const name = unique("Dated");
  const made = await job(page, name, {
    metadata: { application_deadline: "2020-12-19" },
  });
  await goTimed(page, search(name));
  await expect(ad(page, name)).toContainText(
    `Found on ${dayText(localDay(0))}. No date given`,
  );
  await titleOf(page, name).click();
  await expect(note(page)).toContainText("The date passed on 19 December 2020");
  await unlist(page, made.id);
  await poll(page);
  await expect(note(page)).toContainText("Closed on 19 December 2020");
  await page.unrouteAll({ behavior: "wait" });
});

/* ------------------------------------------------ a verdict and its proof */

test("a verdict made before a change says so, on the job and in its group", async ({
  page,
}) => {
  const made = await judgedJobs(page);
  const address = `jobs?verdict=hidden&job=${made.warehouse.id}`;
  await go(page, address);
  await expect(note(page)).toContainText("Checked by Claude laptop, just now.");
  await expect(note(page)).toContainText("Doesn’t fit what you look for");
  if (!isPhone(page)) {
    const beside = page.locator(".beside");
    await expect(beside).toContainText("Checked by Claude laptop.");
    await expect(beside.locator("[aria-current]")).toContainText(
      "The work is at night",
    );
  }
  await outdate(page);
  await page.goto("about:blank");
  await go(page, address);
  const short = "Doesn’t fit, checked before a change";
  await expect(note(page).getByText(short, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("article").getByText("Checked before a change."),
  ).toBeVisible({ visible: isPhone(page) });
  if (!isPhone(page))
    await expect(page.locator(".cols.job [aria-current]")).toContainText(short);
  await expect(note(page)).toContainText(
    "before the ad, your search, your profile or chai changed",
  );
  // The line says when they are checked again, and without that how many they are.
  const checks = await showChecks(page, "judging", {
    again: { jobs: 2, now: 2, next_at: null, settling: false },
    resume_at: null,
  });
  await page.goto("about:blank");
  await go(page, "jobs?verdict=hidden");
  const again = page.getByText("2 jobs have an answer from before a change.");
  const old = page.getByText(
    "2 were checked before the ad, your search, your profile or chai changed.",
  );
  await expect(again).toBeVisible();
  await expect(old).toHaveCount(0);
  checks.again.jobs = 0;
  await page.reload();
  await expect(old).toBeVisible();
  await expect(again).toHaveCount(0);

  // One that the person kept has the old answer too.
  await call(page, `/jobs/${made.warehouse.id}/keep`, "POST", { kept: true });
  await go(page, "jobs");
  const kept = page.locator("[data-job]").filter({ hasText: "Kept by you" });
  await expect(kept).toContainText("Checked before a change.");
});

test("an opened job and its history follow a verdict made elsewhere", async ({
  page,
}) => {
  const [made] = await jobs(page, unique("Followed"), 1);
  await rule(page, [made.id], "maybe");
  await goTimed(page, `jobs?verdict=all&job=${made.id}`);
  await expect(note(page)).toContainText("Maybe");
  await page.getByText("History", { exact: true }).click();
  const history = page.getByRole("list", { name: "History" });
  await expect(history).toContainText("Checked: maybe");
  await rule(page, [made.id], "no_fit");
  await poll(page);
  await expect(note(page)).toContainText("Doesn\u2019t fit what you look for");
  await expect(decide(page, "Keep it")).toBeVisible();
  await expect(history).toContainText("Checked: doesn't fit");
});

test("a changed job that cannot be read again says so, without old proof", async ({
  page,
}) => {
  const [made] = await jobs(page, unique("Behind"), 1);
  await rule(page, [made.id], "maybe");
  await goTimed(page, `jobs?verdict=all&job=${made.id}`);
  const quotes = page.locator(".job-text .q");
  await expect(quotes).toHaveCount(1);
  const one = `**/api/v1/jobs/${made.id}`;
  await page.route(one, (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
  );
  // `rule` reads the job itself.
  await judge(page, [
    {
      job: { id: made.id, content_version: 1 },
      verdict: "no_fit",
      reason: "The office is in Zurich.",
      quotes: ["a small team in Zurich"],
      against: "Night shifts",
    },
  ]);
  await poll(page);
  const failed = page.getByText("could not be read again");
  await expect(failed).toBeVisible();
  await expect(note(page)).toContainText("Doesn\u2019t fit what you look for");
  await expect(quotes).toHaveCount(0);
  await expect(decide(page, "Keep it")).toBeVisible();
  await page.unroute(one);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(failed).toHaveCount(0);
  await expect(quotes).toHaveCount(1);
  await expect(note(page)).toContainText("Night shifts");
});

test("a hidden job that is taken back is kept, and its history says so", async ({
  page,
}) => {
  const { agency } = await judgedJobs(page);
  const agent = await call(page, "/tokens", "POST", {
    name: "Claude laptop",
    kind: "agent",
  });
  await call(
    page,
    "/jobs/triage",
    "POST",
    { items: [{ job_id: agency.id, to: "dismissed", reason: "An agency." }] },
    agent.token,
  );
  await go(page, `jobs?section=dismissed&job=${agency.id}`);
  await decide(page, "Take back").click();
  await expect(slip(page)).toContainText("Taken back");
  await go(page, "jobs");
  await expect(group(page, "Worth a look")).toHaveText(/3/);
  await go(page, `jobs?job=${agency.id}`);
  await expect(note(page)).toContainText("Kept by you");
  await page.getByText("History", { exact: true }).click();
  const history = page.getByRole("list", { name: "History" });
  for (const event of [
    "Checked: doesn't fit",
    "Put aside",
    "Taken back",
    "Kept by you",
  ])
    await expect(history).toContainText(event);
});

test("hostile words of a job stay plain words that fit its page", async ({
  page,
}) => {
  const long = "Nachtschicht".repeat(15);
  const script =
    "<img src=x onerror=alert(1)><a href='//example.org'>Apply</a>";
  const arabic = "مرحبا بكم في الفريق الجديد";
  const made = await job(page, unique("Hostile"), {
    posting: `${script} ${long}. ${arabic}. Apply today.`,
  });
  await judge(page, [
    {
      job: made,
      verdict: "no_fit",
      reason: `\u202eمرحبا <b>${long}</b> night${"\u0301".repeat(40)}`,
      quotes: [script, long, arabic],
      against: "Night shifts",
    },
  ]);
  await go(page, `jobs?verdict=hidden&job=${made.id}`);
  await expect(note(page).locator("q")).toHaveText(["Night shifts", script]);
  await expect((await answerOn(page)).locator(".point bdi")).toHaveText([
    script,
    // The line of the person that the first point names.
    "Night shifts",
    long,
    arabic,
  ]);
  await expect(page.locator(".job-text")).toContainText(script);
  await expect(
    page.locator(".job-text, .ch-note").locator("a, b, img:not([alt=''])"),
  ).toHaveCount(0);
  // A letter keeps four of its marks: a stack does not reach the lines above.
  await expect(page.getByText(/night\u0301{4}$/).first()).toBeAttached();
  const { width } = page.viewportSize()!;
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(width);
});

test("Street and Jobs show three lines of a long reason and the job shows it all", async ({
  page,
}) => {
  const made = await job(page, "Library systems engineer", {
    posting:
      "Maintain the catalog and help librarians plan software updates. One Saturday a month.",
  });
  const reason =
    "You have kept a library catalog running through two software upgrades and helped librarians test the new search before each release. " +
    "The library needs that experience and offers the hours you want, but it asks for one Saturday a month, so check whether you can take a weekday off after each Saturday shift.";
  await judge(page, [{ job: made, verdict: "maybe", reason }]);
  await page.goto("about:blank");
  for (const route of ["today", "jobs"]) {
    await go(page, route);
    const preview = page.getByText(reason, { exact: true });
    await expect(preview).toBeVisible();
    const lines = await preview.evaluate(
      (el) => el.clientHeight / parseFloat(getComputedStyle(el).lineHeight),
    );
    expect(lines).toBeCloseTo(3, 1);
  }
  await titleOf(page, made.title).click();
  const full = page.locator(
    ".reason:visible, .only-phone > .ch-verdict:visible",
  );
  await expect(full).toContainText(reason);
  expect(await full.evaluate((el) => el.scrollHeight <= el.clientHeight)).toBe(
    true,
  );
});

test("the opinion says what they ask and what the person has for it", async ({
  page,
}) => {
  const made = await job(page, unique("Points"), {
    posting:
      "You plan appointments. Three years at a front desk, and French for our patients.",
  });
  await judge(page, [
    {
      job: made,
      verdict: "maybe",
      reason: "Your work, but you have two of the three years.",
      quotes: [
        "You plan appointments",
        "Three years at a front desk",
        "French for our patients",
      ],
      match: [
        { person: "yes", note: "Three years at a dentist" },
        { person: "partly", note: "Two years at a practice" },
        { person: "unknown" },
      ],
    },
  ]);
  await go(page, `jobs?job=${made.id}`);
  const points = note(page).locator(".point");
  await expect(points).toHaveText([
    /^Three years at a front desk\s*You have a part of it: Two years at a practice$/,
    /^French for our patients\s*Not known$/,
    /^You plan appointments\s*You have it: Three years at a dentist$/,
  ]);
  // The same words are not said twice.
  await expect(note(page)).toContainText("They ask");
  await expect(note(page)).not.toContainText("The ad says");
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
});

test("an ad judged elsewhere keeps its place and says where it is, until a decision", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Moving");
  await judgedJobs(page);
  const made = await jobs(page, tag, 5);
  await goTimed(page, `${search(tag)}&verdict=unchecked`);
  await expect(ads(page)).toHaveCount(5);
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await expect(titleOf(page, made[1].title)).toBeFocused();
  await rule(page, [made[1].id], "maybe");
  await poll(page);
  await expect(ads(page).nth(1)).toContainText("Now in Worth a look");
  await expect(ads(page)).toHaveCount(5);
  await expect(titleOf(page, made[1].title)).toBeFocused();
  await page.keyboard.press("j");
  await expect(titleOf(page, made[2].title)).toBeFocused();
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${made[2].title}.`);
  await expect(titleOf(page, made[3].title)).toBeFocused();
  await expect(ads(page)).toHaveCount(3);
  await expect(group(page, "Not checked")).toHaveText(/3/);
  await expect(group(page, "Worth a look")).toHaveText(/1/);
  expect(await triageOf(page, made[1].id)).toBe("new");
  // Undo brings the ad back to its place.
  await page.keyboard.press("z");
  await expect(ads(page)).toHaveCount(4);
  await expect(ads(page).nth(1)).toContainText(made[2].title);
});

test("a job says where it is while another leaves and one read of it fails", async ({
  page,
}) => {
  const tag = unique("Unread");
  const made = await jobs(page, tag, 3);
  await goTimed(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await move(page, "shortlisted", [made[0]]);
  await poll(page);
  await expect(ads(page).nth(0)).toContainText("Circled");
  let failed = 0;
  await page.route(
    `**/api/v1/jobs/${made[0].id}`,
    (route) => {
      failed += 1;
      return route.fulfill({ status: 500, json: {} });
    },
    { times: 1 },
  );
  await move(page, "dismissed", [made[1]]);
  await poll(page);
  await expect(ads(page).nth(1)).toContainText("Put aside. By ");
  await expect(ads(page).nth(0)).toContainText("Circled");
  // Coming back to the window reads both again.
  await page.evaluate(() => dispatchEvent(new Event("visibilitychange")));
  await expect.poll(() => failed).toBe(1);
  await expect(ads(page).nth(1)).toContainText("Put aside. By ");
  await expect(ads(page).nth(0)).toContainText("Circled");
});

test("ads decided on or deleted in another window say so where they are", async ({
  page,
}) => {
  const tag = unique("Elsewhere");
  const made = await jobs(page, tag, 4);
  await goTimed(page, search(tag));
  await expect(ads(page)).toHaveCount(4);
  await move(page, "shortlisted", [made[0]]);
  await move(page, "dismissed", [made[1]]);
  await move(page, "forget", [made[2]]);
  await poll(page);
  await expect(ads(page).nth(0)).toContainText("Circled");
  await expect(ads(page).nth(1)).toContainText("Put aside. By ");
  await expect(ads(page).nth(2)).toContainText("No longer here");
  await expect(ads(page)).toHaveCount(4);
  const circle = page
    .locator(".job-cards")
    .getByRole("button", { name: "Circle it" });
  await expect(circle).toHaveCount(1);
  // The next decision clears what only kept its place.
  await circle.click();
  await expect(slip(page)).toContainText(`Circled ${made[3].title}.`);
  await expect(sign(page, "No ad matches")).toBeVisible();
});

test("what is put aside elsewhere waits, and the rows stay where they are", async ({
  page,
}) => {
  const tag = unique("Aside");
  const made = await jobs(page, tag, 4);
  await move(page, "dismissed", made.slice(0, 3));
  await goTimed(page, `${search(tag)}&section=dismissed`);
  const rows = page.getByRole("table").locator("[data-job]");
  await expect(rows).toHaveCount(3);
  const names = await rows.getByRole("link").allTextContents();
  await move(
    page,
    "new",
    made.filter(({ title }) => title === names[1]),
  );
  await move(page, "dismissed", [made[3]]);
  await poll(page);
  const bar = page.getByRole("status").filter({ hasText: "put aside" });
  await expect(bar).toContainText("1 more job was put aside");
  await expect(rows.nth(1)).toContainText("Taken back");
  expect(await rows.getByRole("link").allTextContents()).toEqual(names);
  await bar.getByRole("button", { name: "Show them" }).click();
  await expect(rows.first()).toContainText(made[3].title);
  await expect(rows).toHaveCount(3);
});

/* ------------------------------------------- answers that come late or never */

test("Keep both without an answer leaves the Undo of a later decision", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Both");
  await job(page, `${tag} Data Engineer`, { posting: LONG });
  const second = await job(page, `${tag} Data Engineer`, {
    posting: LONG,
    url: `https://jobs.example.test/both/${Date.now()}`,
  });
  const { held, release } = hold();
  await page.route("**/distinct", async (route) => {
    await held;
    await route.abort();
  });
  await go(page, `${search(tag)}&job=${second.id}`);
  await page.getByRole("button", { name: "Keep both" }).click();
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText("Put aside");
  release();
  await expect(
    said(page, "Check the list to see whether both are kept."),
  ).toBeVisible();
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText("is new again.");
  expect(await triageOf(page, second.id)).toBe("new");
});

test("a Keep without an answer claims nothing, and z leaves a newer Keep alone", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Unknown");
  const [made] = await jobs(page, tag, 1);
  await rule(page, [made.id], "no_fit");
  await go(page, inHidden(tag));
  await settled(page);
  // Before the page reads the job again, another window keeps it anew.
  const path = `/jobs/${made.id}/keep`;
  let newer: string | null = "";
  await loseAnswer(page, async () => {
    await call(page, path, "POST", {
      kept: false,
      expected_kept_at: await keptAt(page, made.id),
    });
    await call(page, path, "POST", { kept: true });
    newer = await keptAt(page, made.id);
  });
  await ad(page, made.title).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText(
    `Chai did not answer. Check the list to see whether ${made.title} was kept.`,
  );
  await expect(slip(page).getByRole("button", { name: "Undo" })).toHaveCount(0);
  // The list says what was saved.
  await expect(ads(page)).toContainText("Now in Worth a look");
  const sent = decisionsOf(page);
  await page.keyboard.press("z");
  await settled(page);
  expect(sent).toEqual([]);
  expect(await keptAt(page, made.id)).toBe(newer);
});

test("an answer that is lost late keeps the Undo of the decision after it", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("After it");
  const [first, second] = await jobs(page, tag, 2);
  const { held, release } = hold();
  await loseAnswer(page, () => held);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("d");
  await expect(ads(page)).toHaveCount(1);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
  release();
  await expect(
    said(page, `Check the list to see whether ${first.title} was put aside.`),
  ).toBeVisible();
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(slip(page)).toContainText(`${second.title} is new again.`);
});

test("a lost Undo, reason or deletion is said to be unknown", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Lost");
  const [made, other] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(2);
  const unknown = (what: string) =>
    expect(slip(page)).toContainText(
      `Chai did not answer. Check the list to see whether ${what}.`,
    );
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${made.title}.`);
  await sayWhy(page);
  await loseAnswer(page);
  await slip(page).getByLabel("Why?").fill("Far");
  await page.keyboard.press("Enter");
  await unknown("your reason was saved");
  await slip(page).getByRole("button", { name: "Close" }).click();

  await titleOf(page, other.title).focus();
  await page.keyboard.press("s");
  await expect(slip(page)).toContainText(`Circled ${other.title}.`);
  await loseAnswer(page);
  await page.keyboard.press("z");
  await unknown(`${other.title} was changed back`);
  // It was changed back, and the list says so.
  await expect(ads(page)).toHaveCount(1);
  await expect(ads(page)).toContainText(other.title);

  await titleOf(page, other.title).focus();
  await page.keyboard.press("x");
  await loseAnswer(page);
  await picked(page).getByRole("button", { name: /^More/ }).click();
  await page.getByRole("menuitem", { name: "Forget for good" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Forget it for good" })
    .click();
  await unknown(`${other.title} was forgotten`);
  await expect(ads(page)).toContainText("No longer here");
});

test("a decision refused late moves nothing and keeps the newer Undo", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Refused late");
  const [first, second, third] = await jobs(page, tag, 3);
  const { held, release } = hold();
  await page.route("**/api/v1/jobs/bulk", async (route) => {
    if (route.request().postDataJSON().items[0].id === first.id) await held;
    await route.continue();
  });
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await page.keyboard.press("d");
  await expect(titleOf(page, second.title)).toBeFocused();
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
  await call(page, `/jobs/${first.id}`, "PATCH", {
    expected_version: first.version,
    location: "Basel",
  });
  release();
  await expect(
    said(
      page,
      `${first.title} was not put aside, because of a change somewhere else.`,
    ),
  ).toBeVisible();
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
  await expect(ad(page, first.title)).toBeVisible();
  await expect(titleOf(page, third.title)).toBeFocused();
  await page.keyboard.press("d");
  await expect.poll(() => triageOf(page, third.id)).toBe("dismissed");
  expect(await triageOf(page, first.id)).toBe("new");
});

/* --------------------------------------------------------------- the Undo */

test("Undo leaves what was decided since alone", async ({ page }) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Since");
  const [made] = await jobs(page, tag, 1);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(1);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText("Put aside");
  const { version } = await call(page, `/jobs/${made.id}`);
  await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    items: [{ id: made.id, expected_version: version }],
    reason: "Too far away",
  });
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText("changed somewhere else");
  const now = await call(page, `/jobs/${made.id}`);
  expect([now.triage, now.dismissal.reason]).toEqual([
    "dismissed",
    "Too far away",
  ]);
});

test("the Undo of an older Keep leaves a newer one alone", async ({ page }) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Twice");
  const [made] = await jobs(page, tag, 1);
  await rule(page, [made.id], "no_fit");
  await go(page, inHidden(tag));
  // Enter on the button of an ad is that button, not the ad.
  await ad(page, made.title)
    .getByRole("button", { name: "Keep it" })
    .press("Enter");
  await expect(slip(page)).toContainText(`Kept ${made.title}.`);
  const path = `/jobs/${made.id}/keep`;
  await call(page, path, "POST", {
    kept: false,
    expected_kept_at: await keptAt(page, made.id),
  });
  await call(page, path, "POST", { kept: true });
  const newer = await keptAt(page, made.id);
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText("changed somewhere else");
  expect(await keptAt(page, made.id)).toBe(newer);
});

test("z before a refused Keep is answered never says it was undone", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Refused");
  const [made] = await jobs(page, tag, 1);
  await rule(page, [made.id], "no_fit");
  await go(page, inHidden(tag));
  const { held, release } = hold();
  await page.route("**/keep", async (route) => {
    await held;
    await route.fulfill({
      status: 409,
      json: { error: { code: "conflict", message: "Changed." } },
    });
  });
  await ad(page, made.title).getByRole("button", { name: "Keep it" }).click();
  await page.keyboard.press("z");
  release();
  await expect(said(page, `${made.title} was not kept`)).toBeVisible();
  await expect(page.getByText("is hidden again")).toHaveCount(0);
  await expect(ad(page, made.title)).toBeVisible();
});

/** Hold every request that takes a job back until it is let go by its id. */
async function holdUndo(page: Page) {
  const waiting = new Map<string, () => void>();
  await page.route("**/api/v1/jobs/bulk", async (route) => {
    const { action, items } = route.request().postDataJSON();
    if (action === "new")
      await new Promise<void>((resolve) => waiting.set(items[0].id, resolve));
    await route.continue();
  });
  return async (id: string) => {
    await expect.poll(() => waiting.has(id)).toBe(true);
    waiting.get(id)!();
    await expect.poll(() => triageOf(page, id)).toBe("new");
  };
}

test("a slow Undo never takes the place from the next ad", async ({ page }) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Slow undo");
  const [first, second, third] = await jobs(page, tag, 3);
  const release = await holdUndo(page);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${first.title}.`);
  await expect(titleOf(page, second.title)).toBeFocused();
  await page.keyboard.press("z");
  await page.keyboard.press("j");
  await expect(titleOf(page, third.title)).toBeFocused();
  await release(first.id);
  await expect(ad(page, first.title)).toBeVisible();
  await settled(page);
  await expect(titleOf(page, third.title)).toBeFocused();
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${third.title}.`);
  expect(await triageOf(page, first.id)).toBe("new");
});

test("two quick z undo two decisions, and only the later one moves the place", async ({
  page,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Two undos");
  const [first, second, third] = await jobs(page, tag, 3);
  const release = await holdUndo(page);
  await go(page, search(tag));
  await expect(ads(page)).toHaveCount(3);
  await page.keyboard.press("d");
  await expect(titleOf(page, second.title)).toBeFocused();
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${second.title}.`);
  await expect(titleOf(page, third.title)).toBeFocused();
  await page.keyboard.press("z");
  await page.keyboard.press("z");
  await release(first.id);
  await expect(slip(page)).toContainText(`${first.title} is new again.`);
  await expect(titleOf(page, first.title)).toBeFocused();
  await release(second.id);
  await expect(ads(page)).toHaveCount(3);
  await settled(page);
  await expect(titleOf(page, first.title)).toBeFocused();
  await expect(slip(page)).toContainText(first.title);
});

/** Open the ads as somebody who reaches chai over the internet. */
async function openFarAway(page: Page, hash: string) {
  await answerAt(page, "http://chai.example.test");
  await page.goto(`http://chai.example.test/#${hash}`);
}
const OFFLINE = "You are offline. Nothing was changed.";

test("Undo waits for the connection, and stays the next one to undo", async ({
  page,
  context,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Offline undo");
  const [first, second] = await jobs(page, tag, 2);
  await rule(page, [first.id, second.id], "no_fit");
  await openFarAway(page, inHidden(tag));
  await expect(ads(page)).toHaveCount(2);
  await page.keyboard.press("d");
  await expect(slip(page)).toContainText(`Put aside ${first.title}.`);
  await ad(page, second.title).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText(`Kept ${second.title}.`);
  await settled(page);
  await context.setOffline(true);
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText(OFFLINE);
  await context.setOffline(false);
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText(`${second.title} is hidden again.`);
  expect(await keptAt(page, second.id)).toBeNull();
  expect(await triageOf(page, first.id)).toBe("dismissed");
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("an Undo that waited is not sent once there is no connection", async ({
  page,
  context,
}) => {
  test.skip(isPhone(page), KEYBOARD);
  const tag = unique("Waited");
  const [made] = await jobs(page, tag, 1);
  await openFarAway(page, search(tag));
  await expect(ads(page)).toHaveCount(1);
  const { held, release } = hold();
  await page.route(
    "**/api/v1/jobs/bulk",
    async (route) => {
      await held;
      await route.fallback();
    },
    { times: 1 },
  );
  await page.keyboard.press("d");
  await page.keyboard.press("z");
  await context.setOffline(true);
  const sent = decisionsOf(page);
  release();
  await expect(slip(page)).toContainText(OFFLINE);
  await context.setOffline(false);
  await settled(page);
  expect(sent).toEqual([]);
  await page.keyboard.press("z");
  await expect(slip(page)).toContainText(`${made.title} is new again.`);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("offline an opened job is not kept, and picked ads are not forgotten", async ({
  page,
  context,
}) => {
  const tag = unique("Offline");
  const [made, other] = await jobs(page, tag, 2);
  await rule(page, [made.id], "no_fit");
  await openFarAway(page, `${inHidden(tag)}&job=${made.id}`);
  await expect(title(page)).toHaveText(made.title);
  await settled(page);
  const sent = decisionsOf(page);
  await context.setOffline(true);
  await expect(decide(page, "Keep it")).toBeDisabled();
  await context.setOffline(false);
  await expect(decide(page, "Keep it")).toBeEnabled();
  await settled(page);
  expect(sent).toEqual([]);
  expect(await keptAt(page, made.id)).toBeNull();
  await page.getByRole("button", { name: "Back to the jobs" }).click();
  await group(page, "Not checked").click();
  await titleOf(page, other.title).focus();
  await page.keyboard.press("x");
  await context.setOffline(true);
  // The line moves a scrolled page, and a menu closes when the page moves.
  await expect(
    page.getByText("You are offline.", { exact: true }),
  ).toBeVisible();
  await picked(page).getByRole("button", { name: /^More/ }).click();
  await expect(
    page.getByRole("menuitem", { name: "Forget for good" }),
  ).toHaveAttribute("aria-disabled", "true");
  await context.setOffline(false);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("a swipe does what it said when it began, or nothing", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A desktop has no swipe.");
  const tag = unique("Swiped");
  const [made] = await jobs(page, tag, 1);
  await rule(page, [made.id], "no_fit");
  await goTimed(page, `${search(tag)}&verdict=all`);
  const target = ad(page, made.title);
  const { x, y } = (await target.boundingBox())!;
  /** One touch of a swipe to the right. */
  const touch = (type: string, dx: number) =>
    target.dispatchEvent(type, {
      pointerType: "touch",
      isPrimary: true,
      clientX: x + 30 + dx,
      clientY: y + 20,
    });
  await touch("pointerdown", 0);
  await touch("pointermove", 120);
  await touch("pointermove", 240);
  await expect(target).toHaveAttribute("data-pull", "Keep it");
  // It is kept in another window: the same swipe would now circle it.
  await call(page, `/jobs/${made.id}/keep`, "POST", { kept: true });
  await poll(page);
  await expect(target).toContainText("Kept by you");
  await touch("pointerup", 240);
  await expect(slip(page)).toContainText("Nothing was done");
  expect(await triageOf(page, made.id)).toBe("new");
});

/* ------------------------------------------------------------ reachability */

for (const theme of ["light", "dark"] as const)
  test(`the filters, a slip, what is picked and the empty pages have no serious accessibility finding (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    test.setTimeout(90_000);
    await useTheme(page, theme);
    await page.reload();
    const tag = unique("Reached");
    const made = await jobs(page, tag, 3);
    await go(page, search(tag));
    await expect(ads(page)).toHaveCount(3);
    await page.getByRole("button", { name: "Filter", exact: true }).click();
    await settled(page);
    expect(await findings(page), "the filters").toEqual([]);
    if (isPhone(page))
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "Show 3 jobs" })
        .click();
    await ad(page, made[0].title)
      .getByRole("button", { name: "Put aside" })
      .click();
    await sayWhy(page);
    await expect(slip(page).getByLabel("Why?")).toBeVisible();
    expect(await findings(page), "the slip").toEqual([]);
    await titleOf(page, made[1].title).focus();
    await page.keyboard.press("x");
    await expect(picked(page)).toBeVisible();
    expect(await findings(page), "what is picked").toEqual([]);
    await rule(page, [made[1].id], "no_fit");
    for (const hash of [
      search(tag) + " nothing",
      "jobs?verdict=relevant",
      "jobs?section=dismissed&q=nothing",
    ]) {
      await page.goto("about:blank");
      await go(page, hash);
      await settled(page);
      expect(await findings(page), hash).toEqual([]);
    }
  });
