import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
// Node strips the types of the source files; these modules have no React.
const routes = await import("../src/shell/routes.ts");
const shortcuts = await import("../src/shell/shortcuts.ts");
const gestures = await import("../src/ui/gestures.ts");
const settings = await import("../src/screens/settings/shared.ts");

test("every page has one address; an unknown one stays and says so", () => {
  const cases = {
    today: "street",
    "today?building=AP-1": "street",
    jobs: "jobs",
    "jobs?job=J-1&section=new": "jobs",
    applications: "applications",
    "applications?stage=applied": "applications",
    "applications/AP-1": "application",
    "applications/AP-1?tab=documents": "application",
    desk: "desk",
    profile: "profile",
    "profile/facts": "facts",
    "profile/questions": "questions",
    "profile/import": "import",
    preferences: "preferences",
    "preferences/writing": "writing",
    templates: "templates",
    sources: "sources",
    "sources?section=runs": "sources",
    "sources/reviewed": "reviewed",
    "sources/add": "source",
    settings: "settings",
    setup: "setup",
    more: "more",
  };
  for (const [hash, id] of Object.entries(cases)) {
    assert.equal(routes.match("#" + hash)?.id, id, hash);
    assert.equal(routes.resolve("#" + hash).id, id, hash);
  }
  // No address at all is Street.
  for (const none of ["", "#"])
    assert.equal(routes.resolve(none).id, "street", none);
  // An address chai does not know is no page.
  for (const old of [
    "#no-such-page",
    "#review?application=AP-1",
    "#career",
    "#collection",
    "#activity",
    "#overview",
    "#inbox",
    "#applications/AP-1/extra",
  ]) {
    assert.equal(routes.match(old), null, old);
    assert.equal(routes.resolve(old).id, "lost", old);
    assert.equal("#" + routes.resolve(old).hash, old);
  }
});

test("the addresses and buttons a program tells the person are real", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  const skill = read("../../skills/chai/SKILL.md");
  const rows = [...skill.matchAll(/^\| `\/(#[^`]+)`.*\|(.+)\|$/gm)];
  assert.deepEqual(
    rows.map(([, address]) => address),
    [
      "#applications/<id>",
      "#profile",
      "#jobs?job=<id>",
      "#sources",
      "#settings?section=agents",
      "#settings?section=data",
    ],
  );
  for (const [, address, work] of rows) {
    const page = routes.match(address.replaceAll("<id>", "AP-1"));
    assert.ok(page, address);
    const section = page.query.get("section");
    if (section) assert.equal(settings.sectionOf(section).id, section);
    // The whole words of a button, in the folder that the page is loaded from.
    const [folder] = String(page.def.load).match(/screens\/\w+/);
    const screens = readdirSync(new URL(`../src/${folder}/`, import.meta.url))
      .filter((name) => name.endsWith(".tsx"))
      .map((name) => read(`../src/${folder}/${name}`))
      .join("\n");
    for (const [, button] of work.matchAll(/"([^"]+)"/g))
      assert.match(screens, new RegExp(`[>"\\n]\\s*${button}\\s*[<"]`), button);
  }
});

test("a page one level down names a page above it in the same table", () => {
  const paths = Object.values(routes.ROUTES).map((route) => route.path);
  assert.equal(new Set(paths).size, paths.length, "no address twice");
  for (const [id, { parent }] of Object.entries(routes.ROUTES))
    if (parent) assert.ok(routes.ROUTES[parent], `${id}: ${parent}`);
});

test("a route reads its parameters and query; href writes them back", () => {
  const route = routes.match("#applications/AP%201?tab=documents&pane=cv");
  assert.equal(route.id, "application");
  assert.deepEqual(route.params, { id: "AP 1" });
  assert.equal(route.query.get("tab"), "documents");
  assert.equal(route.def.parent, "applications");
  assert.equal(
    routes.href("application", { id: "AP 1" }, { tab: "documents" }),
    "#applications/AP%201?tab=documents",
  );
  assert.equal(routes.href("jobs", {}, { job: "J-1", q: "" }), "#jobs?job=J-1");
  assert.equal(routes.href("street"), "#today");
  // An application's page, on one of its tabs, is this route.
  assert.equal(
    routes.match(routes.href("application", { id: "AP-1" }, { tab: "details" }))
      .id,
    "application",
  );
});

test("g then a letter goes to a screen; n, / and ? act alone", () => {
  const read = (keys) => {
    let pending = null;
    let action = null;
    for (const key of keys)
      ({ action, pending } = shortcuts.readKey(key, pending));
    return action;
  };
  assert.deepEqual(read(["g", "t"]), { kind: "go", route: "street" });
  assert.deepEqual(read(["g", "j"]), { kind: "go", route: "jobs" });
  assert.deepEqual(read(["g", "a"]), { kind: "go", route: "desk" });
  assert.deepEqual(read(["g", "p"]), { kind: "go", route: "profile" });
  assert.equal(read(["g", "z"]), null);
  assert.equal(read(["t"]), null);
  assert.deepEqual(read(["n"]), { kind: "add-job" });
  assert.deepEqual(read(["/"]), { kind: "search" });
  assert.deepEqual(read(["?"]), { kind: "help" });
  // A chord waits for one key only.
  assert.equal(shortcuts.readKey("g", null).pending, "g");
  assert.equal(shortcuts.readKey("x", "g").pending, null);
  // Every `g` shortcut names a route, and the sheet lists it.
  const sheet = shortcuts.SHEET.flatMap((section) => section.items);
  for (const [letter, route] of Object.entries(shortcuts.GO)) {
    assert.ok(routes.ROUTES[route], route);
    assert.ok(
      sheet.some(([keys]) => keys.join(" ") === `g ${letter}`),
      `g ${letter}`,
    );
  }
});

test("x toggles a row; shift-click selects the range from the last one", () => {
  const ids = ["a", "b", "c", "d", "e"];
  let picked = gestures.toggleSelected(new Set(), "b");
  assert.deepEqual([...picked], ["b"]);
  picked = gestures.selectRange(picked, ids, "b", "d");
  assert.deepEqual([...picked].sort(), ["b", "c", "d"]);
  // Upwards, and without an anchor only the row itself.
  assert.deepEqual([...gestures.selectRange(new Set(), ids, "e", "c")].sort(), [
    "c",
    "d",
    "e",
  ]);
  assert.deepEqual([...gestures.selectRange(new Set(), ids, null, "c")], ["c"]);
  assert.deepEqual([...gestures.toggleSelected(picked, "c")].sort(), [
    "b",
    "d",
  ]);
  // A row no longer in the list changes nothing.
  assert.deepEqual([...gestures.selectRange(new Set(), ids, "a", "z")], []);
});

test("a swipe needs a mostly horizontal drag past the threshold", () => {
  const width = 390;
  assert.equal(gestures.swipeOutcome(140, 10, width), "right");
  assert.equal(gestures.swipeOutcome(-140, 10, width), "left");
  // Too short: under 30% of the row and under the minimum.
  assert.equal(gestures.swipeOutcome(60, 0, width), null);
  assert.equal(gestures.swipeOutcome(100, 0, width), null);
  // Mostly vertical: a scroll.
  assert.equal(gestures.swipeOutcome(140, 90, width), null);
  // On a narrow row the minimum distance still applies.
  assert.equal(gestures.swipeOutcome(70, 0, 200), null);
  assert.equal(gestures.swipeOutcome(80, 0, 200), "right");
});

test("the page declares the cascade layers before any stylesheet", () => {
  for (const page of ["index.html", "parts.html"]) {
    const html = readFileSync(new URL(`../${page}`, import.meta.url), "utf8");
    const layers = html.indexOf("@layer tokens, ui, screens;");
    assert.ok(layers > 0, `${page} declares the layer order`);
    assert.ok(layers < html.indexOf('<script type="module"'), page);
  }
});

/** The checks as chai answers them, at noon on a day of December. */
const NOON = new Date(2026, 11, 22, 12);
const later = (hours) => new Date(NOON.getTime() + hours * 3_600_000);
const checks = (state, more = {}) => ({
  asked: [],
  enabled: state !== "off",
  harness: "claude",
  progress: { goes_on: false },
  resume_at: null,
  runs: [],
  state,
  waiting: 12,
  ...more,
});
const run = (purpose) => ({ purpose, program: "claude" });

test("what the AI does now is a sentence with its name and one more line", async () => {
  const { aiNow } = await import("../src/shell/aiWords.ts");
  const says = (state, more) => {
    const now = aiNow(checks(state, more), NOON);
    return now && [now.does, now.more, !!now.works];
  };
  const at = (hours) => ({ resume_at: later(hours).toISOString() });
  // A reached limit is first what a person would take for a fault.
  assert.deepEqual(says("pending_quota", at(6)), [
    "Claude limit reached",
    "Tries again at 18:00",
    false,
  ]);
  assert.deepEqual(says("daily_limit", at(6)), [
    "Claude is resting",
    "Goes on at 18:00",
    false,
  ]);
  // The same hour tomorrow would read like one that has passed.
  assert.deepEqual(says("daily_limit", at(23)), [
    "Claude is resting",
    "Goes on tomorrow",
    false,
  ]);
  // A limit of the week starts again days from now.
  assert.deepEqual(says("pending_quota", at(72)), [
    "Claude limit reached",
    "Tries again on Friday",
    false,
  ]);
  const plan = { short: { used_percent: 30, holds: true } };
  const held = { ...at(6), plan };
  assert.deepEqual(says("quota_reserved", held), [
    "No automatic checks before 18:00",
    "70% is left for you",
    false,
  ]);
  assert.deepEqual(
    says("quota_reserved", { ...at(100), harness: "codex", plan: null }),
    ["No automatic checks before Saturday", "The rest is left for you", false],
  );
  // The fuller of two limits says what is left, but not one the person let go on.
  for (const [short, long, holds, left] of [
    [95, 61, true, "5% is left for you"],
    [95, 61, false, "39% is left for you"],
    [30, null, true, "70% is left for you"],
    [100, 61, true, "Its limit is used up"],
    // Nothing works then, whatever is left of the other one.
    [100, 61, false, "Its limit is used up"],
  ])
    assert.equal(
      says("quota_reserved", {
        ...at(100),
        plan: {
          short: { used_percent: short, holds },
          long: { used_percent: long, holds: true },
        },
      })[1],
      left,
    );
  // What the person allowed once can be done by the other program.
  for (const [purpose, does] of [
    ["make_cv", "Codex is making a CV"],
    ["read_cv", "Codex is reading a CV"],
    ["propose_searches", "Codex is finding names for searches"],
  ])
    for (const state of ["off", "pending_login", "pending_quota", "judging"])
      assert.deepEqual(
        says(state, {
          runs: [{ purpose, program: "codex" }, run("check_job")],
        }),
        [does, undefined, true],
        state,
      );
  // Beside it the checks are not stopped, and the second line says so.
  assert.deepEqual(
    says("judging", {
      runs: [run("chat"), run("check_job")],
      progress: { goes_on: true },
    }),
    ["Claude is answering you", "The checks go on", true],
  );
  assert.deepEqual(says("off"), [
    "Claude is off",
    "It checks no new jobs",
    false,
  ]);
  // A job can wait to be tried again although the program answered.
  for (const [state, does] of [
    ["failed", "Claude did not answer"],
    ["retry_later", "Claude could not check all jobs"],
  ])
    assert.deepEqual(says(state, at(0.1)), [
      does,
      "Tries again at 12:06",
      false,
    ]);
  const checking = ["Claude is checking new jobs", "12 are waiting", true];
  const check = { runs: [run("check_job")] };
  assert.deepEqual(says("judging", check), checking);
  assert.equal(
    says("judging", { ...check, harness: "codex" })[0],
    "Codex is checking new jobs",
  );
  // Jobs that wait without a run are no work.
  for (const state of ["judging", "starting"])
    assert.deepEqual(says(state), [
      "Claude has 12 jobs to check",
      "No check runs now",
      false,
    ]);
  assert.equal(says("judging", { waiting: 1 })[0], "Claude has 1 job to check");
  // The last job is still read when nothing more is handed out.
  for (const state of ["daily_limit", "quota_reserved", "retry_later"])
    assert.deepEqual(says(state, { ...at(6), ...check }), checking);
  // One job the person asked for, also while the checks are off or held.
  const mine = (state) => ({ asked: [{ job_id: "JOB-1", state }] });
  const own = {
    ...mine("running"),
    runs: [{ ...run("check_job"), subject: "JOB-1" }],
  };
  for (const [state, enabled] of [
    ["retry_later", false],
    ["quota_reserved", true],
  ])
    assert.deepEqual(says(state, { ...at(6), ...own, enabled }), [
      "Claude is checking one job",
      "You asked for it",
      true,
    ]);
  assert.equal(
    says("judging", { ...own, ...check })[0],
    "Claude is checking new jobs",
    "another one is read now",
  );
  const second = { ...run("check_job"), subject: "JOB-2" };
  const two = { ...own, runs: [...own.runs, second] };
  assert.equal(says("judging", two)[0], "Claude is checking new jobs");
  const asked = [...own.asked, { job_id: "JOB-2", state: "running" }];
  assert.deepEqual(says("judging", { ...two, asked }).slice(0, 2), [
    "Claude is checking 2 jobs",
    "You asked for them",
  ]);
  assert.deepEqual(
    says("judging", { ...mine("waiting"), enabled: false }).slice(0, 2),
    ["Claude has 1 job to check", "No check runs now"],
  );
  assert.deepEqual(
    says("pending_login", { ...mine("waiting"), enabled: false }).slice(0, 2),
    ["Claude needs you", "See how to sign in"],
  );
  assert.equal(says("off", mine("failed"))[0], "Claude is off");
  assert.deepEqual(says("nothing_waiting", { waiting: 0 }), [
    "Claude is resting",
    "No new jobs to check",
    false,
  ]);
  assert.deepEqual(says("helper_busy"), [
    "Claude is resting",
    "Another chai is using it",
    false,
  ]);
  assert.deepEqual(says("settling", at(0.1)), [
    "Claude is resting",
    "Checks jobs again at 12:06",
    false,
  ]);
  // Without an AI, and in a demo, there is nothing to say.
  assert.equal(says("off", { harness: null }), null);
  assert.equal(says("providers_closed"), null);
});

/** Every state of the job checks, and what the sheet says of them below its first line. */
const SIX = { resume_at: later(6).toISOString() };
const none = { goes_on: false, reading: [] };
const reads = { goes_on: false, reading: [{ job_id: "JOB-1" }] };
const on = { progress: { ...reads, goes_on: true } };
const fuller = (used_percent) => ({
  plan: { short: { used_percent, holds: true } },
});
const notNowSays = "Claude does not check new jobs now.";
const LIMIT =
  "The daily limit is reached: 150 checks in the last 24 hours. The checks go on at 18:00.";
const SAYS = [
  ["on", "judging", on, null],
  [
    "on, between two checks",
    "judging",
    { progress: { ...none, goes_on: true } },
    null,
  ],
  ["waiting for the first one", "starting", {}, "No check runs now."],
  ["off", "off", { enabled: false }, "Automatic checks are off."],
  [
    "off, one asked for is read",
    "retry_later",
    { enabled: false, progress: reads },
    "Automatic checks are off.",
  ],
  ["nothing waits", "nothing_waiting", { waiting: 0 }, "No new jobs to check."],
  ["rest after an edit", "settling", SIX, "Jobs are checked again at 18:00."],
  ["daily limit", "daily_limit", SIX, LIMIT],
  [
    "daily limit, the last one is read",
    "daily_limit",
    { ...SIX, progress: reads },
    LIMIT,
  ],
  [
    "stopped by the plan",
    "quota_reserved",
    { ...SIX, ...fuller(30) },
    "The checks leave the rest of the Claude limit for you.",
  ],
  [
    "stopped by the plan, nothing left",
    "quota_reserved",
    { ...SIX, ...fuller(100) },
    "The Claude limit is used up. No automatic checks before 18:00.",
  ],
  [
    "limit reached",
    "pending_quota",
    SIX,
    "The checks reached the Claude limit. They try again at 18:00.",
  ],
  [
    "limit reached, its end is not known",
    "pending_quota",
    {},
    "The checks reached the Claude limit. They try again soon.",
  ],
  [
    "no answer",
    "failed",
    SIX,
    "The last check got no answer. The checks try again at 18:00.",
  ],
  [
    "some without an answer",
    "retry_later",
    SIX,
    "Not all jobs could be checked. The checks try again at 18:00.",
  ],
  // The service waits for the one being read then, and nothing failed.
  [
    "nothing waits, one asked for is read",
    "retry_later",
    { ...SIX, waiting: 0, progress: reads },
    null,
  ],
  [
    "the last one is read shortly before the plan stop ends",
    "retry_later",
    { ...SIX, waiting: 1, progress: reads },
    null,
  ],
  [
    "nothing waits, one asked for is late",
    "retry_later",
    { ...SIX, waiting: 0 },
    "No new jobs to check.",
  ],
  [
    "another chai",
    "helper_busy",
    {},
    "The checks wait: another chai is using Claude.",
  ],
  ["paused", "automation_paused", {}, `${notNowSays} Chai is paused.`],
  ["signed out", "pending_login", {}, `${notNowSays} It is signed out.`],
  [
    "signed out, one asked for waits",
    "pending_login",
    { enabled: false },
    `${notNowSays} It is signed out.`,
  ],
];

test("the sheet says how the job checks stand, and nothing else that runs makes it false", async () => {
  const { aiNow } = await import("../src/shell/aiWords.ts");
  const { checksSay } = await import("../src/shell/progress.ts");
  for (const [when, state, more, line] of SAYS) {
    const data = checks(state, { used_today: 150, progress: none, ...more });
    const check = data.progress.reading.map(() => run("check_job"));
    assert.equal(checksSay({ ...data, runs: check }, NOON), line, when);
    for (const [program, does] of [
      ["claude", "Claude is answering you"],
      ["codex", "Codex is answering you"],
    ]) {
      const beside = {
        ...data,
        runs: [{ purpose: "chat", program }, ...check],
      };
      assert.equal(aiNow(beside, NOON).does, does, when);
      const said = checksSay(beside, NOON);
      const goesOn = data.progress.goes_on ? "The checks go on." : null;
      assert.equal(said, line ?? goesOn, `${when}, ${program}`);
      // What the harness does stands in the first line only.
      assert.doesNotMatch(
        said ?? "",
        /(Claude|Codex|It) (is (off|resting|paused)|did not answer)/,
        when,
      );
    }
  }
});

test("the time left is round and names the day when it is not today", async () => {
  const { around, roughly } = await import("../src/shell/progress.ts");
  const says = (minutes) => {
    const at = later(minutes / 60).toISOString();
    return [roughly(at, NOON), around(at, NOON)];
  };
  for (const [minutes, left, until] of [
    [4, null, "around 12:05"],
    [23, "25 minutes", "around 12:25"],
    [104, "105 minutes", "around 13:45"],
    [106, "2 hours", "around 14:00"],
    [6 * 60 + 12, "6 hours", "around 18:00"],
    [17.6 * 60, "18 hours", "tomorrow around 05:30"],
    [70 * 60, "3 days", "Friday around 10:00"],
    [30 * 24 * 60, "30 days", "21 January around 12:00"],
  ])
    assert.deepEqual(says(minutes), [left, until], `${minutes} minutes`);
});

test("the AI needs the person in every state that has a remedy, and says why", async () => {
  const { holdOf, notNow } = await import("../src/shell/ai.ts");
  const { aiNow } = await import("../src/shell/aiWords.ts");
  for (const state of [
    "account_changed",
    "cli_missing",
    "codex_warning",
    "failed",
    "helper_failed",
    "model_unavailable",
    "no_runner",
    "not_allowed",
    "pending_login",
    "recovery_required",
    "search_not_described",
  ]) {
    const hold = holdOf(checks(state));
    assert.deepEqual(
      aiNow(checks(state)),
      { does: "Claude needs you", more: hold.act, needs: hold },
      state,
    );
    assert.match(notNow(hold, "Claude"), /^Claude .+ now\. .+\.$/);
  }
  assert.equal(
    aiNow(checks("not_allowed", { harness: null })).does,
    "AI needs you",
  );
});

test("a pause that the person set is no call for help", async () => {
  const { holdOf } = await import("../src/shell/ai.ts");
  const { aiLine, aiNow } = await import("../src/shell/aiWords.ts");
  const { needsYou } = await import("../src/shell/needs.ts");
  const paused = checks("automation_paused");
  const now = aiNow(paused);
  assert.ok(!now.needs && !needsYou(paused));
  assert.equal(
    aiLine(now),
    "Claude is paused. Until chai looks for jobs again",
  );
  // The jobs without a verdict still say what holds them.
  assert.equal(holdOf(paused).why, "Chai is paused.");
});

test("More says it in one line, with how many wait or what is missing", async () => {
  const { aiLine, aiNow } = await import("../src/shell/aiWords.ts");
  const line = (state, more) => aiLine(aiNow(checks(state, more), NOON));
  const check = { runs: [run("check_job")] };
  assert.equal(
    line("judging", check),
    "Claude is checking new jobs. 12 are waiting",
  );
  assert.equal(
    line("judging", { ...check, waiting: 1 }),
    "Claude is checking new jobs. 1 is waiting",
  );
  assert.equal(line("pending_login"), "Claude needs you. It is signed out.");
  assert.equal(
    line("judging", { runs: [run("make_cv")] }),
    "Claude is making a CV",
  );
});

test("a screen reader hears of the AI only when it stops or works again", async () => {
  const { aiNow, news } = await import("../src/shell/aiWords.ts");
  const check = { runs: [run("check_job")] };
  const signedOut = "Claude needs you. It is signed out.";
  let heard;
  for (const [state, more, text] of [
    ["pending_login", {}, ""], // how it is when chai opens
    ["judging", {}, ""],
    ["judging", check, "Claude is checking new jobs. 12 are waiting"],
    ["judging", { ...check, waiting: 11 }, ""],
    ["nothing_waiting", { waiting: 0 }, ""],
    ["judging", check, ""],
    ["pending_login", {}, signedOut],
    ["pending_login", { waiting: 13 }, signedOut],
    // Allowed once, while the checks are still held.
    ["pending_login", { runs: [run("make_cv")] }, ""],
    ["pending_login", {}, ""],
    ["pending_quota", {}, "Claude limit reached. Tries again soon"],
  ]) {
    const now = checks(state, more);
    heard = news(heard, now, aiNow(now));
    assert.equal(heard.text, text, state);
    assert.equal(news(heard, now, aiNow(now)), heard, "the same answer again");
  }
});

test("the pots show the hours above and the week below, told apart by their length", async () => {
  const { pots } = await import("../src/shell/plan.ts");
  const window = (minutes, used_percent, hours) => ({
    minutes,
    used_percent,
    resets_at: hours === null ? null : later(hours).toISOString(),
  });
  const plan = (...windows) => ({
    state: "known",
    read_at: later(-0.1).toISOString(),
    windows,
  });
  const both = (...windows) => pots(plan(...windows), NOON);
  const closed = { level: "closed" };
  const hours = window(300, 30, 6);
  const week = window(10_080, 41.8, 5 * 24);
  const shown = [
    { level: "half", says: "5 hours: 30% used, until 18:00" },
    { level: "half", says: "week: 41% used, until Sunday at 12:00" },
  ];
  assert.deepEqual(both(hours, week), shown);
  assert.deepEqual(both(week, hours), shown);
  // A plan with only a week has it above. Nobody can look into the other pot.
  assert.deepEqual(both(week), [shown[1], closed]);
  assert.deepEqual(both(hours), [shown[0], closed]);
  assert.equal(both(window(43_200, 1, 20 * 24))[0].says.split(":")[0], "month");
  for (const [used, level, says] of [
    [0, "full", "0%"],
    [29.9, "full", "29%"],
    [30, "half", "30%"],
    [69.9, "half", "69%"],
    [70, "little", "70%"],
    [99.6, "little", "99%"],
    [100, "empty", "100%"],
  ])
    assert.deepEqual(both(window(300, used, null))[0], {
      level,
      says: `5 hours: ${says} used`,
    });
  // After its reset nothing is known of it, and the week does not take its place.
  const old = { level: "closed", says: "5 hours: not known" };
  assert.deepEqual(both(window(300, 90, -1), week), [old, shown[1]]);
  const read = (minutes, ...windows) => ({
    ...plan(...windows),
    read_at: later(-minutes / 60).toISOString(),
  });
  assert.deepEqual(pots(read(360, window(300, 90, null)), NOON), [old, closed]);
  // A reading holds for 15 minutes in the service and as long in the page.
  assert.deepEqual(pots(read(34, hours, week), NOON), shown);
  assert.deepEqual(pots(read(36, hours, week), NOON), [
    old,
    { level: "closed", says: "week: not known" },
  ]);
  // What is not known never looks empty.
  for (const state of ["unknown", "update_required"])
    assert.deepEqual(pots({ ...plan(), state }, NOON), [closed, closed]);
  assert.deepEqual(pots(undefined, NOON), [closed, closed]);
});

test("a limit that is there but not known keeps its pot closed and in its place", async () => {
  const { pots } = await import("../src/shell/plan.ts");
  const week = {
    minutes: 10_080,
    used_percent: 41,
    resets_at: later(5 * 24).toISOString(),
  };
  const plan = {
    state: "known",
    read_at: later(-0.1).toISOString(),
    windows: [week],
  };
  const limit = (used_percent, minutes = null, until = null) => ({
    used_percent,
    minutes,
    until,
  });
  const says = (limits, of = plan) =>
    pots(of, NOON, limits).map(({ level, says }) => [level, says]);
  const long = ["half", "week: 41% used, until Sunday at 12:00"];
  const closed = ["closed", undefined];
  // One of some hours is there. It can be 5 or another number.
  const some = ["closed", "limit not known"];
  assert.deepEqual(says({ short: limit(null), long: null }), [some, long]);
  assert.deepEqual(says({ short: null, long: null }), [long, closed]);
  assert.deepEqual(says(null), [long, closed]);
  // What the checks know is newer than the plan, and they act by it.
  assert.deepEqual(says({ short: null, long: limit(null, 10_080) }), [
    ["closed", "week: not known"],
    closed,
  ]);
  const held = limit(61, 10_080, later(6 * 24).toISOString());
  assert.deepEqual(says({ short: null, long: held }), [
    ["half", "week: 61% used, until Monday at 12:00"],
    closed,
  ]);
  const known = limit(30, 300, later(6).toISOString());
  const both = [["half", "5 hours: 30% used, until 18:00"], long];
  assert.deepEqual(says({ short: known, long: null }), both);
  // What the checks know counts once the reading of the page is old.
  const old = { ...plan, read_at: later(-1).toISOString() };
  assert.deepEqual(
    says({ short: known, long: limit(60, 10_080, week.resets_at) }, old),
    [both[0], ["half", "week: 60% used, until Sunday at 12:00"]],
  );
  const none = { ...plan, windows: [] };
  const unknown = { short: limit(null), long: limit(null) };
  assert.deepEqual(says(unknown, none), [some, some]);
});

test("a length of time is said in one way, give or take 5 percent", async () => {
  const { duration } = await import("../src/ui/format.ts");
  for (const [minutes, says] of [
    [1, "minute"],
    [5, "5 minutes"],
    [60, "hour"],
    [90, "90 minutes"],
    [295, "5 hours"],
    [300, "5 hours"],
    [1440, "day"],
    [1512, "day"],
    [9576, "week"],
    [10_584, "week"],
    [40_320, "month"],
    [45_360, "month"],
  ])
    assert.equal(duration(minutes), says);
});

const limit = (step, holds, hours, minutes) => ({
  asks: true,
  holds,
  minutes,
  step,
  until: later(hours).toISOString(),
  used_percent: step,
});
const week = (step, holds) => limit(step, holds, 100, 10_080);
const fiveHours = (step, holds) => limit(step, holds, 6, 300);
const limited = (short, long, state = "judging", more = {}) => {
  const held_by = long?.holds ? "long" : short?.holds ? "short" : null;
  return checks(state, { plan: { held_by, short, long }, ...more });
};

test("a notice says what is used, what the checks do and until when", async () => {
  const { askedOf, outcome, question } = await import("../src/shell/limit.ts");
  const says = (...of) => {
    const now = limited(...of);
    const kind = askedOf(now);
    const text = kind && question(now, kind, NOON);
    return [text && `${text.used} ${text.then}`, outcome(now, NOON)];
  };
  const goesOn = "Chai goes on checking new jobs.";
  const used = (step) => `${step}% of this week's Claude limit is used.`;
  const lasts = "Stop lasts until Saturday at 16:00.";
  const hoursUsed =
    "30% of the Claude limit for these 5 hours is used. No automatic checks before 18:00. The rest is left for you.";
  const notice = `${used(40)} Chai still checks new jobs. ${lasts}`;
  assert.deepEqual(says(null, week(40, false)), [notice, goesOn]);
  // It names what was read, not the step.
  const nearly = { ...week(40, false), used_percent: 59 };
  assert.equal(says(null, nearly)[0], notice.replace("40%", "59%"));
  // Used up after Go on: the limit starts again, but the checks do not wait.
  assert.deepEqual(says(null, { ...week(90, false), used_percent: 100 }), [
    "This week's Claude limit is used up. It starts again on Saturday at 16:00 at the latest.",
    "Job checks are on.",
  ]);
  assert.deepEqual(says(null, week(60, true), "quota_reserved"), [
    `${used(60)} No automatic checks before Saturday at 16:00. The rest is left for you.`,
    "No automatic checks before Saturday at 16:00.",
  ]);
  assert.deepEqual(says(fiveHours(30, true), null, "quota_reserved"), [
    hoursUsed,
    "No automatic checks before 18:00.",
  ]);
  assert.match(
    says(null, limit(40, false, 300, 43_200))[0],
    /^40% of this month's Claude limit is used\./,
  );
  assert.match(
    says(limit(30, true, 0.05, 5), null, "quota_reserved")[0],
    /^30% of the Claude limit for these 5 minutes is used\./,
  );
  // The week comes first. It does not say that the checks go on while the hours stop them.
  assert.equal(
    says(fiveHours(30, true), week(40, false), "quota_reserved")[0],
    `${used(40)} No automatic checks before 18:00. ${lasts}`,
  );
  const answered = { ...week(40, false), asks: false };
  assert.equal(
    says(fiveHours(30, true), answered, "quota_reserved")[0],
    hoursUsed,
  );
  // Every state in which the service names a time, and what it is the end of.
  const resume_at = later(16).toISOString();
  const waits = "No automatic checks before tomorrow at 04:00.";
  const others = "Job checks are on.";
  for (const [state, does] of [
    ["daily_limit", waits],
    ["failed", waits],
    // Only the same job waits for its next try. Another one is checked at once.
    ["retry_later", others],
    // Nothing is asked: the program or the person has to end it.
    ["pending_quota", null],
    ["model_unavailable", null],
    ["cli_missing", null],
  ])
    assert.deepEqual(
      says(null, week(40, false), state, { resume_at }),
      state === "daily_limit"
        ? [null, does]
        : does
          ? [`${used(40)} ${does} ${lasts}`, does]
          : [null, null],
      state,
    );
  assert.deepEqual(
    says(null, week(60, true), "quota_reserved", {
      resume_at: week(60, true).until,
    })[1],
    "No automatic checks before Saturday at 16:00.",
  );
  // While the last waiting job is read, the next one is still checked, unless a limit holds.
  const last = { checking: true, resume_at };
  assert.deepEqual(says(null, week(40, false), "retry_later", last), [
    notice,
    goesOn,
  ]);
  assert.equal(
    says(null, week(60, true), "retry_later", last)[1],
    "No automatic checks before Saturday at 16:00.",
  );
  // Nor does it say so where nobody checks, or nothing waits.
  for (const state of ["helper_busy", "nothing_waiting"])
    assert.deepEqual(says(null, week(40, false), state), [
      `${used(40)} Job checks are on. ${lasts}`,
      "Job checks are on.",
    ]);
  // What comes later counts.
  assert.equal(
    says(fiveHours(30, true), null, "failed", { resume_at })[1],
    "No automatic checks before tomorrow at 04:00.",
  );
  // A check that is out is finished, and no other follows.
  assert.match(
    says(fiveHours(30, true), null, "quota_reserved", { checking: true })[0],
    / No automatic checks before 18:00\./,
  );
  // A job the person asked for says nothing about the others.
  const asked = [{ job_id: "JOB-1", state: "running" }];
  const own = { asked, checking: true };
  assert.deepEqual(says(null, week(60, true), "quota_reserved", own), [
    `${used(60)} No automatic checks before Saturday at 16:00. The rest is left for you.`,
    "No automatic checks before Saturday at 16:00.",
  ]);
  assert.deepEqual(says(null, week(40, false), "judging", own), [
    `${used(40)} Job checks are on. ${lasts}`,
    "Job checks are on.",
  ]);
  const off = { ...own, enabled: false };
  assert.equal(says(null, null, "retry_later", off)[1], null);
  // A program gives the same time a second earlier or later.
  const sooner = { ...fiveHours(30, true), until: later(6 - 1 / 3600) };
  assert.equal(says(sooner, null, "quota_reserved")[0], hoursUsed);
  // Where the checks stand still anyway, there is nothing to decide.
  for (const state of [
    "off",
    "automation_paused",
    "providers_closed",
    "pending_quota",
    "pending_login",
  ])
    assert.deepEqual(says(null, week(60, true), state), [null, null], state);
});

test("each open limit has its own answers, and none promises more of one that is used up", async () => {
  const { answersTo, inShort, limitName, openLimits, question } =
    await import("../src/shell/limit.ts");
  const words = (limit) => answersTo(limit).map(([, label]) => label);
  assert.deepEqual(words(week(40, false)), ["Stop", "Ignore"]);
  assert.deepEqual(words(week(60, true)), ["Go on", "Wait"]);
  // One that was stopped can be taken back, also while no job waits.
  const stopped = { ...week(40, true), asks: false };
  assert.deepEqual(words(stopped), ["Go on"]);
  const both = limited(fiveHours(30, true), stopped, "nothing_waiting");
  assert.deepEqual(openLimits(both), ["long", "short"]);
  assert.deepEqual(
    ["long", "short"].map((kind) => limitName(both, kind)),
    ["this week's Claude limit", "the Claude limit for these 5 hours"],
  );
  assert.equal(inShort(both), "30% of the 5 hours is used");
  assert.equal(inShort(limited(null, stopped)), null);
  assert.deepEqual(openLimits(limited(null, stopped, "off")), []);

  const isUp = { used_percent: 100 };
  const held = { ...week(90, true), ...isUp };
  assert.deepEqual(words(held), ["Wait"]);
  assert.deepEqual(words({ ...stopped, ...isUp }), []);
  assert.deepEqual(words({ ...week(90, false), ...isUp }), ["Ignore"]);
  const says = (limit) =>
    Object.values(question(limited(null, limit), "long", NOON)).join(" ");
  assert.equal(
    says(held),
    "This week's Claude limit is used up. No automatic checks before Saturday at 16:00.",
  );
  // After a Stop less can be used, or it is not known how much.
  assert.match(
    says({ ...stopped, used_percent: 39 }),
    /^39% of this week's Claude limit is used\. No automatic checks before/,
  );
  assert.equal(
    says({ ...stopped, used_percent: null }),
    "No automatic checks before Saturday at 16:00 because of this week's Claude limit.",
  );
});

test("only a clock has an at before it, a day has an on", async () => {
  const { aiNow } = await import("../src/shell/aiWords.ts");
  const says = (state, resume_at, now = NOON) =>
    aiNow(checks(state, { resume_at }), now).more;
  const at = (hours) => later(hours).toISOString();
  assert.equal(says("pending_quota", at(6)), "Tries again at 18:00");
  assert.equal(says("pending_quota", at(24)), "Tries again tomorrow");
  assert.equal(says("pending_quota", at(4 * 24)), "Tries again on Saturday");
  assert.equal(says("pending_quota", at(10 * 24)), "Tries again on 1 January");
  // A day and a night after 23:30 is Monday, since summer time takes an hour of Sunday.
  const zone = process.env.TZ;
  try {
    process.env.TZ = "Europe/Berlin";
    assert.equal(
      says(
        "daily_limit",
        "2026-03-29T22:29:59Z",
        new Date("2026-03-28T22:30:00Z"),
      ),
      "Goes on Monday",
    );
  } finally {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  }
});

test("an end on another day is never only an hour", async () => {
  const { nearTime } = await import("../src/ui/format.ts");
  const at = (day, hour, minute = 0, second = 0) =>
    new Date(2026, 11, day, hour, minute, second).toISOString();
  const evening = new Date(2026, 11, 26, 18, 0); // a Saturday
  for (const [end, exact, short] of [
    [at(26, 23, 59), "23:59", "23:59"],
    [at(27, 0), "tomorrow at 00:00", "tomorrow"],
    // Less than a day away, and an hour that has passed today.
    [at(27, 17), "tomorrow at 17:00", "tomorrow"],
    [at(29, 9), "Tuesday at 09:00", "Tuesday"],
    // A program gives the same time a second earlier or later.
    [at(26, 21, 59, 59), "22:00", "22:00"],
    [at(26, 22, 0, 1), "22:00", "22:00"],
  ]) {
    assert.equal(nearTime(end, evening, true), exact);
    assert.equal(nearTime(end, evening), short);
  }
  const { pots } = await import("../src/shell/plan.ts");
  const night = new Date(2026, 11, 26, 22, 0);
  const plan = {
    state: "known",
    read_at: night.toISOString(),
    windows: [{ minutes: 300, used_percent: 5, resets_at: at(27, 2) }],
  };
  assert.equal(
    pots(plan, night)[0].says,
    "5 hours: 5% used, until tomorrow at 02:00",
  );
});

test("a word under the sentence is never the one before", async () => {
  const { anotherWord, WORDS } = await import("../src/shell/teaWords.ts");
  const seen = new Set();
  let before;
  for (let turn = 0; turn < 500; turn += 1) {
    const word = anotherWord();
    assert.notEqual(word, before);
    seen.add((before = word));
  }
  assert.deepEqual([...seen].sort(), [...WORDS].sort());
});

test("a check that is held says why, with the page that puts it right", async () => {
  const { holdOf } = await import("../src/shell/ai.ts");
  const hold = (state, more) => holdOf(checks(state, more));
  const resume_at = later(1).toISOString();
  for (const state of ["judging", "nothing_waiting", "daily_limit"])
    assert.equal(hold(state), null, state);
  assert.equal(hold("failed", { resume_at }), null);
  assert.equal(hold("off").why, undefined);
  assert.deepEqual(
    [hold("pending_login").why, hold("pending_login").to],
    ["It is signed out.", "#settings?section=preparation"],
  );
  assert.equal(hold("automation_paused").to, "#sources");
  assert.equal(hold("search_not_described").to, "#preferences");
});

test("a needs count reads one new job, or n new jobs", async () => {
  const { plural } = await import("../src/ui/format.ts");
  assert.equal(plural(1, "new job"), "1 new job");
  assert.equal(plural(3, "new job"), "3 new jobs");
  assert.equal(plural(1, "ready application"), "1 ready application");
  assert.equal(plural(0, "ready application"), "0 ready applications");
  assert.equal(plural(1200, "new job"), "1,200 new jobs");
});

test("a dragged line lands where the pointer passed the middles", () => {
  const middles = [10, 30, 50, 70];
  assert.equal(gestures.dropIndex(middles, 0, 5), 0);
  assert.equal(gestures.dropIndex(middles, 0, 40), 1);
  assert.equal(gestures.dropIndex(middles, 0, 90), 3);
  assert.equal(gestures.dropIndex(middles, 3, 20), 1);
  assert.deepEqual(gestures.reordered(["a", "b", "c"], 0, 2), ["b", "c", "a"]);
});
