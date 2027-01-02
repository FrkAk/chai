import { offerReading } from "./cv";
import { test, expect, type Locator, type Page } from "./fixtures";
import { match } from "../src/shell/routes";
import { nearTime } from "../src/ui/format";
import { arrive, PAGES } from "./areas/all";
import type { Schema } from "../src/api/client";
import { CHECKING, HELD, progress, showChecks, showPlan } from "./matching";
import {
  answerAt,
  answersAgain,
  call,
  findings,
  go,
  heading,
  isPhone,
  settled,
  stopAnswering,
  tabKey,
} from "./session";

// The frame: the header and a phone's dock, the addresses, the page More, the
// keys that work everywhere, the search and Add a job, and the pages loaded on
// demand inside it.
test.beforeEach(async ({ page, signedIn }) => {
  if (signedIn) await go(page, "today");
});

const main = (page: Page) => page.locator("main#content");
const nav = (page: Page) =>
  page.getByRole("navigation", { name: "Places" }).filter({ visible: true });
const mod = (page: Page) =>
  page.context().browser()?.browserType().name() === "webkit" ||
  process.platform === "darwin"
    ? "Meta"
    : "Control";

/** The page of this application: headed by the company, with the job in it. */
async function isApplication(
  page: Page,
  { title, company }: { title: string; company: string },
) {
  await expect(heading(page)).toHaveText(company);
  await expect(main(page)).toContainText(title);
  await expect(page).toHaveTitle(`${title} · Chai`);
}

test("keyboard only: skip link, the places and focus on the new page", async ({
  page,
}) => {
  await page.keyboard.press(tabKey(page));
  await expect(
    page.getByRole("link", { name: "Skip to content" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(main(page)).toBeFocused();
  expect(page.url()).toContain("#today");

  const jobs = nav(page).getByRole("link", { name: /^\S*\s*Jobs/ });
  await jobs.focus();
  await page.keyboard.press("Enter");
  await expect(heading(page)).toHaveText("Jobs");
  await expect(jobs).toHaveAttribute("aria-current", "page");
  // The place someone is in stands in the light of the lamp.
  await expect(jobs).toHaveCSS("color", "rgb(255, 216, 77)");
  await expect(main(page)).toBeFocused();
  await expect(page).toHaveTitle("Jobs · Chai");
  await expect(page).toHaveURL(/#jobs$/);

  // Also when its code comes late: there is no page meanwhile.
  let arrived = () => {};
  const late = new Promise<void>((resolve) => (arrived = resolve));
  await page.route(/\/assets\/More-.*\.js$/, async (route) => {
    await late;
    await route.continue();
  });
  await page.evaluate(() => (location.hash = "#more"));
  await expect(page.getByText("Opening the page")).toBeVisible();
  arrived();
  await expect(heading(page)).toHaveText("More");
  await expect(main(page)).toBeFocused();
});

test("a page is there as soon as its code is, without a wait", async ({
  page,
}) => {
  await page.clock.install();
  await page.reload();
  await expect(heading(page)).toHaveText("Street");
  // From here on no timer of the page ends.
  await page.clock.pauseAt(Date.now() + 60_000);
  await page.evaluate(() => (location.hash = "#more"));
  await expect(heading(page)).toHaveText("More");
  await page.evaluate(() => (location.hash = "#settings?section=account"));
  await expect(
    main(page).getByRole("heading", { name: "Password" }),
  ).toBeVisible();
});

test("the header has five places, the search and Add a job", async ({
  page,
}) => {
  test.skip(isPhone(page), "On a phone the places are in the dock.");
  await expect(nav(page).getByRole("link")).toHaveText([
    /^Street$/,
    /^Desk/,
    /^Jobs/,
    /^Profile$/,
    /^Settings$/,
  ]);
  const header = page.getByRole("banner");
  await expect(header.getByRole("link", { name: "Chai, home" })).toBeVisible();
  await expect(header.getByText("Saved on this computer")).toBeVisible();
  await header.getByRole("button", { name: "Search" }).click();
  const search = page.getByRole("dialog", { name: "Search" });
  await expect(search).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(search).toBeHidden();
  await header.getByRole("button", { name: "Add a job" }).click();
  await expect(page.getByRole("dialog", { name: "Add a job" })).toBeVisible();
});

/** The pot in the header with what the AI does now: a press opens its sheet. */
const aiNow = (page: Page) =>
  page
    .getByRole("banner")
    .getByRole("button", { name: /^(Claude|Codex|AI|No news from) / });

/** The playful word below the sentence, which no screen reader reads. */
const word = (page: Page) => page.locator(".ai-now .tea");

/** A high count leaves less room in the header. */
const manyJobs = (page: Page) =>
  page.route(/\/api\/v1\/jobs\?.*include_counts/, async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.counts = { ...json.counts, new: 1234, verdicts: {} };
    await route.fulfill({ response, json });
  });

const lastMinute = new Date();
lastMinute.setHours(23, 59, 0, 0);
const tenDays = new Date(Date.now() + 10 * 24 * 3_600_000).toISOString();
for (const [activity, name, now] of [
  ["checking jobs", "Claude is checking new jobs. 12 are waiting", CHECKING],
  [
    "finding names",
    "Codex is finding names for searches",
    { ...CHECKING, runs: [{ purpose: "propose_searches", program: "codex" }] },
  ],
  [
    "waiting until tonight",
    "Claude limit reached. Tries again at 23:59",
    { state: "pending_quota", resume_at: lastMinute.toISOString() },
  ],
  [
    "waiting for another day",
    `Claude limit reached. Tries again on ${nearTime(tenDays)}`,
    { state: "pending_quota", resume_at: tenDays },
  ],
  [
    "paused",
    "Claude is paused. Until chai looks for jobs again",
    { state: "automation_paused" },
  ],
  [
    "asking for help",
    "Claude needs you. It does not show the sign-in you allowed.",
    { state: "account_changed" },
  ],
] satisfies [string, string, typeof CHECKING][])
  test(`the header says what the AI does now, in one row at every width: ${activity}`, async ({
    page,
  }) => {
    test.skip(isPhone(page), "It sets every width itself.");
    await manyJobs(page);
    await showChecks(page, "judging", now);
    const saved = page.getByRole("banner").getByText("Saved on this computer");
    await page.reload();
    await expect(aiNow(page)).toHaveAccessibleName(name);
    // Only what the person has to do stands out.
    const needs = name.startsWith("Claude needs you");
    await expect(aiNow(page).locator(".say > span")).toHaveCSS(
      "text-decoration-line",
      needs ? "underline" : "none",
    );
    await expect(aiNow(page).locator(".note")).toHaveCount(needs ? 1 : 0);
    await expect(nav(page)).toContainText("1234");
    for (const width of [
      320, 359, 360, 390, 800, 869, 870, 1019, 1020, 1100, 1239, 1240, 1439,
      1440, 2880,
    ]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(aiNow(page).locator(".pot")).toBeVisible();
      const words = aiNow(page).locator(".say");
      await expect(words).toBeVisible({ visible: width >= 1240 });
      await expect(saved).toBeVisible({ visible: width >= 1440 });
      const { header, says, parts } = await page.evaluate(() => {
        const box = (part: Element) => part.getBoundingClientRect();
        return {
          header: box(document.querySelector(".ch-top")!).height,
          says: box(document.querySelector(".ai-now .say")!).height,
          parts: [...document.querySelectorAll(".ch-top :is(nav, .end) > *")]
            .map((part) => {
              // The pot can be narrower than its target of 44 px.
              const seen = part.matches(".ai-now")
                ? [...part.querySelectorAll(".pot, .say")]
                : [part];
              const boxes = seen.map(box).filter(({ width }) => width);
              return {
                left: Math.min(...boxes.map(({ left }) => left)),
                right: Math.max(...boxes.map(({ right }) => right)),
                height: Math.max(...boxes.map(({ height }) => height)),
                width: boxes.length,
                sky: part.matches(".sky"),
              };
            })
            .filter((part) => part.width),
        };
      });
      const where = `${name} at ${width}px`;
      expect(header, where).toBe(width < 700 ? 60 : 64);
      // Two lines of 19 px.
      expect(says, where).toBeCloseTo(width < 1240 ? 0 : 38.4, 0);
      parts.forEach(({ right, height }, at) => {
        expect(height, where).toBeLessThan(64);
        // Apart from what comes after it, and the last one inside the window.
        // The narrow gaps are 10, and the sun's target reaches 4 into one.
        const beside = parts[at].sky || parts[at + 1]?.sky;
        const narrow = width < 1020 && (width < 360 || width > 699);
        const apart = (narrow ? 9 : 15) - (beside ? 4 : 0);
        expect(right, `${where}, part ${at + 1}`).toBeLessThan(
          (parts[at + 1]?.left ?? width) - apart,
        );
      });
    }
  });

test("the header and its line stay in sight, and nothing hides below them", async ({
  page,
}) => {
  await showChecks(page, "judging", CHECKING);
  await page.route("**/api/v1/auth/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  await page.reload();
  await go(page, "profile");
  await settled(page);
  const header = page.getByRole("banner");
  const line = page.getByRole("status").filter({ hasText: "This is a demo" });
  const top = async (part: Locator) => (await part.boundingBox())!.y;
  const scroll = (to: number) => page.evaluate((to) => scrollTo(0, to), to);
  await scroll(600);
  if (isPhone(page)) {
    await expect(header).not.toBeInViewport();
    await expect(line).not.toBeInViewport();
    return;
  }
  expect(await top(header)).toBe(0);
  const parts = page.getByRole("navigation", { name: "Parts of my profile" });
  const end = async () => {
    const box = (await line.boundingBox())!;
    return box.y + box.height;
  };
  expect(await top(line)).toBeCloseTo(64, 0);
  expect(await top(parts)).toBeGreaterThan(await end());

  // A jump, and a step back to what is above the window.
  await parts.getByRole("link", { name: "Education" }).click();
  const education = page.getByRole("heading", { name: "Education" });
  await expect(education).toBeFocused();
  expect(await top(education)).toBeGreaterThan(await end());
  await page.keyboard.press(`Shift+${tabKey(page)}`);
  const before = main(page).locator(":focus");
  expect(await top(before)).toBeGreaterThan(await end());
  await expect(before).toBeInViewport({ ratio: 1 });

  // The header is in sight already: what gets the focus there moves no page.
  const at = () => page.evaluate(() => scrollY);
  await scroll(600);
  const add = header.getByRole("button", { name: "Add a job" });
  await add.click();
  await expect(page.getByRole("dialog", { name: "Add a job" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(add).toBeFocused();
  expect(await at()).toBe(600);
  await scroll(600);
  await parts
    .getByRole("link")
    .first()
    .evaluate((link: HTMLElement) => link.focus({ preventScroll: true }));
  await page.keyboard.press(`Shift+${tabKey(page)}`);
  await expect(line.getByRole("button", { name: "Hide" })).toBeFocused();
  expect(await at()).toBe(600);
  await page.keyboard.press(`Shift+${tabKey(page)}`);
  await expect(header.locator(":focus")).toBeVisible();
  expect(await at()).toBe(600);

  // The sheet of the pot opens below it, and stays there as the header does.
  await aiNow(page).click();
  expect(await at()).toBe(600);
  const sheet = page.getByRole("dialog", {
    name: "Claude is checking new jobs",
  });
  const pot = (await aiNow(page).boundingBox())!;
  expect(await top(sheet)).toBeCloseTo(pot.y + pot.height + 4, 0);
  await scroll(700);
  expect(await top(sheet)).toBeCloseTo(pot.y + pot.height + 4, 0);
  // In another window the pot can be elsewhere.
  await page.setViewportSize({ width: 790, height: 1000 });
  await expect(sheet).toBeHidden();
  await page.setViewportSize({ width: 1440, height: 1000 });

  // Without the line they stand right below the header.
  const room = (await top(parts)) - (await end());
  await line.getByRole("button", { name: "Hide" }).click();
  await expect.poll(() => top(parts)).toBeCloseTo(64 + room, 0);

  // A window as low as a phone on its side has no room for it.
  await page.setViewportSize({ width: 844, height: 390 });
  await scroll(600);
  await expect(header).not.toBeInViewport();
});

test("with larger letters and more room between them nothing in the header overlaps", async ({
  page,
}) => {
  test.skip(isPhone(page), "It sets every width itself.");
  await manyJobs(page);
  await showChecks(page, "judging", {
    runs: [{ ...CHECKING.runs![0], purpose: "propose_searches" }],
  });
  await page.reload();
  await expect(aiNow(page)).toBeVisible();
  await expect(nav(page)).toContainText("1234");
  for (const size of ["", "font-size: 20px !important;"]) {
    // As a person sets it who reads better with more room in a text.
    await page.evaluate((size) => {
      const more = new CSSStyleSheet();
      more.replaceSync(
        `* { ${size} line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important }`,
      );
      document.adoptedStyleSheets = [more];
    }, size);
    for (const width of [
      320, 340, 360, 390, 800, 820, 840, 869, 870, 900, 1019, 1020, 1100, 1239,
      1240, 1339, 1340, 1439, 1440, 2880,
    ]) {
      await page.setViewportSize({ width, height: 900 });
      const over = await page.evaluate(() => {
        const parts = [
          ...document.querySelectorAll(
            ".ch-top :is(.home, nav > a, .end > :not(.ai-now), .pot, .say)",
          ),
        ]
          .map((part) => ({
            name: part.textContent || part.className,
            box: part.getBoundingClientRect(),
          }))
          .filter(({ box }) => box.width);
        return parts.flatMap(({ name, box }, at) => [
          ...(box.left < 0 || box.right > innerWidth ? [name] : []),
          ...parts
            .slice(at + 1)
            .filter(
              ({ box: other }) =>
                box.left < other.right &&
                other.left < box.right &&
                box.top < other.bottom &&
                other.top < box.bottom,
            )
            .map((other) => `${name} and ${other.name}`),
        ]);
      });
      expect(over, `${width}px ${size}`).toEqual([]);
    }
  }
});

test("the sheet below the pot opens and closes by key and by press", async ({
  page,
}) => {
  const checks = await showChecks(page, "judging", CHECKING);
  await page.reload();
  const pot = aiNow(page);
  const sheet = page.getByRole("dialog", {
    name: "Claude is checking new jobs",
  });
  await pot.focus();
  await page.keyboard.press("Enter");
  await expect(sheet).toBeFocused();
  await expect(sheet).toContainText("12 waiting");
  await expect(sheet).not.toContainText((await word(page).textContent())!);
  expect(await findings(page)).toEqual([]);
  const box = (await sheet.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(16);
  expect(box.x + box.width).toBeLessThanOrEqual(
    page.viewportSize()!.width - 16,
  );
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
  await expect(pot).toBeFocused();

  // A press beside it closes it, and so does another page.
  await pot.click();
  await expect(sheet).toBeVisible();
  await page.mouse.click(5, 600);
  await expect(sheet).toBeHidden();
  await pot.click();
  await expect(sheet).toBeVisible();
  await page.evaluate(() => (location.hash = "#more"));
  await expect(heading(page)).toHaveText("More");
  await expect(sheet).toBeHidden();

  await pot.focus();
  await page.keyboard.press("Enter");
  await expect(sheet).toBeFocused();
  await page.keyboard.press(tabKey(page));
  await expect(sheet.getByRole("link", { name: "AI settings" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#settings\?section=preparation$/);
  await expect(sheet).toBeHidden();

  // What needs the person leads to its remedy.
  checks.state = "account_changed";
  await page.reload();
  await pot.click();
  const needs = page.getByRole("dialog", { name: "Claude needs you" });
  await expect(needs).toContainText(
    "It does not show the sign-in you allowed.",
  );
  await expect(
    needs.getByRole("link", { name: "Look at the account" }),
  ).toBeVisible();
});

/** Half past eleven at night, with 1,888 jobs for Codex and 82% of its week used. */
const late = new Date(2026, 11, 22, 23, 30);
const lateAt = (minutes: number) =>
  new Date(+late + minutes * 60_000).toISOString();
const busy = (
  more: Partial<Schema<"CheckProgress">> = {},
): Partial<Schema<"Matching">> => ({
  ...CHECKING,
  harness: "codex",
  waiting: 1888,
  progress: progress({
    checked_today: 312,
    goes_on: true,
    ends_at: lateAt(6 * 60),
    reading: [
      {
        job_id: "JOB-1",
        title: "Night Dispatcher",
        company: "Harbor Line",
        since: lateAt(-0.3),
      },
    ],
    ...more,
  }),
  plan: {
    held_by: null,
    short: null,
    long: {
      ...HELD.long!,
      used_percent: 82,
      until: new Date(2027, 0, 8, 2, 19).toISOString(),
      step: 70,
      asks: false,
      stops_at: 85,
      answer: "go_on",
    },
  },
});

test("the sheet says how far the checks are, and counts only while it is open", async ({
  page,
}) => {
  await page.clock.install({ time: late });
  const checks = await showChecks(page, "judging", busy());
  let reads = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/matching")) reads += 1;
  });
  await page.reload();
  await settled(page);
  const header = await aiNow(page).innerText();
  const before = reads;
  await page.clock.runFor(20_000);
  expect(reads).toBe(before);
  expect(await aiNow(page).innerText()).toBe(header);

  await aiNow(page).click();
  const sheet = page.getByRole("dialog", {
    name: "Codex is checking new jobs",
  });
  for (const text of [
    "312 checked today",
    "1,888 waiting",
    "About 6 hours left, until tomorrow around 05:30, if the plan lasts.",
    "Now: 1 agent, 1 job",
    "Night Dispatcher, Harbor Line",
    "Week: 82% used, until 8 January at 02:19",
    "The checks stop at 85%.",
  ])
    await expect(sheet).toContainText(text);
  await expect(sheet).not.toContainText("Beside it");
  const seconds = sheet.getByText(/^\d+\ss$/);
  const first = parseInt(await seconds.innerText());
  const open = reads;
  await page.clock.runFor(6_000);
  await expect
    .poll(async () => parseInt(await seconds.innerText()))
    .toBeGreaterThanOrEqual(first + 5);
  expect(reads).toBeGreaterThan(open);
  expect(await findings(page)).toEqual([]);

  // More agents need no other page.
  const [job] = checks.progress.reading;
  checks.progress.reading = [
    job,
    { ...job, job_id: "JOB-2", title: "Depot Planner", company: "" },
    { ...job, job_id: "JOB-3", title: "Night Dispatcher" },
  ];
  await page.clock.runFor(6_000);
  await expect(sheet).toContainText("Now: 3 agents, 1 job each");
  await expect(sheet).toContainText("Depot Planner");
});

test("beside a CV the header and the sheet say that the checks go on", async ({
  page,
}) => {
  await page.clock.install({ time: late });
  const checks = await showChecks(page, "judging", busy());
  checks.runs = [
    { ...CHECKING.runs![0], purpose: "make_cv", program: "claude" },
    { ...CHECKING.runs![0], program: "codex" },
  ];
  await page.reload();
  const header = "Claude is making a CV";
  await expect(aiNow(page)).toHaveAccessibleName(`${header}. The checks go on`);
  await expect(word(page)).toHaveCount(0);
  await aiNow(page).click();
  const sheet = page.getByRole("dialog", { name: header });
  for (const text of [
    "The checks go on.312 checked today",
    "Night Dispatcher, Harbor Line",
    // The plan of the checks. The pots in the header are those of the CV.
    "How much of the Codex plan is used",
    "The checks stop at 85%.",
  ])
    await expect(sheet).toContainText(text);
  await expect(sheet).not.toContainText("Beside it");

  // Between two checks it is the same, and more than one can run beside them.
  checks.runs.splice(1, 1, { ...checks.runs[0], purpose: "read_cv" });
  checks.progress.reading = [];
  await page.reload();
  await aiNow(page).click();
  await expect(sheet).toContainText("The checks go on.");
  await expect(sheet).toContainText("Beside itClaude is reading a CV.");
  await expect(sheet).not.toContainText("No check runs now");

  // Without a CV the first line is about the checks already.
  checks.runs = [];
  await page.reload();
  await aiNow(page).click();
  const alone = page.getByRole("dialog", {
    name: "Codex has 1,888 jobs to check",
  });
  await expect(alone).toContainText("About 6 hours left");
  await expect(alone).not.toContainText("No check runs now");
  await expect(alone).not.toContainText("The checks go on");
});

for (const [state, resume_at, line] of [
  [
    "pending_quota",
    lateAt(10),
    "The checks reached the Codex limit. They try again at 23:40.",
  ],
  [
    "failed",
    lateAt(5),
    "The last check got no answer. The checks try again at 23:35.",
  ],
  [
    "pending_login",
    null,
    "Codex does not check new jobs now. It is signed out.",
  ],
  ["settling", lateAt(5), "Jobs are checked again at 23:35."],
  ["off", null, "Automatic checks are off."],
] as const)
  test(`beside an answer the sheet says why no job is checked: ${state}`, async ({
    page,
  }) => {
    await page.clock.install({ time: late });
    await showChecks(page, state, {
      ...busy({ goes_on: false, ends_at: null, reading: [] }),
      runs: [{ ...CHECKING.runs![0], purpose: "chat", program: "codex" }],
      resume_at,
    });
    await page.reload();
    const header = "Codex is answering you";
    await expect(aiNow(page)).toHaveAccessibleName(new RegExp(`^${header}`));
    await aiNow(page).click();
    const sheet = page.getByRole("dialog", { name: header });
    await expect(sheet.locator("strong:first-child + p")).toHaveText(line);
    await expect(sheet).not.toContainText("The checks go on");
    await expect(
      sheet.getByRole("link", {
        name: state === "pending_login" ? "See how to sign in" : "AI settings",
      }),
    ).toBeVisible();
  });

test("the sheet reads and counts no more once it is closed, whatever closed it", async ({
  page,
}) => {
  await page.clock.install({ time: late });
  await showChecks(page, "judging", busy());
  await go(page, "jobs");
  await go(page, "today");
  await page.reload();
  let reads = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/matching")) reads += 1;
  });
  const sheet = page.locator(".ai-sheet");
  const link = sheet.getByRole("link", { name: "AI settings" });
  for (const close of [
    () => page.keyboard.press("Escape"),
    () => page.goBack(),
    () => link.click(),
  ]) {
    await aiNow(page).click();
    await expect(link).toBeVisible();
    await close();
    await expect(sheet).toBeHidden();
    await expect(link).toHaveCount(0);
    await settled(page);
    const before = reads;
    // The header reads once in this time at most, an open sheet each time.
    for (let time = 0; time < 4; time++) {
      await page.clock.runFor(6_000);
      await settled(page);
    }
    expect(reads - before).toBeLessThan(2);
  }
});

for (const [when, state, more, texts, not] of [
  [
    "too few checks give a pace",
    "judging",
    busy({ ends_at: null }),
    ["The time left is not known yet."],
    "About",
  ],
  [
    "the daily limit comes before the end",
    "judging",
    busy({ ends_at: lateAt(25), goes_on_at: lateAt(10 * 60), later: 1 }),
    [
      "The daily limit stops the checks around 23:55. They go on tomorrow at 09:30.",
    ],
    "About",
  ],
  [
    "a job is tried again after the end",
    "judging",
    busy({ ends_at: lateAt(3), later: 1 }),
    ["A few minutes left. 1 job is tried again later."],
    "About",
  ],
  [
    "the daily limit is reached",
    "daily_limit",
    {
      // After midnight nothing is checked today yet.
      ...busy({ goes_on: false, ends_at: null, reading: [], checked_today: 0 }),
      runs: [],
      used_today: 150,
      resume_at: lateAt(10 * 60),
    },
    [
      "0 checked today",
      "The daily limit is reached: 150 checks in the last 24 hours. The checks go on tomorrow at 09:30.",
    ],
    "left,",
  ],
  [
    "the last job of the day is read",
    "daily_limit",
    {
      ...busy({ goes_on: false, ends_at: null }),
      used_today: 150,
      resume_at: lateAt(10 * 60),
    },
    ["150 checks in the last 24 hours. The checks go on tomorrow at 09:30."],
    "left,",
  ],
  [
    "nothing waits",
    "nothing_waiting",
    {
      ...busy({ goes_on: false, ends_at: null, reading: [] }),
      runs: [],
      waiting: 0,
    },
    ["No new jobs to check", "312 checked today", "0 waiting"],
    "left,",
  ],
] satisfies [
  string,
  Schema<"Matching">["state"],
  Partial<Schema<"Matching">>,
  string[],
  string,
][])
  test(`the sheet names no end that cannot hold: ${when}`, async ({ page }) => {
    await page.clock.install({ time: late });
    await showChecks(page, state, more);
    await page.reload();
    await aiNow(page).click();
    const sheet = page.locator(".ai-sheet");
    for (const text of texts) await expect(sheet).toContainText(text);
    await expect(sheet).not.toContainText(not);
  });

/** The film of the working pot, and where to put it in time. */
const film = (page: Page, at?: number) =>
  page.evaluate((at) => {
    const [animation] = document
      .querySelector(".ai-now .work > img")!
      .getAnimations();
    if (animation && at !== undefined) animation.currentTime = at;
    return animation?.playState ?? "none";
  }, at);

test("the word below the pot stays for a minute and is no name of anything", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await showChecks(page, "judging", CHECKING);
  await page.reload();
  const first = (await word(page).textContent())!;
  expect(await film(page)).toBe("running");
  // The film begins again every 4 seconds, and the word stays.
  await film(page, 55_900);
  await expect
    .poll(() =>
      page.evaluate(() =>
        Number(
          document.querySelector(".ai-now .work > img")!.getAnimations()[0]
            .currentTime,
        ),
      ),
    )
    .toBeGreaterThan(56_100);
  await expect(word(page)).toHaveText(first);
  await film(page, 59_900);
  await expect(word(page)).not.toHaveText(first);
  const second = (await word(page).textContent())!;
  // As after a hidden tab: many rounds late, there is one other word.
  await film(page, 599_900);
  await expect(word(page)).not.toHaveText(second);
  const third = (await word(page).textContent())!;

  const header = await page.getByRole("banner").ariaSnapshot();
  expect(header.match(/Claude is checking new jobs/g)).toHaveLength(1);
  for (const said of [first, second, third]) expect(header).not.toContain(said);
});

test("the pot stops with every other film", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await showChecks(page, "judging", CHECKING);
  await page.reload();
  await expect(aiNow(page)).toBeVisible();
  const runs = () => film(page);
  await expect.poll(runs).toBe("running");
  // Its own sheet, another one, and somebody who writes.
  await aiNow(page).click();
  await expect.poll(runs).toBe("paused");
  await page.keyboard.press("Escape");
  await expect.poll(runs).toBe("running");
  await page.keyboard.press("n");
  const add = page.getByRole("dialog", { name: "Add a job" });
  await expect(add).toBeVisible();
  await expect.poll(runs).toBe("paused");
  await expect(word(page)).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(add).toBeHidden();
  await go(page, "settings?section=advanced");
  await expect.poll(runs).toBe("running");
  await page.getByLabel("Seconds for LinkedIn").focus();
  await expect.poll(runs).toBe("paused");

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(runs).toBe("none");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.evaluate(() => localStorage.setItem("chai-motion", "still"));
  await page.reload();
  await expect(aiNow(page)).toBeVisible();
  await expect.poll(runs).toBe("none");
});

test("the pots show how much of the plan is left, and the sheet has the numbers", async ({
  page,
}) => {
  const checks = await showChecks(page, "nothing_waiting");
  const windows = [
    { minutes: 10_080, used_percent: 41, resets_at: null },
    { minutes: 300, used_percent: 100, resets_at: null },
  ];
  const reads = await showPlan(page, windows);
  await page.reload();
  const pot = aiNow(page);
  const rests = "Claude is resting. No new jobs to check";
  await expect(pot).toHaveAccessibleName(
    `${rests}. 5 hours: 100% used. Week: 41% used`,
  );
  /** The column of the picture behind each pot: full, half, little, empty, closed. */
  const levels = () =>
    pot
      .locator(".pot > i")
      .evaluateAll((all) =>
        all.map(
          (at) =>
            -parseFloat(getComputedStyle(at).backgroundPositionX) /
            parseFloat(getComputedStyle(at.parentElement!).width) /
            (8 / 17),
        ),
      );
  /** Rounded, since a pixel of the picture can be a part of a pixel. */
  const columns = async () => (await levels()).map(Math.round);
  expect(await columns()).toEqual([3, 1]);
  await pot.click();
  const sheet = page.getByRole("dialog", { name: "Claude is resting" });
  await expect(sheet).toContainText("Top pot, 5 hours: 100% used");
  await expect(sheet).toContainText("Lower pot, week: 41% used");
  await page.keyboard.press("Escape");
  // Other pages ask nothing.
  for (const hash of ["jobs", "desk", "more"]) await go(page, hash);
  expect(reads).toEqual(["claude"]);

  windows.pop();
  await page.reload();
  await expect(pot).toHaveAccessibleName(`${rests}. Week: 41% used`);
  expect(await columns()).toEqual([1, 4]);

  windows.pop();
  await page.reload();
  await expect(pot).toHaveAccessibleName(rests);
  expect(await columns()).toEqual([4, 4]);
  await pot.click();
  await expect(sheet).toContainText(
    "How much of the Claude plan is used: not known",
  );

  // The pots are those of the program that works.
  checks.runs = [
    { ...CHECKING.runs![0], purpose: "make_cv", program: "codex" },
  ];
  await page.reload();
  await expect(pot).toHaveAccessibleName("Codex is making a CV");
  await expect.poll(() => reads.at(-1)).toBe("codex");
});

for (const [when, ...pauses] of [
  // The page asks again after a quarter of an hour, and the old number stays a while.
  ["while the next one hangs", "18:00", "20:00"],
  ["after a sleep", "08:00:00"],
])
  test(`a pot closes when its reading is old, ${when}`, async ({ page }) => {
    await page.clock.install();
    await showChecks(page, "nothing_waiting");
    await showPlan(page, [
      { minutes: 10_080, used_percent: 41, resets_at: null },
    ]);
    await page.reload();
    const pot = aiNow(page);
    const known = /Week: 41% used$/;
    await expect(pot).toHaveAccessibleName(known);
    // From now on no reading comes back.
    let hung = 0;
    await page.route("**/api/v1/ai/plan?*", () => {
      hung += 1;
    });
    for (const pause of pauses) {
      await expect(pot).toHaveAccessibleName(known);
      await page.clock.fastForward(pause);
      await expect.poll(() => hung).toBeGreaterThan(0);
    }
    await expect(pot).toHaveAccessibleName(/Week: not known$/);
  });

test("on the desk of an application a fact stands below the pot, no playful word", async ({
  page,
}) => {
  await showChecks(page, "judging", CHECKING);
  const { items } = await call(page, "/applications?limit=1");
  await go(page, `applications/${items[0].id}`);
  await page.reload();
  await expect(aiNow(page)).toContainText("12 are waiting");
  await expect(word(page)).toHaveCount(0);
});

test("without an AI there is no pot", async ({ page }) => {
  const checks = await showChecks(page, "off");
  for (const state of ["off", "providers_closed"] as const) {
    checks.state = state;
    const answer = page.waitForResponse("**/api/v1/matching");
    await page.reload();
    await answer;
    await settled(page);
    await expect(page.locator(".pot")).toHaveCount(0);
  }
});

test("the sun and the moon in the header switch between light and dark", async ({
  page,
}) => {
  const root = page.locator("html");
  const sky = page
    .getByRole("banner")
    .getByRole("button", { name: /^Switch to/ });
  if (isPhone(page)) {
    await expect(sky).toHaveCount(0); // there it stands in More, with its words
    return;
  }
  // Like the computer, until a press.
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(sky).toHaveAccessibleName("Switch to light");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(sky).toHaveAccessibleName("Switch to dark");
  // Paper is light. A header drawn again while printing does not keep the sun.
  await page.emulateMedia({ colorScheme: "dark" });
  await page.evaluate(() => dispatchEvent(new Event("beforeprint")));
  await go(page, "jobs");
  await expect(sky).toHaveAccessibleName("Switch to dark");
  await page.evaluate(() => dispatchEvent(new Event("afterprint")));
  await expect(sky).toHaveAccessibleName("Switch to light");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(sky).toHaveAccessibleName("Switch to dark");
  await sky.focus();
  await page.keyboard.press("Enter");
  await expect(root).toHaveAttribute("data-theme", "dark");
  await expect(sky).toHaveAccessibleName("Switch to light");
  await expect(sky).toHaveAttribute("title", "Switch to light");
  await expect(sky).toBeFocused();
  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await sky.click();
  await expect(root).toHaveAttribute("data-theme", "light");
  // Settings shows the choice, and leads back to the look of the computer.
  await go(page, "settings?section=account");
  const looks = page.getByRole("group", { name: "Light or dark" });
  const pressed = looks.getByRole("button", { pressed: true });
  await expect(pressed).toHaveText("Light");
  await sky.click();
  await expect(pressed).toHaveText("Dark");
  await looks.getByRole("button", { name: "Like my device" }).click();
  await expect(sky).toHaveAccessibleName("Switch to dark");
});

test("nothing says what the AI does now before chai answers, and later there is no news", async ({
  page,
}) => {
  await page.clock.install();
  let answer = () => {};
  const asked = new Promise<void>((resolve) => (answer = resolve));
  await showChecks(page, "nothing_waiting");
  await page.route("**/api/v1/matching", async (route) => {
    await asked;
    await route.fallback();
  });
  await page.reload();
  await expect(heading(page)).toHaveText("Street");
  await expect(aiNow(page)).toHaveCount(0);
  answer();
  await expect(aiNow(page)).toHaveAccessibleName(
    "Claude is resting. No new jobs to check",
  );
  await stopAnswering(page);
  await expect(aiNow(page)).toHaveAccessibleName(
    "No news from Claude. Chai does not answer",
  );
  await answersAgain(page);
  await expect(aiNow(page)).toHaveAccessibleName(
    "Claude is resting. No new jobs to check",
  );
});

test("the fire goes out when a read of the AI hangs", async ({ page }) => {
  await page.clock.install();
  // The clock of the test moves timers, but not a signal of the browser.
  await page.addInitScript(() => {
    AbortSignal.timeout = (ms) => {
      const end = new AbortController();
      setTimeout(() => end.abort(new DOMException("", "TimeoutError")), ms);
      return end.signal;
    };
  });
  await showChecks(page, "judging", CHECKING);
  await page.reload();
  const fire = page.locator(".pot.work");
  await expect(fire).toBeVisible();
  let hung = 0;
  await page.route("**/api/v1/matching", () => {
    hung += 1;
  });
  // The next read after half a minute, and two more tries.
  for (const [reads, pause] of [
    [1, 31_000],
    [2, 16_000],
    [3, 17_000],
  ]) {
    await expect(fire).toBeVisible();
    await page.clock.runFor(pause);
    await expect.poll(() => hung).toBe(reads);
  }
  await page.clock.runFor(15_000);
  await expect(fire).toHaveCount(0);
  await expect(aiNow(page)).toHaveAccessibleName(
    "No news from Claude. Chai does not answer",
  );
  await page.unroute("**/api/v1/matching");
  await showChecks(page, "judging", CHECKING);
  await page.clock.runFor(31_000);
  await expect(fire).toBeVisible();
});

test("a screen reader hears once that the AI stopped or works again, on any page", async ({
  page,
}) => {
  await page.clock.install();
  const checks = await showChecks(page, "account_changed");
  await page.reload();
  const status = page.locator(".ai-now [role=status]");
  await expect(status).toHaveText("");
  await status.evaluate((at) => {
    const heard: string[] = [];
    Object.assign(window, { heard });
    new MutationObserver(() => {
      if (at.textContent) heard.push(at.textContent);
    }).observe(at, { childList: true, characterData: true, subtree: true });
  });
  /** The next answers say this. */
  const answers = async (now: Partial<typeof checks>, name: string) => {
    await settled(page);
    Object.assign(checks, now);
    await page.clock.runFor(31_000);
    await expect(aiNow(page)).toHaveAccessibleName(name);
  };
  await answers(
    { state: "judging", ...CHECKING },
    "Claude is checking new jobs. 12 are waiting",
  );
  await answers({ waiting: 11 }, "Claude is checking new jobs. 11 are waiting");
  await answers(
    { state: "pending_quota", runs: [], resume_at: null },
    "Claude limit reached. Tries again soon",
  );
  await page.evaluate(() => (location.hash = "#more"));
  await expect(heading(page)).toHaveText("More");
  await page.clock.runFor(31_000);
  expect(
    await page.evaluate(() => (window as unknown as { heard: string[] }).heard),
  ).toEqual([
    "Claude is checking new jobs. 12 are waiting",
    "Claude limit reached. Tries again soon",
  ]);
});

test("the header says tomorrow until midnight, and then the time", async ({
  page,
}) => {
  await page.clock.install({ time: new Date(2026, 11, 22, 23, 50) });
  const resume_at = new Date(2026, 11, 23, 18, 0).toISOString();
  await showChecks(page, "daily_limit", { resume_at });
  await page.reload();
  await expect(aiNow(page)).toHaveAccessibleName(
    "Claude is resting. Goes on tomorrow",
  );
  // The answer stays the same, only the day is another one.
  await page.clock.fastForward("14:15:00");
  await expect(aiNow(page)).toHaveAccessibleName(
    "Claude is resting. Goes on at 18:00",
  );
});

test("while an AI is signed out, only its settings ask every few seconds", async ({
  page,
}) => {
  await page.clock.install();
  await showChecks(page, "pending_login");
  // A read of the page that is open already does not count.
  await page.goto("about:blank");
  let reads = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/matching")) reads += 1;
  });
  await go(page, "today");
  await expect(heading(page)).toHaveText("Street");
  await expect.poll(() => reads).toBe(1);
  await page.clock.runFor(20_000);
  await settled(page);
  expect(reads).toBe(1);
  await go(page, "settings?section=preparation");
  await expect(main(page)).toContainText("Claude Code is signed out");
  // The page says so before its own read is answered, and that starts the timer again.
  await settled(page);
  const before = reads;
  await page.clock.runFor(6_000);
  await expect.poll(() => reads).toBeGreaterThan(before);
});

test("on a phone More has a 1 and says why, while the AI needs the person", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A wide window has no dock.");
  await page.clock.install();
  const checks = await showChecks(page, "account_changed");
  const last = nav(page).getByRole("link").last();
  await page.reload();
  await expect(last).toHaveAccessibleName("1 More The AI needs you");
  await expect(last.locator("b")).toHaveText("1");
  await last.click();
  const row = main(page).getByRole("link", { name: /^AI/ });
  await expect(row).toContainText(
    "Claude needs you. It does not show the sign-in you allowed.",
  );
  expect(await findings(page)).toEqual([]);

  const needed = await row.evaluate((at) => getComputedStyle(at).background);
  for (const [state, says] of [
    ["automation_paused", "Claude is paused. Until chai looks for jobs again"],
    ["judging", "Claude has 12 jobs to check. No check runs now"],
  ] as const) {
    checks.state = state;
    await page.reload();
    await expect(row).toContainText(says);
    await expect(row).not.toHaveCSS("background", needed);
    await expect(last).toHaveAccessibleName("More");
    await expect(last.locator("b")).toHaveCount(0);
  }

  // There is no news once chai does not answer, neither here nor in the row.
  checks.state = "account_changed";
  await page.reload();
  await expect(last.locator("b")).toHaveText("1");
  await stopAnswering(page);
  await expect(last).toHaveAccessibleName("More");
  await expect(row).toContainText("No news from Claude. Chai does not answer");
});

test("the counts of the places come from the workspace", async ({ page }) => {
  const ready = (await call(page, "/applications?limit=1")).stage_counts.ready;
  const fresh = (await call(page, "/jobs?triage=new&limit=1")).total;
  const count = (hash: string) =>
    nav(page).locator(`a[href="#${hash}"]`).locator("b");
  await expect(count("desk")).toHaveText(String(ready));
  await expect(count("jobs")).toHaveText(String(fresh));
  // A new job counts at once: the frame reads again after a write.
  await page.keyboard.press("n");
  const dialog = page.getByRole("dialog", { name: "Add a job" });
  await dialog
    .getByLabel("Its address, or its whole text")
    .fill(`Counted role ${test.info().project.name}\n\nA synthetic posting.`);
  await dialog.getByRole("button", { name: "Read it" }).click();
  await dialog.getByRole("button", { name: "Keep it" }).click();
  await expect(count("jobs")).toHaveText(String(fresh + 1));
});

test("More has the other pages, light or dark, and signs out", async ({
  page,
}) => {
  const root = page.locator("html");
  await go(page, "more");
  await expect(heading(page)).toHaveText("More");
  await expect(main(page).getByRole("link")).toContainText([
    "Settings",
    "AI",
    "Where jobs come from",
    "What I look for",
    "Your data",
    "First steps",
  ]);
  const look = main(page).getByRole("group", { name: "Light or dark" });
  await look.getByRole("button", { name: "Dark" }).click();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await expect(look.getByRole("button", { name: "Dark" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await look.getByRole("button", { name: "Light" }).click();
  await expect(root).toHaveAttribute("data-theme", "light");
  // "Like my device" follows the browser.
  await page.emulateMedia({ colorScheme: "dark" });
  await look.getByRole("button", { name: "Like my device" }).click();
  await expect(root).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => localStorage.getItem("chai-look"))).toBe(
    "computer",
  );
  await page.emulateMedia({ colorScheme: "light" });
  await expect(root).toHaveAttribute("data-theme", "light");

  await main(page).getByRole("link", { name: "What I look for" }).click();
  await expect(heading(page)).toHaveText("What I look for");
  await page.goBack();
  await main(page).getByRole("button", { name: "Sign out" }).click();
  await expect(page.locator("input[name=password]")).toBeVisible();
});

test.describe("a German browser", () => {
  test.use({ locale: "de-DE" });

  test("the dashboard stays in English with or without a saved language", async ({
    page,
  }) => {
    const root = page.locator("html");
    await expect(root).toHaveAttribute("lang", "en");
    await expect(nav(page).getByRole("link", { name: "Street" })).toBeVisible();
    expect(
      await page.evaluate(() => localStorage.getItem("chai-locale")),
    ).toBeNull();

    await go(page, "settings?section=account");
    const dark = page
      .getByRole("group", { name: "Light or dark" })
      .getByRole("button", { name: "Dark" });
    await dark.click();
    await page.evaluate(() => localStorage.setItem("chai-locale", "de"));
    await page.reload();
    await expect(dark).toHaveAttribute("aria-pressed", "true");
    await expect(root).toHaveAttribute("data-theme", "dark");
    await expect(root).toHaveAttribute("lang", "en");
    await expect(page.getByRole("button", { name: "Change it" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Language" })).toHaveCount(
      0,
    );
    expect(await page.evaluate(() => localStorage.getItem("chai-locale"))).toBe(
      "de",
    );

    await go(page, "preferences");
    const languages = page.getByRole("region", { name: "Languages I speak" });
    await expect(languages.locator('option[value="German"]')).toHaveCount(1);
  });

  test.describe("signed out", () => {
    test.use({ signedIn: false });

    test("sign-in opens in English without a language choice", async ({
      page,
    }) => {
      await page.goto("/");
      await expect(heading(page)).toHaveText("Welcome back");
      await expect(page.locator("html")).toHaveAttribute("lang", "en");
      await expect(page.getByLabel("Password", { exact: true })).toBeFocused();
      await expect(page.getByRole("combobox")).toHaveCount(0);
    });
  });
});

test.describe("a time zone the server does not know", () => {
  test.use({ signedIn: false });

  for (const zone of ["Nowhere/Unknown", undefined])
    test(`keeps nobody out: ${zone ?? "none named"}`, async ({ page }) => {
      await page.addInitScript((timeZone) => {
        const { resolvedOptions } = Intl.DateTimeFormat.prototype;
        Intl.DateTimeFormat.prototype.resolvedOptions = function () {
          return { ...resolvedOptions.call(this), timeZone: timeZone! };
        };
      }, zone);
      await page.goto("/");
      const session = page.waitForRequest("**/api/v1/auth/login");
      await page
        .getByLabel("Password", { exact: true })
        .fill("synthetic-browser-password");
      await page.getByRole("button", { name: "Open the door" }).click();
      expect((await session).headers()["x-chai-time-zone"]).toBe(String(zone));
      await expect(nav(page).getByRole("link").first()).toBeVisible();
      await go(page, "applications");
      await expect(heading(page)).toHaveText("Applications");
    });
});

test("a phone: the dock with its icons and More, and the way back from a page below", async ({
  page,
}) => {
  test.skip(!isPhone(page), "The dock exists on phones.");
  const dock = nav(page);
  await expect(dock.getByRole("link")).toHaveText([
    /Street$/,
    /Desk$/,
    /Jobs$/,
    /Profile$/,
    /More$/,
  ]);
  for (const link of await dock.getByRole("link").all())
    await expect(link.locator("svg")).toHaveCount(1);
  await dock.getByRole("link", { name: "More" }).click();
  await expect(heading(page)).toHaveText("More");
  await expect(dock.getByRole("link", { name: "More" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await main(page).getByRole("link", { name: "Settings" }).click();
  await expect(heading(page)).toHaveText("AI");

  // A page one level down: its title and the way back. The dock stays.
  const [application] = (await call(page, "/applications?stage=ready&limit=1"))
    .items;
  await go(page, `applications/${application.id}`);
  await isApplication(page, application.job);
  await expect(dock).toBeVisible();
  await page.getByRole("button", { name: "Change application" }).click();
  await page.getByRole("menuitem", { name: "See the whole list" }).click();
  await expect(heading(page)).toHaveText("Applications");
  await expect(
    page.evaluate(() => document.documentElement.scrollWidth),
  ).resolves.toBeLessThanOrEqual(page.viewportSize()!.width);
});

test("g and a letter go to a place; ? shows the shortcuts; n adds a job", async ({
  page,
}) => {
  for (const [letter, title] of [
    ["j", "Jobs"],
    ["p", "Alex Morgan"],
    ["t", "Street"],
  ]) {
    await page.keyboard.press("g");
    await page.keyboard.press(letter);
    await expect(heading(page)).toHaveText(title);
  }
  await expect(page).toHaveURL(/#today$/);
  const [ready] = (
    await call(page, "/applications?stage=ready&sort=deadline&limit=1")
  ).items;
  await page.keyboard.press("g");
  await page.keyboard.press("a");
  // Desk replaces its own address as soon as it finds an application.
  await expect(page).toHaveURL(new RegExp(`#applications/${ready.id}$`));
  await isApplication(page, ready.job);
  await expect(nav(page).getByRole("link", { name: /Desk/ })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await page.keyboard.press("g");
  await page.keyboard.press("t");
  await expect(page).toHaveURL(/#today$/);
  await page.keyboard.press("?");
  const keys = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(keys).toBeVisible();
  await expect(keys.getByText("Go to Profile")).toBeVisible();
  // Inside a dialog the shortcuts rest.
  await page.keyboard.press("g");
  await page.keyboard.press("j");
  await expect(page).toHaveURL(/#today$/);
  await page.keyboard.press("Escape");
  await page.keyboard.press("n");
  const add = page.getByRole("dialog", { name: "Add a job" });
  await expect(add).toBeVisible();
  await expect(add.getByLabel("Its address, or its whole text")).toBeFocused();
  // Typing in a field is never a shortcut.
  await page.keyboard.type("g j");
  await expect(page).toHaveURL(/#today$/);
  await page.keyboard.press("Escape");
  await expect(add).toBeHidden();
});

test("g a opens the empty desk when no application is waiting", async ({
  page,
}) => {
  await page.route(/\/api\/v1\/applications\?/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  );
  await page.keyboard.press("g");
  await page.keyboard.press("a");
  await expect(heading(page)).toHaveText("Your desk is empty");
  await expect(page).toHaveURL(/#desk$/);
  await expect(nav(page).getByRole("link", { name: /Desk/ })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("a demo workspace says so on every screen until put away for the session", async ({
  page,
}) => {
  const banner = page.getByRole("status").filter({ hasText: "This is a demo" });
  // A real workspace never shows it.
  await expect(heading(page)).toBeVisible();
  await expect(banner).toHaveCount(0);
  // The session of the demo says demo: true.
  await page.route("**/api/v1/auth/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  await page.reload();
  const lifetime = "Kept until you stop the demo.";
  await expect(banner).toContainText(lifetime);
  expect(await findings(page)).toEqual([]);
  if (isPhone(page)) await go(page, "more");
  const place = isPhone(page) ? main(page) : page.getByRole("banner");
  await expect(place).toContainText(lifetime);
  await expect(place).not.toContainText("Saved on this computer");
  await go(page, "jobs");
  await expect(banner).toBeVisible();
  await banner.getByRole("button", { name: "Hide" }).click();
  await expect(banner).toHaveCount(0);
  // Hidden for the rest of the session, a reload included.
  await page.reload();
  await expect(heading(page)).toBeVisible();
  await expect(banner).toHaveCount(0);
  // A new session shows it again.
  const fresh = await page.context().newPage();
  await fresh.route("**/api/v1/auth/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  await go(fresh, "today");
  await expect(
    fresh.getByRole("status").filter({ hasText: "This is a demo" }),
  ).toBeVisible();
});

test("a job found by the search opens the job in the tab that lists it, even with New empty", async ({
  page,
}) => {
  // Everything triaged: New is empty, as for an owner who is all caught up.
  for (;;) {
    const { items } = await call(page, "/jobs?triage=new&limit=200");
    if (!items.length) break;
    await call(page, "/jobs/bulk", "POST", {
      action: "dismissed",
      reason: "Synthetic: triaged.",
      items: items.map((item: { id: string; version: number }) => ({
        id: item.id,
        expected_version: item.version,
      })),
    });
  }
  const [applied] = (await call(page, "/applications?stage=applied&limit=1"))
    .items;
  const [dismissed] = (
    await call(page, "/jobs?triage=dismissed&sort=newest&limit=1")
  ).items;
  const search = page.getByRole("dialog", { name: "Search" });
  for (const [target, section] of [
    [applied.job, "all"],
    [dismissed, "dismissed"],
  ] as const) {
    // A title no other job has, so the hit is this job.
    const { version } = await call(page, `/jobs/${target.id}`);
    const job = await call(page, `/jobs/${target.id}`, "PATCH", {
      title: `Search target ${section}`,
      expected_version: version,
    });
    await page.keyboard.press(`${mod(page)}+k`);
    await search.getByRole("combobox").fill(job.title);
    const hit = search
      .getByRole("group", { name: "Jobs" })
      .getByRole("option", { name: new RegExp(job.title) })
      .first();
    // The hit names its state, so it differs from the application's.
    await expect(hit).toContainText(
      section === "all" ? "Circled" : "Put aside",
    );
    await hit.click();
    await expect(page).toHaveURL(
      new RegExp(`#jobs\\?section=${section}&job=${job.id}$`),
    );
    await expect(heading(page)).toHaveText(job.title);
    // The list it is from stands beside it.
    if (!isPhone(page))
      await expect(
        page.locator(".beside").getByRole("link", { name: job.title }).first(),
      ).toHaveAttribute("aria-current", "true");
  }
});

test("the words in the dock stand apart on a small phone", async ({ page }) => {
  test.skip(!isPhone(page), "The dock exists on phones.");
  for (const width of [320, 360, 390]) {
    await page.setViewportSize({ width, height: 640 });
    for (const place of ["today", "desk", "jobs", "profile"]) {
      await go(page, place);
      const words = await nav(page)
        .locator("a > span:last-child")
        .evaluateAll((all) =>
          all.map((word) => {
            const { left, right } = word.getBoundingClientRect();
            return [left, right];
          }),
        );
      expect(words).toHaveLength(5);
      const edges = [0, ...words.flat(), width];
      for (let at = 0; at < edges.length; at += 2)
        expect(
          edges[at + 1] - edges[at],
          `${width}px, ${place}, before word ${at / 2 + 1}`,
        ).toBeGreaterThanOrEqual(at && at < 10 ? 4 : 0);
    }
  }
});

test("without a network chai says so, except on the computer that runs it", async ({
  page,
  context,
}) => {
  const line = page.getByText("You are offline.");
  // On its own computer every page still opens, with what it holds.
  const [source] = (await call(page, "/sources?limit=1")).items;
  const held = main(page).getByText(source.name, { exact: true }).first();
  await answerAt(page, new URL(page.url()).origin);
  await context.setOffline(true);
  expect(await page.evaluate(() => navigator.onLine)).toBe(false);
  await page.evaluate(() => (location.hash = "#sources"));
  await expect(held).toBeVisible();
  await page.reload();
  await expect(held).toBeVisible();
  await expect(line).toBeHidden();
  await context.setOffline(false);

  // The same dashboard under the name of another computer.
  await answerAt(page, "http://localhost.example.test");
  await page.goto("http://localhost.example.test/#today");
  await expect(heading(page)).toHaveText("Street");
  await expect(line).toBeHidden();
  await context.setOffline(true);
  await expect(line).toBeVisible();
  // The line with an address in it breaks and stays in the window.
  const address = (await page.locator(".ch-line code").boundingBox())!;
  expect(address.x + address.width).toBeLessThanOrEqual(
    page.viewportSize()!.width,
  );
  // A page that was not read before does not pretend to be reading.
  await page.evaluate(() => (location.hash = "#templates"));
  await expect(heading(page)).toHaveText("How my papers look");
  const later = main(page).getByText("This comes when you are back online.");
  await expect(later).toBeVisible();
  await context.setOffline(false);
  await expect(line).toBeHidden();
  await expect(later).toBeHidden();
  await expect(main(page).getByRole("article").first()).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("⌘K and / open the search: applications, jobs, places and what can be done", async ({
  page,
}) => {
  const [job] = (await call(page, "/jobs?triage=new&limit=1")).items;
  await page.keyboard.press(`${mod(page)}+k`);
  const search = page.getByRole("dialog", { name: "Search" });
  const input = search.getByRole("combobox");
  await expect(input).toBeFocused();
  // The places and what can be done at rest; the arrows pick one.
  await expect(
    search.getByRole("group", { name: "Go to" }).getByRole("option"),
  ).toHaveText(["Street", "Desk", "Jobs", "Profile", "Settings"]);
  await expect(search.locator("[aria-selected=true]")).toHaveCount(0);
  await input.fill(job.title);
  const hit = search
    .getByRole("group", { name: "Jobs" })
    .getByRole("option", { name: new RegExp(job.title) })
    .first();
  await expect(hit).toBeVisible();
  await hit.click();
  await expect(search).toBeHidden();
  await expect(page).toHaveURL(new RegExp(`#jobs\\?job=${job.id}$`));
  await expect(heading(page)).toHaveText(job.title);

  // An application by its company, opened with the keyboard.
  const [application] = (await call(page, "/applications?stage=ready&limit=1"))
    .items;
  await page.keyboard.press("Escape");
  if (!isPhone(page)) {
    // On a wide Jobs `/` searches the list; elsewhere it is chai's.
    const list = page.getByRole("searchbox", { name: "Search the ads" });
    await expect(list).toBeVisible();
    await main(page).focus();
    await page.keyboard.press("/");
    await expect(list).toBeFocused();
    await expect(search).toBeHidden();
    await page.keyboard.press("Escape");
    await page.keyboard.press("g");
    await page.keyboard.press("t");
    await expect(page).toHaveURL(/#today$/);
  }
  await main(page).focus();
  await page.keyboard.press("/");
  await expect(input).toBeFocused();
  await input.fill(application.job.title);
  await expect(
    search.getByRole("group", { name: "Applications" }).getByRole("option"),
  ).not.toHaveCount(0);
  // Move to the application with the arrows and open it.
  const applicationIndex = await search
    .getByRole("option")
    .evaluateAll(
      (all, title) =>
        all.findIndex(
          (option) =>
            option.closest("[role=group]")?.getAttribute("aria-label") ===
              "Applications" && !!option.textContent?.startsWith(title),
        ),
      application.job.title,
    );
  expect(applicationIndex).toBeGreaterThanOrEqual(0);
  for (let index = 0; index <= applicationIndex; index++)
    await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`#applications/${application.id}$`));
  await isApplication(page, application.job);

  // Enter without the arrows takes the first row: a place. Not from the page
  // of an application, whose PDF takes the focus once it is shown.
  await go(page, "more");
  await page.keyboard.press(`${mod(page)}+k`);
  await input.fill("settings");
  await page.keyboard.press("Enter");
  await expect(heading(page)).toHaveText("AI");
  await page.keyboard.press(`${mod(page)}+k`);
  for (const [word, title] of [
    ["my street", "Street"],
    ["find jobs", "Jobs"],
    ["my profile", "Profile"],
    ["my cv", "Profile"],
    ["cv", "Profile"],
    ["profile", "Profile"],
  ]) {
    await input.fill(word);
    await expect(
      search
        .getByRole("group", { name: "Go to" })
        .getByRole("option", { name: title, exact: true }),
    ).toBeVisible();
  }
  // Who looks for a CV finds the place where it is made, too.
  await input.fill("cv");
  await expect(
    search
      .getByRole("group", { name: "Go to" })
      .getByRole("option", { name: "Desk", exact: true }),
  ).toBeVisible();
  // The page of the AI answers to the names of the programs as well.
  for (const word of ["ai", "claude", "codex"]) {
    await input.fill(word);
    await expect(
      search
        .getByRole("group", { name: "Go to" })
        .getByRole("option", { name: "Settings", exact: true }),
    ).toBeVisible();
  }
  await input.fill("zzzz no such thing");
  await expect(search.getByRole("status")).toContainText("Nothing matches");
  await page.keyboard.press("Escape");
  await expect(search).toBeHidden();
});

test("a search that fails says so, and never that nothing matches", async ({
  page,
}) => {
  const reads = /\/api\/v1\/jobs\?.*q=/;
  await page.route(reads, (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
  );
  await page.keyboard.press("/");
  const search = page.getByRole("dialog", { name: "Search" });
  await search.getByRole("combobox").fill("zzzz no such thing");
  await expect(search.getByRole("alert")).toContainText(
    "Could not search everything",
  );
  await expect(search).not.toContainText("Nothing matches");
  await page.unroute(reads);
  await search.getByRole("button", { name: "Try again" }).click();
  await expect(search.getByRole("status")).toContainText("Nothing matches");
  await expect(search.getByRole("alert")).toHaveCount(0);
});

test("Add a job from the header: its text, its details, and the job opens", async ({
  page,
}) => {
  const title = `Shell added role ${test.info().project.name}`;
  await page.getByRole("button", { name: "Add a job" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Add a job" });
  const field = dialog.getByLabel("Its address, or its whole text");
  await field.fill(
    "We build synthetic data tools. You write Python every day.",
  );
  await dialog.getByRole("button", { name: "Read it" }).click();
  await dialog.getByLabel("Job title").fill(title);
  await dialog.getByLabel("Company").fill("Example Labs");
  await dialog.getByRole("button", { name: "Keep it" }).click();
  await dialog.getByRole("button", { name: "Leave it there" }).click();
  await expect(dialog).toBeHidden();
  const added = page.locator(".ch-slip").filter({ hasText: `Added ${title}.` });
  await added.getByRole("button", { name: "Open it" }).click();
  await expect(page).toHaveURL(/#jobs\?job=/);
  const id = new URL(page.url()).hash.split("job=")[1];
  const job = await call(page, `/jobs/${id}`);
  expect(job.title).toBe(title);
  expect(job.company).toBe("Example Labs");
  expect(job.posting).toContain("synthetic data tools");

  // An address already in the workspace is named before adding it again.
  const known = (await call(page, "/jobs?limit=20")).items.find(
    (item: { url: string }) => /^https?:\/\//.test(item.url),
  );
  test.skip(!known, "The seeded workspace has a job with an address.");
  await page.keyboard.press("n");
  await field.fill(known.url);
  await expect(dialog.getByText("You have this one already.")).toBeVisible();
  await dialog.getByRole("button", { name: "Open it" }).click();
  await expect(page).toHaveURL(new RegExp(`#jobs\\?.*job=${known.id}$`));
});

test("an address that names no page says so, keeps the address and leads home", async ({
  page,
}) => {
  for (const hash of ["overview", "activity?section=runs", "no-such-page"]) {
    await page.goto("/#" + hash);
    await expect(heading(page)).toHaveText("There is nothing at this address");
    await expect(page).toHaveURL(new RegExp(`#${hash.replace("?", "\\?")}$`));
  }
  await main(page).getByRole("link", { name: "Go to Street" }).click();
  await expect(heading(page)).toHaveText("Street");
  // No address at all is Street.
  await page.goto("about:blank");
  await page.goto("/");
  await expect(heading(page)).toHaveText("Street");
  await expect(page).toHaveURL(/#today$/);
});

test("a page that does not load says why, and comes back", async ({
  page,
  pageErrors,
}) => {
  let running = true;
  await page.route("**/health", (route) =>
    running ? route.continue() : route.abort(),
  );
  const chunk = "**/assets/Papers-*.js";
  await page.route(chunk, (route) => route.abort());
  await page.goto("/#templates");
  await expect(heading(page)).toHaveText("There is a new version of chai");
  await page.unroute(chunk);
  await page.getByRole("button", { name: "Load again" }).click();
  await expect(heading(page)).toHaveText("How my papers look");

  // Nothing answers: the page waits for chai and comes back by itself.
  running = false;
  await page.route(chunk, (route) => route.abort());
  await page.reload();
  await expect(heading(page)).toHaveText("Chai is not running");
  await expect(main(page)).toContainText("uv run chai");
  await page.unroute(chunk);
  running = true;
  await expect(heading(page)).toHaveText("How my papers look");
  // The aborted chunk is the page's uncaught error, on purpose.
  pageErrors.splice(0);
});

test("another device asks whether the computer is awake, and comes back", async ({
  page,
}) => {
  const origin = "http://chai.example.test";
  await page.goto("/");
  await answerAt(page, origin);
  await page.goto(`${origin}/#templates`);
  await expect(heading(page)).toHaveText("How my papers look");

  const silent = /\/(health|api\/v1\/.*)$/;
  await page.route(silent, (route) => route.abort());
  await page.reload();
  await expect(heading(page)).toHaveText("Chai cannot be reached");
  await expect(page.getByRole("main")).toContainText(
    "Is the computer that runs chai awake? Is this device in the same network?",
  );
  await expect(page.getByRole("main")).not.toContainText("terminal");
  await page.unroute(silent);
  await expect(heading(page)).toHaveText("How my papers look");
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

/** The longest line of a text on this page, in characters. */
const longestLine = (page: Page) =>
  main(page).evaluate((box) => {
    let longest = "";
    const texts = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    while (texts.nextNode()) {
      const text = texts.currentNode as Text;
      if (text.parentElement!.closest("code, textarea, option, .unseen"))
        continue;
      let line = "";
      let end = 0;
      for (const { 0: word, index } of text.data.matchAll(/\S+\s*/g)) {
        range.setStart(text, index);
        range.setEnd(text, index + word.trimEnd().length);
        const { bottom } = range.getBoundingClientRect();
        line = bottom > end ? word : line + word;
        end = bottom;
        if (line.trimEnd().length > longest.length) longest = line.trimEnd();
      }
    }
    return longest;
  });

// One test per area, so the workers share them. A page is opened once and then
// made wider step by step.
const WIDTHS = [
  360, 390, 719, 720, 768, 799, 800, 1024, 1280, 1600, 1920, 2560, 2880,
];
for (const [area, pages] of Object.entries(PAGES))
  test(`${area}: no page scrolls sideways at any width, and a wide window keeps it in the middle`, async ({
    page,
  }) => {
    // Widths are set by the test, so one project is enough: the phone's,
    // whose CI shard has fewer tests than the desktop's.
    test.skip(
      test.info().project.name !== "chromium-mobile",
      "Widths are set by the test; one project is enough.",
    );
    test.setTimeout(120000);
    for (const address of pages) {
      await page.setViewportSize({ width: WIDTHS[0], height: 900 });
      const hash = await arrive(page, address);
      await expect(page, hash).toHaveTitle(
        hash === "no-such-page" ? /^Nothing here/ : /^(?!Nothing here)/,
      );
      for (const width of area.startsWith("Desk")
        ? [320, 700, 1100, 1440, 1680, ...WIDTHS]
        : WIDTHS) {
        await page.setViewportSize({ width, height: 900 });
        await expect(page.locator("[data-waiting]")).toHaveCount(0);
        const [window_, page_, content] = await page.evaluate(async () => {
          // What a script draws again, and the pictures that come into view. One
          // outside the window may never load.
          const frame = () => new Promise(requestAnimationFrame);
          await frame();
          await frame();
          const seen = [...document.images].filter((image) => {
            const at = image.getBoundingClientRect();
            return (
              at.width &&
              at.top < innerHeight &&
              at.bottom > 0 &&
              at.left < innerWidth &&
              at.right > 0
            );
          });
          await Promise.all(
            seen.map((image) => image.decode().catch(() => {})),
          );
          await frame();
          const box = document.getElementById("content")!;
          return [
            innerWidth,
            document.documentElement.scrollWidth,
            box.scrollWidth - box.clientWidth,
          ];
        });
        expect(window_, `${hash}: the window`).toBe(width);
        expect(page_, `${hash} at ${width}px`).toBeLessThanOrEqual(width);
        expect(content, `${hash} content at ${width}px`).toBeLessThanOrEqual(0);
      }
      const [header, column] = await page.evaluate(() =>
        [
          document.querySelector(".ch-top")!,
          document.getElementById("content")!,
        ].map((box) => {
          const { paddingLeft, paddingRight } = getComputedStyle(box);
          return [paddingLeft, paddingRight].map(parseFloat);
        }),
      );
      // The papers of a desk lie side by side and have more room.
      const side =
        hash.startsWith("applications/") || hash === "desk" ? 600 : 752;
      expect(column, hash).toEqual([side, side]);
      expect(header, hash).toEqual([752, 752]);
      const line = await longestLine(page);
      expect(line.length, `${hash}: ${line}`).toBeLessThanOrEqual(80);
    }
  });

test("a page that asks one thing is a window in the middle of the wall", async ({
  page,
}) => {
  test.skip(
    test.info().project.name !== "chromium-mobile",
    "Widths are set by the test; one project is enough.",
  );
  /** At each width it is as far to the left of the middle as to the right. */
  const stands = async (half: number, hash: string) => {
    for (const width of [1440, 2880]) {
      await page.setViewportSize({ width, height: 1600 });
      const place = await main(page)
        .locator(":scope > .window")
        .evaluate((box) => {
          const { left, right, top } = box.getBoundingClientRect();
          return [left, right, top];
        });
      // From step to step it stays at the same height.
      expect(place, `${hash} at ${width}px`).toEqual([
        width / 2 - half,
        width / 2 + half,
        239,
      ]);
    }
  };
  await offerReading(page, [
    { kind: "skill", title: "Skills", skills: ["Python"] },
  ]);
  for (const address of ["profile/facts", "sources/names", "profile/import"])
    await stands(360, await arrive(page, address));
  // The old CV beside what was found needs two columns.
  await page.getByLabel("The text of your CV").fill("Skills:\nPython");
  await page.getByRole("button", { name: "Go on" }).click();
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(main(page)).toContainText("In your old CV");
  await stands(480, "what was found");
});

/** The contrast between the ring of a focused control and what it lies on. */
const ringContrast = (control: Locator, ground: string) =>
  control.evaluate((element, ground) => {
    const light = (color: string) => {
      const [r, g, b] = color
        .match(/\d+/g)!
        .map((part) => Number(part) / 255)
        .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
      return 0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05;
    };
    const ring = light(getComputedStyle(element).outlineColor);
    const under = light(
      getComputedStyle(element.closest(ground)!).backgroundColor,
    );
    return Math.max(ring, under) / Math.min(ring, under);
  }, ground);

test("the ring of the keyboard focus is seen on the header and on a slip", async ({
  page,
}) => {
  await go(page, "jobs");
  // A slip with an Undo, by the keys. It also makes the page one of a keyboard.
  await expect(page.locator("[data-job]").first()).toBeVisible();
  await page.keyboard.press("j");
  await page.keyboard.press("d");
  const slip = page.locator(".ch-slip");
  await expect(slip.getByRole("button", { name: "Undo" })).toBeVisible();
  // The slip stays while the pointer is on it.
  await slip.hover();
  const onSlip = await slip.getByRole("button").count();
  const controls = page.locator(".ch-top, .ch-slip").locator("a, button");
  let checkedOnSlip = 0;
  for (const control of await controls.filter({ visible: true }).all())
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme });
      await control.focus();
      await expect(control).toHaveCSS("outline-style", "solid");
      expect(
        await ringContrast(control, ".ch-top, .ch-slip"),
        `${await control.textContent()} in ${colorScheme}`,
      ).toBeGreaterThan(3);
      if (await control.evaluate((element) => !!element.closest(".ch-slip")))
        checkedOnSlip += 1;
    }
  expect(checkedOnSlip).toBe(2 * onSlip);
});

test("the ring is seen around the chosen tab of a desk on a phone", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A wide desk has no tabs.");
  const { items } = await call(
    page,
    "/applications?stage=ready&sort=priority&limit=1",
  );
  await go(page, `applications/${items[0].id}`);
  const chosen = page.getByRole("tab", { selected: true });
  await expect(chosen).toBeVisible();
  await page.keyboard.press("Tab");
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    await chosen.focus();
    await expect(chosen).toHaveCSS("outline-style", "solid");
    // The ring lies on the wall around the desk.
    expect(await ringContrast(chosen, ".ch-app"), colorScheme).toBeGreaterThan(
      3,
    );
  }
});
