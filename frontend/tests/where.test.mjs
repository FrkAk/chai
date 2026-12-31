import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of the source files; these modules have no React.
const words = await import("../src/screens/sources/words.ts");
const model = await import("../src/screens/sources/model.ts");
const waiting = await import("../src/screens/sources/waiting.ts");
const form = await import("../src/screens/sources/form.ts");
const { ApiError } = await import("../src/api/client.ts");

/** A number keeps its word on its line: the space between them does not break. */
const plain = (said) => said.replaceAll("\u00a0", " ");

const NOW = new Date(2026, 11, 22, 18, 5);
const ago = (hours) =>
  new Date(NOW.getTime() - hours * 3_600_000).toISOString();
const source = (overrides = {}) => ({
  id: "S-1",
  name: "Backend roles",
  kind: "sites",
  url: "",
  enabled: true,
  managed: false,
  automatic_collection: true,
  config: {},
  counts: {},
  schedule: { kind: "interval", minutes: 360 },
  ...overrides,
});
const checked = (run = {}) => ({
  last_outcome: run.state ?? "succeeded",
  last_run: {
    id: "R-1",
    state: "succeeded",
    finished_at: ago(2),
    counts: { received: 24, created: 4 },
    ...run,
  },
});
const BLOCKED = "Public LinkedIn access is blocked (HTTP 403). Retry later.";
const line = (overrides, gate) =>
  plain(words.standing(source(overrides), gate, NOW).line);
const is = (overrides, gate) => words.standing(source(overrides), gate, NOW).is;

test("a partial Map visit names the lost search in the row and history", () => {
  const error = "The career-ops Map is paused until tomorrow.";
  const visit = checked({
    partial: true,
    tasks: [{ provider: "career_ops", error }],
  });
  assert.ok(line({ kind: "career_ops", ...visit }).includes(error));
  assert.ok(words.checkWords(visit.last_run).includes(error));
  assert.equal(
    words.overview([source({ kind: "career_ops", ...visit })]),
    "Your source was partly read.",
  );
});

test("a moment is said in whole words, and a coming one with its day", () => {
  assert.equal(waiting.longAgo(ago(1), NOW), "1 hour ago");
  assert.equal(waiting.longAgo(ago(2), NOW), "2 hours ago");
  assert.equal(waiting.longAgo(ago(0.25), NOW), "15 minutes ago");
  assert.equal(waiting.longAgo(ago(24), NOW), "yesterday");
  assert.equal(waiting.longAgo(ago(72), NOW), "3 days ago");
  assert.equal(waiting.longAgo(NOW, NOW), "just now");
  assert.equal(
    waiting.atTime(new Date(2026, 11, 22, 21, 8).toISOString(), NOW),
    "at 21:08",
  );
  assert.equal(
    waiting.atTime(new Date(2026, 11, 23, 3, 30).toISOString(), NOW),
    "tomorrow at 03:30",
  );
  assert.equal(
    waiting.atTime(new Date(2026, 11, 28, 3, 30).toISOString(), NOW),
    "on 28 Dec at 03:30",
  );
  assert.equal(waiting.atTime("", NOW), "soon");
});

test("how often is said in the largest whole unit", () => {
  assert.deepEqual([45, 60, 360, 1440, 2880].map(words.everyWords), [
    "45 minutes",
    "1 hour",
    "6 hours",
    "24 hours",
    "2 days",
  ]);
  const often = (schedule) => words.scheduleWords(source({ schedule }));
  assert.equal(often({ kind: "interval", minutes: 60 }), "every hour");
  assert.equal(often({ kind: "interval", minutes: 360 }), "every 6 hours");
  assert.equal(
    often({ kind: "daily", times: ["07:00", "19:00"] }),
    "every day at 07:00 and 19:00",
  );
});

test("what a source looks into has no empty parts", () => {
  const into = (overrides) => words.lookedInto(source(overrides), {});
  const config = {
    query: "backend engineer",
    location: "Amsterdam",
    providers: ["linkedin", "indeed"],
  };
  assert.equal(
    into({ config }),
    "“backend engineer”, Amsterdam, LinkedIn and Indeed",
  );
  assert.equal(into({ config: { country: "uk" } }), "United Kingdom");
  assert.equal(
    into({ kind: "rss", url: "https://www.example.org/jobs.rss" }),
    "A feed, example.org",
  );
  assert.equal(into({ kind: "greenhouse" }), "One company, Greenhouse");
});

test("counts say what the jobs became, without zeros", () => {
  assert.equal(
    words.soFar({ found: 27, shortlisted: 6, applied: 4, replied: 1 }),
    "27\u00a0found, 6\u00a0circled, 4\u00a0applied",
  );
  assert.equal(plain(words.soFar({ found: 3, shortlisted: 0 })), "3 found");
  assert.equal(words.soFar({ found: 0 }), "");
  assert.equal(words.soFar(undefined), "");
});

test("a source says how its last check went", () => {
  assert.equal(line({}), "Not checked yet");
  assert.equal(
    line({ kind: "greenhouse", ...checked() }),
    "2 hours ago, 4 new",
  );
  assert.equal(
    line({ kind: "rss", ...checked({ counts: { received: 9 } }) }),
    "2 hours ago, nothing new",
  );
  assert.equal(line(checked({ state: "cancelled" })), "Stopped 2 hours ago");
  const failed = checked({ state: "failed" });
  assert.equal(
    line({ ...failed, last_error: BLOCKED }),
    "Blocked by the site, 2 hours ago",
  );
  assert.equal(
    line({
      ...failed,
      last_error: "The site could not be reached. Try again later.",
    }),
    "Could not be reached, 2 hours ago",
  );
  assert.equal(line(failed), "Could not be read, 2 hours ago");
  // An error of an earlier check says nothing about one that worked.
  assert.equal(is({ ...checked(), last_error: BLOCKED }), "works");
  assert.equal(is({ automatic_collection: false }), "unable");
});

test("a search also says what it found that chai has already", () => {
  const search = (counts, more) =>
    line({ kind: "sites", ...checked({ counts, ...more }) });
  assert.equal(
    search({ received: 24, created: 10, existing: 13, invalid: 1 }),
    "2 hours ago, 23 found, 10 new. 1 ad could not be read.",
  );
  assert.equal(
    search({ received: 12, existing: 12 }),
    "2 hours ago, 12 found, nothing new",
  );
  assert.equal(
    search({ received: 3, invalid: 3 }),
    "2 hours ago, nothing new. 3 ads could not be read.",
  );
});

test("a check that did not read everything says why", () => {
  const partial = (counts) =>
    line({ kind: "rss", ...checked({ partial: true, counts }) });
  assert.equal(
    partial({ received: 8, created: 3, skipped_ads: 1 }),
    "2 hours ago, 3 new. The list is incomplete because chai could not read 1 ad.",
  );
  assert.equal(
    partial({ received: 124, created: 4, unavailable_descriptions: 2 }),
    "2 hours ago, 4 new. Not complete: 2 ads had no text.",
  );
  assert.equal(
    // Only 3 of the 100 opened ads fit.
    partial({
      received: 3,
      listed: 150,
      created: 3,
      postponed_descriptions: 50,
      unavailable_descriptions: 2,
    }),
    "2 hours ago, 3 new. Not complete: chai has looked at 100 of 150 ads. 50 ads still need a check.",
  );
  assert.equal(
    partial({ received: 41, listed: 120 }),
    "2 hours ago, nothing new. Not complete: it has more ads than chai reads at once.",
  );
});

test("a check under way is counted, and one that waits says for what", () => {
  const run = (state, more) => checked({ state, finished_at: null, ...more });
  assert.equal(
    line(run("running", { counts: { received: 12 } })),
    "Checking now, 12 found so far",
  );
  assert.equal(
    line(run("running", { counts: { received: 40, listed: 216 } })),
    "Checking now, 40 found so far among 216 ads",
  );
  assert.equal(line(run("running", { counts: {} })), "Checking now");
  assert.equal(line(run("queued")), "Waiting for its turn");
  assert.equal(line(run("queued", { started_at: ago(1) })), "Waiting to go on");
  const paused = { collection: { enabled: false } };
  const reviewed = { ...run("queued"), managed: true };
  assert.equal(line(reviewed, paused), "Waiting: all checks are paused");
  assert.equal(is(reviewed, paused), "held");
  // A check that the person asked for does not wait for the others.
  assert.equal(is(run("queued"), paused), "waiting");
  // Nothing on this page lifts a recovery, so it offers no button for it.
  const recovery = { cause: "restore", sources: ["S-1"] };
  assert.equal(
    is(reviewed, { ...paused, automation: { paused: true, recovery } }),
    "waiting",
  );
});

test("a paused source says who paused it, also when its last check failed", () => {
  const off = { ...checked({ state: "failed" }), enabled: false };
  assert.equal(line(off), "Paused by you");
  assert.equal(
    line(off, {
      automation: {
        paused: true,
        recovery: { cause: "restore", sources: ["S-1"] },
      },
    }),
    "Paused by chai",
  );
  assert.equal(line({ ...off, managed: true }), "Turned off");
  // A check that was asked for before goes on.
  assert.equal(
    line({ ...checked({ state: "queued" }), enabled: false }),
    "Paused by you. Waiting for its turn",
  );
});

test("the first sentence adds up and claims nothing that is not known", () => {
  const works = source(checked());
  const blocked = source({
    ...checked({ state: "failed" }),
    last_error: BLOCKED,
  });
  const gone = source(checked({ state: "failed" }));
  const fresh = source();
  const off = source({ ...checked(), enabled: false });
  const cases = [
    [
      [works, works, works, off, blocked],
      "3 sources work. 1 was blocked, 1 is paused.",
    ],
    [[works, works, off], "2 sources work. 1 is paused."],
    [[works], "Your source works."],
    [[off], "Your source is paused."],
    [[off, off], "All 2 sources are paused."],
    [[blocked], "Your source was blocked."],
    [[fresh], "Your source has not been checked yet."],
    [
      [source({ last_run: { state: "queued" } })],
      "Your source has not been checked yet.",
    ],
    [
      [source({ last_run: { state: "queued" }, last_run_at: ago(9) })],
      "Your source waits for its next check.",
    ],
    [
      [blocked, gone],
      "None of 2 sources works right now. 1 was blocked, 1 could not be read.",
    ],
    [[fresh, fresh], "You have 2 sources, new and not checked yet."],
    [
      [works, fresh, source(checked({ state: "running" }))],
      "1 source works. 1 is being checked, 1 is new and not checked yet.",
    ],
  ];
  for (const [list, said] of cases) assert.equal(words.overview(list), said);
});

test("what needs a look comes first and what is paused comes last", () => {
  const order = words.inOrder([
    source({ id: "off", name: "A", enabled: false }),
    source({ id: "works", name: "B", ...checked() }),
    source({ id: "failed", name: "C", ...checked({ state: "failed" }) }),
  ]);
  assert.deepEqual(
    order.map(({ id }) => id),
    ["failed", "works", "off"],
  );
});

test("a check in the list says what it found, or why it did not work", () => {
  const said = (check, brief) =>
    plain(words.checkWords({ counts: {}, tasks: [], ...check }, brief));
  const failed = (error) => ({ state: "failed", tasks: [{ error }] });
  assert.equal(said(failed(BLOCKED)), "Blocked by the site");
  assert.equal(
    said(failed("The site could not be reached. Try again later.")),
    "Could not be reached",
  );
  assert.equal(
    said(failed("The board did not answer.")),
    "Could not be read. The board did not answer.",
  );
  assert.equal(
    said(failed("The board did not answer."), true),
    "Could not be read",
  );
  assert.equal(said({ state: "cancelled" }), "Stopped");
  assert.equal(
    said({ state: "succeeded", counts: { received: 24, created: 3 } }),
    "24 found, 3 new",
  );
  assert.equal(said({ state: "succeeded" }), "Nothing found");
  // An ad that chai cannot use is not found, and not hidden either.
  const counted = (counts, more) =>
    said({ state: "succeeded", counts, ...more });
  assert.equal(
    counted({ received: 24, created: 10, existing: 13, invalid: 1 }),
    "23 found, 10 new. 1 ad could not be read.",
  );
  assert.equal(
    counted({ received: 12, existing: 12 }),
    "12 found, nothing new",
  );
  assert.equal(
    counted({ received: 3, invalid: 3 }),
    "3 ads could not be read.",
  );
  assert.equal(
    counted({ unavailable_descriptions: 2 }, { partial: true }),
    "Not complete: 2 ads had no text.",
  );
  assert.equal(
    said({ state: "succeeded", unchanged: true }),
    "Nothing changed since the check before",
  );
});

test("one site of several that refused is named beside the one that answered", () => {
  const search = source({ config: { providers: ["linkedin", "indeed"] } });
  const task = (provider, state) => ({ provider, state });
  const some = (...tasks) => words.onlySome(search, { state: "failed", tasks });
  assert.equal(
    some(task("linkedin", "failed"), task("indeed", "succeeded")),
    "It was LinkedIn. Indeed answered.",
  );
  assert.equal(some(task("linkedin", "failed"), task("indeed", "failed")), "");
  assert.equal(words.onlySome(search), "");
});

test("a lost answer is never called a refusal", () => {
  assert.match(model.refusal(new TypeError("Failed to fetch")), /not certain/);
  assert.match(
    model.refusal(new ApiError({ message: "Changed." }, 409)),
    /changed somewhere else/,
  );
});

test("a check that was cut short never borrows from the one before", () => {
  const before = {
    last_run_at: ago(3),
    last_counts: { created: 7 },
    last_error: BLOCKED,
    last_outcome: "failed",
  };
  assert.equal(
    line({ ...before, last_run: { state: "cancelled", started_at: ago(2) } }),
    "Stopped 2 hours ago",
  );
  assert.equal(
    line({
      ...before,
      last_run: {
        state: "succeeded",
        partial: true,
        finished_at: ago(1),
        counts: { received: 0, created: 0, unavailable_descriptions: 2 },
      },
    }),
    "1 hour ago, nothing new. Not complete: 2 ads had no text.",
  );
  // Only a check that worked can be a part of the whole.
  for (const partial of [false, null, "true"])
    assert.equal(line(checked({ partial })), "2 hours ago, 24 found, 4 new");
});

test("without internet a check waits, and the site is not blamed", () => {
  const run = {
    state: "queued",
    started_at: ago(1),
    tasks: [
      {
        id: "T-1",
        state: "queued",
        error: "The network is unavailable. chai will try again in a minute.",
        next_run_at: new Date(2026, 11, 22, 18, 6).toISOString(),
      },
    ],
  };
  assert.equal(
    line({ last_run: run }),
    "No internet. Chai tries again at 18:06",
  );
  assert.equal(is({ last_run: run }), "waiting");
  assert.match(words.checkWords(run), /^No internet\. Chai tries again/);
});

test("a source without a name is named after what it reads", () => {
  const draft = (kind, more = {}) => ({
    ...form.draftOf(undefined),
    kind,
    ...more,
  });
  const name = (...of) => form.nameOf(draft(...of));
  assert.equal(
    name("search", { query: "SRE ", location: "Bern" }),
    "SRE, Bern",
  );
  assert.equal(name("search", { query: "SRE", name: " My own " }), "My own");
  assert.equal(
    name("company", { url: "https://jobs.ashbyhq.com/orbit" }),
    "Orbit",
  );
  assert.equal(
    name("feed", { url: "https://example.org/jobs.rss" }),
    "example.org/jobs.rss",
  );
  assert.equal(name("hn"), "Who is hiring");
  assert.equal(name("arbeitnow"), "Arbeitnow");
});

test("an edited source keeps its board as long as its address", () => {
  const saved = source({
    kind: "greenhouse",
    url: "https://boards.greenhouse.io/orbit",
    config: { board: "orbit" },
    filters: { locations: ["Bern"] },
  });
  const draft = form.draftOf(saved);
  assert.deepEqual(form.differences(draft, form.draftOf(saved)), []);
  const same = form.bodyOf(draft, saved, true);
  assert.equal(same.kind, "greenhouse");
  assert.deepEqual(same.config, { board: "orbit" });
  assert.deepEqual(same.filters.locations, ["Bern"]);
  // The places of a feed are not shown, so they stay as they are.
  const feed = source({ kind: "rss", filters: { locations: ["Bern"] } });
  const fed = { ...form.draftOf(feed), places: ["Graz"] };
  assert.deepEqual(form.bodyOf(fed, feed).filters.locations, ["Bern"]);
  const moved = { ...draft, url: "https://jobs.lever.co/orbit" };
  assert.equal(form.bodyOf(moved, saved, true).kind, "auto");
  assert.equal(form.differences(moved, draft).length, 1);
});
