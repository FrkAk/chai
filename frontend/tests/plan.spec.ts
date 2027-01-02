import type { Schema } from "../src/api/client";
import { test, expect, type Page } from "./fixtures";
import {
  CHECKING,
  HELD,
  program,
  showAi,
  showChecks,
  showPlan,
} from "./matching";
import {
  answerAt,
  call,
  comeBack,
  findings,
  go,
  heading,
  isPhone,
  judgedJobs,
  settled,
} from "./session";

// The line under the header that says how much of the AI plan is used, and asks
// whether job checks go on. The service is invented: nothing here has a plan.
test.beforeEach(async ({ page }) => {
  await page.clock.install({ time: new Date(2026, 11, 22, 12, 0) });
  await go(page, "more");
});

type Limit = Schema<"PlanLimit">;
type Checks = Schema<"Matching">;

/** This hour today, or on a later day. */
const at = (hour: number, days = 0) =>
  new Date(2026, 11, 22 + days, hour).toISOString();
const hours = (more: Partial<Limit> = {}): Limit => ({
  ...HELD.short!,
  until: at(18),
  ...more,
});
const week = (more: Partial<Limit> = {}): Limit => ({
  ...HELD.long!,
  until: at(9, 4),
  ...more,
});
const STOPPED = { step: 60, used_percent: 60, holds: true };

/** What the checks say with these two limits. */
function withLimits(short: Limit | null, long: Limit | null) {
  const held_by = long?.holds ? "long" : short?.holds ? "short" : null;
  return {
    state: held_by ? ("quota_reserved" as const) : ("judging" as const),
    resume_at: held_by && { short, long }[held_by]!.until,
    plan: { held_by, short, long } as Checks["plan"],
  };
}

/** A service that knows two limits and takes an answer as chai does. `sent` are the answers. */
async function showLimits(
  page: Page,
  short: Limit | null,
  long: Limit | null,
  more: Partial<Checks> = {},
) {
  const checks = await showChecks(page, "judging", {
    ...withLimits(short, long),
    ...more,
  });
  const sent = await takeAnswers(page, checks);
  await page.reload();
  await expect(heading(page)).toBeVisible();
  await settled(page);
  return { checks, sent };
}

/** Take answers for `checks` from this page. */
async function takeAnswers(page: Page, checks: Checks) {
  const sent: Schema<"LimitAnswerInput">[] = [];
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    const { limit: body, ...more } = route.request().postDataJSON() as {
      limit: Schema<"LimitAnswerInput">;
    };
    // chai refuses anything beside it.
    expect(more).toEqual({});
    sent.push(body);
    const plan = checks.plan!;
    const limit = plan[body.limit]!;
    if (body.expected_version !== limit.version)
      return route.fulfill({
        status: 409,
        json: {
          error: {
            code: "conflict",
            message: "This limit changed. Look at it again before you answer.",
            details: { id: body.limit, current_version: limit.version },
          },
        },
      });
    const next: Limit = {
      ...limit,
      asks: false,
      holds: body.answer === "stop",
      answer: body.answer,
      version: limit.version + 1,
    };
    Object.assign(
      checks,
      withLimits(
        body.limit === "short" ? next : plan.short,
        body.limit === "long" ? next : plan.long,
      ),
    );
    return route.fulfill({ json: checks });
  });
  return sent;
}

const line = (page: Page) => page.locator(".ch-line");
const button = (page: Page, name: string) =>
  line(page).getByRole("button", { name: new RegExp(`^${name}, `) });
const sheet = (page: Page) => page.locator(".ai-sheet");
const pot = (page: Page) => page.locator(".ai-now > button");
const slip = (page: Page) => page.locator(".ch-slip.at");
/** What the checks say from now on. The page reads them again by itself. */
async function hears(page: Page, checks: Checks, now: Partial<Checks>) {
  await settled(page);
  Object.assign(checks, now);
  const answer = page.waitForResponse("**/api/v1/matching");
  await page.clock.runFor(31_000);
  await answer;
  await settled(page);
}
/** Another page: what comes with a page comes now. */
async function next(page: Page, hash = "settings?section=data") {
  await page.evaluate((hash) => (location.hash = hash), hash);
  await expect(heading(page)).not.toHaveText("More");
  await settled(page);
}

const ASKED = [
  {
    what: "40% of the week",
    limits: [null, week()],
    says: "41% of this week's Claude limit is used. Chai still checks new jobs. Stop lasts until Saturday at 09:00.",
    name: "this week's Claude limit",
    buttons: [
      ["Stop", "stop", "No automatic checks before Saturday at 09:00."],
      ["Ignore", "go_on", "Chai goes on checking new jobs."],
    ],
  },
  {
    what: "60% of the week",
    limits: [null, week(STOPPED)],
    name: "this week's Claude limit",
    says: "60% of this week's Claude limit is used. No automatic checks before Saturday at 09:00. The rest is left for you.",
    buttons: [
      ["Go on", "go_on", "Chai goes on checking new jobs."],
      ["Wait", "stop", "No automatic checks before Saturday at 09:00."],
    ],
  },
  {
    what: "30% of the 5 hours",
    limits: [hours(), null],
    name: "the Claude limit for these 5 hours",
    says: "30% of the Claude limit for these 5 hours is used. No automatic checks before 18:00. The rest is left for you.",
    buttons: [
      ["Go on", "go_on", "Chai goes on checking new jobs."],
      ["Wait", "stop", "No automatic checks before 18:00."],
    ],
  },
] as const;

for (const { what, limits, says, name: about, buttons } of ASKED)
  test(`at ${what} a line under the header asks, and each answer ends it`, async ({
    page,
  }) => {
    for (const [name, answer, then] of buttons) {
      const { sent } = await showLimits(page, ...limits);
      await expect(line(page).getByRole("status")).toHaveText(says);
      await expect(line(page).getByRole("button")).toHaveText(
        buttons.map(([label]) => label),
      );
      await expect(
        line(page).getByRole("button", {
          name: `${name}, ${about}`,
          exact: true,
        }),
      ).toBeVisible();
      expect(await findings(page)).toEqual([]);
      // It moves the page down and covers nothing.
      const box = (await line(page).boundingBox())!;
      const main = (await page.locator("main#content").boundingBox())!;
      expect(main.y).toBeGreaterThanOrEqual(box.y + box.height - 0.5);

      await button(page, name).click();
      await expect(line(page)).toHaveCount(0);
      await expect(slip(page)).toContainText(then);
      const limit = limits[0] ?? limits[1]!;
      expect(sent).toEqual([
        {
          program: "claude",
          limit: limits[0] ? "short" : "long",
          until: limit.until,
          step: limit.step,
          expected_version: 0,
          answer,
        },
      ]);
      await next(page);
      await expect(line(page)).toHaveCount(0);
      await go(page, "more");
      await page.unrouteAll();
    }
  });

test("it comes with the next page, and nothing moves while one is open", async ({
  page,
}) => {
  const { checks } = await showLimits(page, null, week({ asks: false }));
  await expect(line(page)).toHaveCount(0);
  await hears(page, checks, withLimits(null, week()));
  await expect(line(page)).toHaveCount(0);
  await next(page);
  await expect(line(page)).toContainText("41% of this week's");

  // It names what was read, and more of the same is not read aloud again.
  const said = line(page).getByRole("status");
  await expect(said).toHaveAttribute("aria-live", "polite");
  const at59 = week({ used_percent: 59 });
  await hears(page, checks, withLimits(null, at59));
  await expect(line(page)).toContainText("59% of this week's");
  await expect(said).toHaveAttribute("aria-live", "off");

  // Other buttons do not take the place of these. What holds now does.
  await page.evaluate(() => scrollTo(0, 0));
  const main = page.locator("main#content");
  const { y } = (await main.boundingBox())!;
  await hears(page, checks, withLimits(null, week(STOPPED)));
  await expect(line(page).getByRole("button")).toHaveCount(0);
  await expect(line(page)).toHaveText(
    "No automatic checks before Saturday at 09:00.",
  );
  expect((await main.boundingBox())!.y).toBe(y);
  await next(page, "jobs");
  await expect(button(page, "Go on")).toBeVisible();

  // On the first page too, once somebody has begun to use it.
  let answers = () => {};
  const late = new Promise<void>((resolve) => (answers = resolve));
  await page.route("**/api/v1/matching", async (route) => {
    await late;
    await route.fallback();
  });
  await page.reload();
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.keyboard.press("Escape");
  answers();
  await expect(page.locator(".ai-now")).toBeVisible();
  await settled(page);
  await expect(line(page)).toHaveCount(0);
  await next(page, "preferences");
  await expect(line(page)).toHaveCount(1);
});

test("after Go on it asks again at 70% and holds again at 85%", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, null, week(STOPPED));
  await button(page, "Go on").click();
  await expect(line(page)).toHaveCount(0);
  const answered = { answer: "go_on", version: 1, stops_at: 85 } as const;
  await hears(
    page,
    checks,
    withLimits(null, week({ ...answered, step: 70, used_percent: 70 })),
  );
  await expect(line(page)).toHaveCount(0);
  await next(page);
  await expect(line(page)).toContainText("70% of this week's");
  await expect(button(page, "Stop")).toBeVisible();
  await hears(
    page,
    checks,
    withLimits(
      null,
      week({ ...answered, step: 85, used_percent: 95, holds: true }),
    ),
  );
  await expect(line(page)).toContainText("No automatic checks before");
  await expect(line(page).getByRole("button")).toHaveCount(0);
  await next(page, "jobs");
  await expect(line(page)).toContainText("95% of this week's");
  await button(page, "Go on").click();
  expect(sent).toMatchObject([
    { step: 60, answer: "go_on" },
    { step: 85, answer: "go_on" },
  ]);
});

test("of two limits the week asks first, and the hours with the next page", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, hours(), week());
  // The hours stop the checks meanwhile, so they do not go on.
  await expect(line(page).getByRole("status")).toHaveText(
    "41% of this week's Claude limit is used. No automatic checks before 18:00. Stop lasts until Saturday at 09:00.",
  );
  await button(page, "Ignore").click();
  await expect(slip(page)).toContainText("No automatic checks before 18:00.");
  await expect(line(page)).toHaveCount(0);
  await next(page);
  await expect(line(page)).toContainText("limit for these 5 hours is used.");
  await button(page, "Go on").click();
  await expect(slip(page)).toContainText("Chai goes on checking new jobs.");
  expect(sent.map(({ limit }) => limit)).toEqual(["long", "short"]);
  expect(checks.state).toBe("judging");
});

test("an answer in one window ends the question in the other, and a late one does no harm", async ({
  page,
  context,
}) => {
  const { checks, sent } = await showLimits(page, null, week(STOPPED));
  const other = await context.newPage();
  await other.clock.install({ time: new Date(2026, 11, 22, 12, 0) });
  await other.route("**/api/v1/matching", (route) =>
    route.fulfill({ json: checks }),
  );
  const late = await takeAnswers(other, checks);
  for (const how of ["reads it", "answers late"]) {
    Object.assign(checks, withLimits(null, week(STOPPED)));
    await page.reload();
    await other.goto("about:blank");
    await go(other, "more");
    await button(other, "Go on").focus();
    const { height } = (await line(other).boundingBox())!;
    await button(page, "Wait").click();
    await expect(line(page)).toHaveCount(0);
    if (how === "reads it") {
      await settled(other);
      await other.clock.runFor(31_000);
      // Its place stays, so nothing else comes under the hand.
      await expect(line(other)).toHaveText(
        "No automatic checks before Saturday at 09:00.",
      );
      await expect(line(other).getByRole("button")).toHaveCount(0);
      expect((await line(other).boundingBox())!.height).toBe(height);
    } else {
      await other.keyboard.press("Enter");
      // What the other window decided holds, and it is no fault.
      await expect(slip(other)).toContainText(
        "No automatic checks before Saturday at 09:00.",
      );
      await expect(other.getByRole("alert")).toHaveText("");
      await expect(line(other)).toHaveCount(0);
    }
    // The button had the focus and is gone.
    await expect(other.locator("main#content")).toBeFocused();
  }
  expect(sent.length).toBe(2);
  expect(late.length).toBe(1);
  expect(checks.plan!.long!.answer).toBe("stop");
});

test("the line keeps the place of its buttons before their code is there", async ({
  page,
}) => {
  let arrive = () => {};
  const arrived = new Promise<void>((resolve) => (arrive = resolve));
  await page.route(/\/assets\/Answers-.*\.js$/, async (route) => {
    await arrived;
    await route.continue();
  });
  await showChecks(page, "judging", withLimits(null, week(STOPPED)));
  await page.reload();
  await expect(line(page)).toContainText("60% of this week's");
  await page.evaluate(() => document.fonts.ready);
  const { height } = (await line(page).boundingBox())!;
  await expect(line(page).getByRole("button")).toHaveCount(0);
  arrive();
  await expect(line(page).getByRole("button")).toHaveText(["Go on", "Wait"]);
  expect((await line(page).boundingBox())!.height).toBe(height);
});

test("what is read after an answer counts, not the reply to it", async ({
  page,
}) => {
  const { checks } = await showLimits(page, null, week(STOPPED));
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    // Another window stops the checks before this reply is here.
    const went = { ...checks, ...withLimits(null, week({ asks: false })) };
    const stopped = { ...STOPPED, asks: false, answer: "stop", version: 2 };
    Object.assign(checks, withLimits(null, week(stopped as Partial<Limit>)));
    return route.fulfill({ json: went });
  });
  await button(page, "Go on").click();
  await expect(slip(page)).toContainText(
    "No automatic checks before Saturday at 09:00.",
  );
  await expect(line(page)).toHaveCount(0);
  await expect(pot(page)).toHaveAccessibleName(
    /^No automatic checks before Saturday/,
  );
});

test("where it is not known what holds after an answer, chai says so and offers no button", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, null, week(STOPPED));
  let fails = true;
  await page.route("**/api/v1/matching", (route) =>
    fails && route.request().method() === "GET"
      ? route.abort()
      : route.fallback(),
  );
  // Meanwhile another window said Go on. This press comes too late.
  checks.plan!.long = week({ asks: false, answer: "go_on", version: 1 });
  await button(page, "Wait").click();
  await expect(page.getByRole("alert")).toContainText(
    "Chai did not answer, so it is not known what holds now.",
  );
  await expect(line(page)).toHaveText("Chai does not answer.");
  await pot(page).click();
  await expect(sheet(page).getByRole("button")).toHaveCount(0);
  await page.keyboard.press("Escape");
  expect(sent).toMatchObject([{ answer: "stop", expected_version: 0 }]);

  fails = false;
  const now = withLimits(null, checks.plan!.long);
  await hears(page, checks, now);
  await expect(line(page)).toHaveText("Chai goes on checking new jobs.");
});

test("an answer that hangs ends by itself, and can be given again", async ({
  page,
}) => {
  // The clock of a test does not move this one.
  await page.addInitScript(() => {
    AbortSignal.timeout = (ms) => {
      const stop = new AbortController();
      setTimeout(() => stop.abort(new DOMException("", "TimeoutError")), ms);
      return stop.signal;
    };
  });
  await showLimits(page, null, week(STOPPED));
  let hangs = true;
  await page.route("**/api/v1/matching", (route) =>
    hangs && route.request().method() === "PATCH"
      ? undefined
      : route.fallback(),
  );
  await button(page, "Go on").click();
  await expect(
    line(page).getByRole("button", { name: "Saving" }),
  ).toBeVisible();
  await page.clock.runFor(16_000);
  await expect(page.getByRole("alert")).toContainText(
    "Chai did not answer. Try again.",
  );
  hangs = false;
  await button(page, "Go on").click();
  await expect(line(page)).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("after a time without a network, the question waits for a new look", async ({
  page,
  context,
}) => {
  await answerAt(page, "http://localhost.example.test");
  const { checks } = await showLimits(page, null, week(STOPPED));
  let answers = Promise.resolve();
  let arrives = () => {};
  await page.route("**/api/v1/matching", async (route) => {
    await answers;
    await route.fallback();
  });
  await page.goto("http://localhost.example.test/#more");
  const asks = line(page).filter({ hasText: "Claude limit" });
  const goOn = asks.getByRole("button", { name: /^Go on, / });
  const inSheet = sheet(page).getByRole("button");
  await expect(goOn).toBeVisible();
  await asks.evaluate((at) => at.setAttribute("data-same", ""));
  const same = page.locator("[data-same]");
  await context.setOffline(true);
  await expect(line(page).first()).toContainText("You are offline.");
  await expect(goOn).toHaveCount(0);

  for (const how of ["the same", "answered elsewhere"]) {
    await context.setOffline(true);
    if (how !== "the same")
      Object.assign(checks, withLimits(null, week({ asks: false })));
    answers = new Promise<void>((resolve) => (arrives = resolve));
    const again = page.waitForRequest("**/api/v1/matching");
    await context.setOffline(false);
    await again;
    await expect(goOn).toHaveCount(0);
    await pot(page).click();
    await expect(inSheet).toHaveCount(0);
    await page.keyboard.press("Escape");
    arrives();
    if (how === "the same") {
      await expect(goOn).toBeVisible();
      // It was heard before.
      await expect(asks.getByRole("status")).toHaveAttribute(
        "aria-live",
        "off",
      );
    } else await expect(same).toHaveText("Chai goes on checking new jobs.");
    // The region is still the one from before.
    await expect(same.getByRole("status")).toHaveCount(1);
    await expect(goOn).toHaveCount(how === "the same" ? 1 : 0);
  }
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("an answer that does not arrive leaves the question where it is", async ({
  page,
}) => {
  await showLimits(page, null, week(STOPPED));
  let fails = true;
  await page.route("**/api/v1/matching", (route) =>
    fails && route.request().method() === "PATCH"
      ? route.abort()
      : route.fallback(),
  );
  await button(page, "Go on").click();
  await expect(page.getByRole("alert")).toContainText(
    "Chai did not answer. Try again.",
  );
  await expect(line(page)).toContainText("60% of this week's");
  fails = false;
  await button(page, "Go on").click();
  await expect(line(page)).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveText("");
});

test("it is read aloud once, takes no focus and is reached by key", async ({
  page,
}) => {
  const { checks } = await showLimits(page, null, week({ asks: false }));
  const said = page.locator("header.ch-top + div [role=status]");
  await expect(said).toHaveAttribute("aria-live", "polite");
  await hears(page, checks, withLimits(null, week(STOPPED)));
  // The region was there before its words.
  await expect(said).toHaveText("");
  await next(page);
  await expect(said).toContainText("60% of this week's");
  await expect(said).toHaveAttribute("aria-live", "polite");
  await expect(page.locator("main#content")).toBeFocused();

  // An application has papers, an offer or a no: it is not asked there.
  const { items } = await call(page, "/applications?limit=1");
  await next(page, `applications/${items[0].id}`);
  await expect(line(page)).toHaveCount(0);
  await next(page);
  await expect(said).toContainText("60% of this week's");
  await expect(said).toHaveAttribute("aria-live", "off");

  // From the last button of the header the next stop is the first answer.
  await page
    .locator("header.ch-top .end > button")
    .filter({ visible: true })
    .last()
    .focus();
  await page.keyboard.press("Tab");
  await expect(button(page, "Go on")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(line(page)).toHaveCount(0);
  await expect(page.locator("main#content")).toBeFocused();
});

test("where the checks stand still anyway, nothing is asked", async ({
  page,
}) => {
  const { checks } = await showLimits(page, null, week());
  await expect(line(page)).toHaveCount(1);
  for (const state of ["automation_paused", "pending_login"] as const) {
    checks.state = state;
    await page.reload();
    await expect(page.locator(".ai-now")).toBeVisible();
    await expect(line(page)).toHaveCount(0);
  }
});

test("the sheet of the pot takes a Stop back, also while no job waits", async ({
  page,
}) => {
  await go(page, "today");
  await showPlan(page, [
    { minutes: 10_080, used_percent: 41, resets_at: at(9, 4) },
  ]);
  const short = hours({ asks: false, answer: "stop", used_percent: null });
  const { checks, sent } = await showLimits(page, short, week({ asks: false }));
  // The 5 hours are not known, so the week stays below.
  await expect(pot(page)).toHaveAccessibleName(
    "No automatic checks before 18:00. The rest is left for you. 5 hours: not known. Week: 41% used, until Saturday at 09:00",
  );
  const goOn = sheet(page).getByRole("button", { name: /^Go on, / });
  for (const state of ["quota_reserved", "nothing_waiting"] as const) {
    Object.assign(checks, withLimits(short, week({ asks: false })), { state });
    await page.reload();
    await pot(page).click();
    await expect(sheet(page)).toContainText(
      "No automatic checks before 18:00 because of the Claude limit for these 5 hours. What you start yourself still runs.",
    );
    await expect(sheet(page)).toContainText("Top pot, 5 hours: not known");
    expect(await findings(page)).toEqual([]);
    await goOn.focus();
    await page.keyboard.press("Enter");
    await expect(slip(page)).toContainText("Chai goes on checking new jobs.");
    await expect(sheet(page)).toBeHidden();
    await expect(pot(page)).toBeFocused();
    await expect(goOn).toHaveCount(0);
  }
  const back = { limit: "short", answer: "go_on", step: 30 };
  expect(sent).toMatchObject([back, back]);

  // Nothing is open any more.
  await pot(page).click();
  await expect(sheet(page)).toBeFocused();
  await expect(sheet(page).getByRole("button")).toHaveCount(0);
});

test("one press in the sheet answers one limit, the one in its sentence", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, hours(), week(STOPPED));
  const names = () =>
    sheet(page)
      .getByRole("button")
      .evaluateAll((all) => all.map((one) => one.getAttribute("aria-label")));
  await pot(page).click();
  const ofWeek = ["Go on", "Wait"].map(
    (say) => `${say}, this week's Claude limit`,
  );
  const ofHours = ["Go on", "Wait"].map(
    (say) => `${say}, the Claude limit for these 5 hours`,
  );
  await expect.poll(names).toEqual([...ofWeek, ...ofHours]);
  await sheet(page).getByRole("button", { name: ofWeek[0] }).click();
  // The hours still hold, and nothing about them is under the finger.
  await expect(slip(page)).toContainText("No automatic checks before 18:00.");
  await expect(sheet(page)).toBeHidden();
  expect(sent).toMatchObject([{ limit: "long", answer: "go_on" }]);
  expect(checks.plan!.held_by).toBe("short");
  await pot(page).click();
  await expect.poll(names).toEqual(ofHours);
});

test("an open question is in the sheet everywhere, and beside the pot for the program that works", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, null, week());
  const small = pot(page).locator("small");
  await expect(small).toHaveText("41% of the week is used");
  // Codex makes a CV the person asked for. The limit is not of Codex.
  const made = {
    ...CHECKING.runs![0],
    purpose: "make_cv",
    program: "codex",
  } as const;
  await hears(page, checks, { runs: [made] });
  await expect(pot(page)).toHaveAccessibleName(/^Codex (?!.*41%)/);
  await expect(small).not.toContainText("41%");
  // A desk with papers, an offer or a no is no place for it.
  Object.assign(checks, { runs: [] });
  await page.reload();
  await expect(small).toHaveText("41% of the week is used");
  const { items } = await call(page, "/applications?limit=1");
  await next(page, `applications/${items[0].id}`);
  await expect(line(page)).toHaveCount(0);
  await expect(small).not.toContainText("41%");
  expect(await findings(page)).toEqual([]);

  await pot(page).click();
  await expect(sheet(page)).toContainText(
    "41% of this week's Claude limit is used. Chai still checks new jobs. Stop lasts until Saturday at 09:00.",
  );
  const buttons = sheet(page).getByRole("button");
  await expect(buttons).toHaveText(["Stop", "Ignore"]);
  // What the sheet covers of the page below cannot be pressed now.
  const main = page.locator("main#content");
  await main.evaluate((below) => below.toggleAttribute("inert", true));
  expect(await findings(page)).toEqual([]);
  await main.evaluate((below) => below.toggleAttribute("inert", false));
  await buttons.first().click();
  await expect(slip(page)).toContainText(
    "No automatic checks before Saturday at 09:00.",
  );
  expect(sent).toMatchObject([{ program: "claude", answer: "stop" }]);
});

test("while the plan holds the checks, a job the person asked for is still read", async ({
  page,
}) => {
  const { checks } = await showLimits(page, null, week(STOPPED));
  const does = pot(page).locator(".say > span");
  await expect(does).toHaveText("No automatic checks before Saturday");
  await hears(page, checks, {
    ...CHECKING,
    asked: [{ job_id: "JOB-1", state: "running" }],
  });
  await expect(does).toHaveText("Claude is checking one job");
  const says =
    "60% of this week's Claude limit is used. No automatic checks before Saturday at 09:00. The rest is left for you.";
  await expect(line(page)).toContainText(says);
  await pot(page).click();
  await expect(sheet(page)).toContainText("Claude is checking one job");
  await expect(sheet(page)).toContainText(
    `${says} What you start yourself still runs.`,
  );
});

test("while the last waiting job is read, nothing says that the checks stop", async ({
  page,
}) => {
  await showLimits(page, null, week(), {
    ...CHECKING,
    state: "retry_later",
    resume_at: new Date(2026, 11, 22, 12, 10).toISOString(),
    waiting: 1,
  });
  const says =
    "41% of this week's Claude limit is used. Chai still checks new jobs. Stop lasts until Saturday at 09:00.";
  await expect(line(page).getByRole("status")).toHaveText(says);
  await pot(page).click();
  await expect(sheet(page)).toContainText("Claude is checking new jobs");
  await expect(sheet(page)).toContainText(says);
  await expect(sheet(page)).not.toContainText("No automatic checks");
});

test("a press that began on another question does nothing", async ({
  page,
}) => {
  const { checks, sent } = await showLimits(page, null, week());
  // Ignore at 40% and Go on at 60% are the same answer, but not the same thing.
  await pot(page).click();
  await sheet(page)
    .getByRole("button", { name: /^Ignore, / })
    .focus();
  await page.keyboard.down("Space");
  await hears(page, checks, withLimits(null, week(STOPPED)));
  await expect(
    sheet(page).getByRole("button", { name: /^Go on, / }),
  ).toBeVisible();
  await page.keyboard.up("Space");
  await expect(sheet(page)).toBeFocused();
  await page.keyboard.press("Escape");

  // Nor does Go on take back what another window has just said, here and in the
  // line, where nothing is left to press.
  const waits = {
    ...STOPPED,
    asks: false,
    answer: "stop",
    version: 1,
  } as const;
  await next(page);
  for (const place of ["line", "sheet"]) {
    await hears(page, checks, withLimits(null, week(STOPPED)));
    if (place === "sheet") await pot(page).click();
    const goOn = (place === "sheet" ? sheet(page) : line(page)).getByRole(
      "button",
      { name: /^Go on, / },
    );
    await goOn.focus();
    await page.keyboard.down("Space");
    await hears(page, checks, withLimits(null, week(waits)));
    // The line has nothing to press any more, and the sheet another Go on.
    await expect(goOn).toHaveCount(place === "sheet" ? 1 : 0);
    await page.keyboard.up("Space");
    await settled(page);
  }
  expect(sent).toEqual([]);
});

test("buttons whose code did not come can be loaded again", async ({
  page,
}) => {
  let fails = true;
  const code = /\/assets\/Answers[^/]*\.js$/;
  await page.route(code, (route) => (fails ? route.abort() : route.fallback()));
  const { sent } = await showLimits(page, null, week(STOPPED));
  await expect(line(page)).toContainText("60% of this week's");
  await expect(line(page).getByRole("button")).toHaveText(["Load again"]);
  fails = false;
  await line(page).getByRole("button").click();
  await expect(line(page).getByRole("button")).toHaveText(["Go on", "Wait"]);
  await expect(pot(page)).toBeVisible();
  await button(page, "Go on").click();
  await expect(line(page)).toHaveCount(0);
  expect(sent).toMatchObject([{ answer: "go_on" }]);
});

test("while one answer is on its way no other can be given, and it ends with the checks", async ({
  page,
}) => {
  await showLimits(page, hours(), week(STOPPED));
  let arrives = () => {};
  const late = new Promise<void>((resolve) => (arrives = resolve));
  await page.route("**/api/v1/matching", async (route) => {
    if (route.request().method() === "PATCH") await late;
    await route.fallback();
  });
  // Whatever else is read again meanwhile is not waited for.
  await page.route("**/api/v1/workspace", () => {});
  await expect(line(page).getByRole("button")).toHaveCount(2);
  await pot(page).click();
  const all = sheet(page).getByRole("button");
  await expect(all).toHaveCount(4);
  await all.first().click();
  await expect(all.first()).toHaveAccessibleName("Saving");
  for (const at of [1, 2, 3]) await expect(all.nth(at)).toBeDisabled();
  await expect(line(page).getByRole("button").first()).toHaveAccessibleName(
    "Saving",
  );
  await expect(line(page).getByRole("button").last()).toBeDisabled();
  arrives();
  await expect(slip(page)).toContainText("No automatic checks before 18:00.");
  await expect(sheet(page)).toBeHidden();
  await pot(page).click();
  await expect(all).toHaveCount(2);
  await expect(all.first()).toBeEnabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("where nothing is left, no button promises more", async ({ page }) => {
  await showLimits(
    page,
    null,
    week({ ...STOPPED, step: 85, used_percent: 100 }),
  );
  await expect(line(page).getByRole("status")).toHaveText(
    "This week's Claude limit is used up. No automatic checks before Saturday at 09:00.",
  );
  await expect(line(page).getByRole("button")).toHaveText(["Wait"]);
  await button(page, "Wait").click();
  await expect(line(page)).toHaveCount(0);
  await pot(page).click();
  await expect(sheet(page).getByRole("button")).toHaveCount(0);

  // While one limit is used up, the program refuses also what the person starts.
  await showLimits(
    page,
    hours({ holds: false, asks: false, step: 85, used_percent: 100 }),
    week(STOPPED),
  );
  await pot(page).click();
  await expect(sheet(page)).toContainText("60% of this week's Claude limit");
  await expect(sheet(page)).not.toContainText("What you start yourself");
});

test("it stays in the window with larger letters, down to the smallest phone", async ({
  page,
}) => {
  test.skip(isPhone(page), "It sets every width itself.");
  await showLimits(page, hours(), null);
  for (const size of ["", "font-size: 24px !important;"]) {
    await page.evaluate((size) => {
      const more = new CSSStyleSheet();
      more.replaceSync(
        `* { ${size} line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important }`,
      );
      document.adoptedStyleSheets = [more];
    }, size);
    for (const width of [320, 360, 390, 699, 700, 1024, 1440, 2880]) {
      await page.setViewportSize({ width, height: 900 });
      const boxes = await line(page).evaluate((at) =>
        [at, ...at.children].map((part) => {
          const { left, right, top, bottom } = part.getBoundingClientRect();
          return { left, right, top, bottom };
        }),
      );
      const [around, words, first, second] = boxes;
      for (const part of [words, first, second]) {
        expect(part.left, `${width}px`).toBeGreaterThanOrEqual(0);
        expect(part.right, `${width}px`).toBeLessThanOrEqual(width);
        expect(part.bottom, `${width}px`).toBeLessThanOrEqual(around.bottom);
      }
      expect(
        first.top >= words.bottom || first.left >= words.right,
        `${width}px: the buttons are beside or below the words`,
      ).toBe(true);
      if (width < 700)
        for (const part of [first, second]) {
          expect(part.bottom - part.top).toBeGreaterThanOrEqual(43.5);
          expect(part.right - part.left).toBeGreaterThanOrEqual(43.5);
        }
    }
  }
});

test("the plan question names Antigravity and sends the answer to that harness", async ({
  page,
}) => {
  const { sent } = await showLimits(page, hours(), null, {
    harness: "antigravity",
  });
  await expect(line(page).getByRole("status")).toContainText(
    "the Antigravity limit for these 5 hours",
  );
  await line(page).getByRole("button", { name: "Wait" }).press("Enter");
  await expect
    .poll(() => sent)
    .toMatchObject([{ program: "antigravity", answer: "stop" }]);
});

test("Settings answers plan limits beside their readings, including after Stop", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  const below = hours({
    holds: false,
    asks: false,
    step: null,
    used_percent: 29,
  });
  const { checks, sent } = await showLimits(page, below, week());
  await go(page, "settings");
  const plan = page.getByRole("region", {
    name: "How much of the plan is used",
  });
  const short = plan.getByRole("listitem").filter({ hasText: "5 hours:" });
  const long = plan.getByRole("listitem").filter({ hasText: "Week:" });
  const box = page.locator(".ch-trouble").filter({
    has: page.getByRole("button", { name: "Turn off", exact: true }),
  });
  const goOn = (row: typeof short) =>
    row.getByRole("button", { name: /^Go on, / });
  await expect(short).toContainText("29% used");
  await expect(short.getByRole("button")).toHaveCount(0);
  await expect(long.getByRole("button", { name: /^Ignore, / })).toBeVisible();
  await long.getByRole("button", { name: /^Stop, / }).click();
  await expect(line(page).getByRole("button")).toHaveCount(0);
  await expect(goOn(box)).toHaveClass(/ch-btn main/);
  await expect(long.getByRole("button")).toHaveCount(0);
  await goOn(box).click();
  await expect(long.getByRole("button")).toHaveCount(0);

  const letOn = week({
    ...STOPPED,
    holds: false,
    asks: false,
    answer: "go_on",
    goes_past: true,
    version: 3,
  });
  Object.assign(checks, withLimits(hours(), letOn));
  await comeBack(page);
  await expect(box).toContainText("No automatic checks before 18:00");
  await expect(plan).not.toContainText("No automatic checks before");
  await expect(goOn(box)).toHaveClass(/ch-btn main/);
  await expect(
    box.getByRole("button", { name: "Turn off", exact: true }),
  ).toHaveClass(/ch-link/);
  await expect(box.getByRole("button", { name: /^Wait, / })).toHaveCount(0);
  await expect(long.getByRole("button")).toHaveCount(0);
  await goOn(box).click();
  await expect(box.getByRole("status")).toBeFocused();
  await expect(short.getByRole("button")).toHaveCount(0);

  Object.assign(
    checks,
    withLimits(
      hours({
        used_percent: 40,
        step: 40,
        holds: false,
        answer: "go_on",
        goes_past: true,
        version: 1,
      }),
      letOn,
    ),
  );
  await comeBack(page);
  await expect(short.getByRole("button", { name: /^Ignore, / })).toBeVisible();
  await short.getByRole("button", { name: /^Stop, / }).click();
  const stopped = { ...checks.plan!.short!, used_percent: null };
  Object.assign(checks, withLimits(stopped, letOn));
  await comeBack(page);
  await expect(short).toContainText("5 hours: not known");
  await goOn(box).click();
  await expect(short.getByRole("button")).toHaveCount(0);

  Object.assign(
    checks,
    withLimits(
      hours({
        version: 3,
        step: 60,
        used_percent: 60,
        asks: false,
        answer: "stop",
      }),
      week({ ...STOPPED, version: 3 }),
    ),
  );
  await comeBack(page);
  await expect(short.getByRole("button")).toHaveCount(0);
  await expect(goOn(box)).toHaveClass(/ch-btn main/);
  await goOn(box).click();
  await expect(
    box.getByRole("button", { name: /^Go on, the Claude limit/ }),
  ).toHaveClass(/ch-btn main/);
  await expect(goOn(short)).toHaveCount(0);
  await expect(long.getByRole("button")).toHaveCount(0);

  Object.assign(checks, withLimits(null, null));
  await comeBack(page);
  await expect(plan.getByRole("button", { name: /^Go on, / })).toHaveCount(0);
  Object.assign(
    checks,
    withLimits(null, week({ ...STOPPED, used_percent: 100, step: 85 })),
    { state: "pending_quota" },
  );
  await comeBack(page);
  await expect(
    page.getByText("The limit of your plan is reached", { exact: true }),
  ).toBeVisible();
  await expect(long).toContainText("100% used");
  await expect(plan.getByRole("button", { name: /^Go on, / })).toHaveCount(0);
  expect(
    sent.map(({ limit, answer, expected_version, step }) => [
      limit,
      answer,
      expected_version,
      step,
    ]),
  ).toEqual([
    ["long", "stop", 0, 40],
    ["long", "go_on", 1, 40],
    ["short", "go_on", 0, 30],
    ["short", "stop", 1, 40],
    ["short", "go_on", 2, 40],
    ["long", "go_on", 3, 60],
  ]);
});

test("the daily stop can go on in the header or Settings", async ({ page }) => {
  await judgedJobs(page);
  const reply = await showChecks(page, "daily_limit", {
    daily_more: "1:0:150",
    used_today: 150,
    resume_at: at(11, 1),
  });
  await showAi(page, { claude: program() });
  const versions: string[] = [];
  await page.route("**/api/v1/matching/daily-more", async (route) => {
    versions.push(route.request().postDataJSON().expected_version);
    reply.state = "quota_reserved";
    reply.daily_more = null;
    reply.plan = {
      held_by: "short",
      short: hours({ until: at(18, 1) }),
      long: null,
    };
    reply.resume_at = reply.plan.short!.until;
    await route.fulfill({ json: reply });
  });
  const button = page.getByRole("button", { name: "Go on", exact: true });
  const question = page
    .getByRole("status")
    .filter({ hasText: "Go on with 150 more?" });
  await go(page, "jobs");
  await page.reload();
  await settled(page);
  await expect(button).toHaveCount(1);
  await expect(question).toBeVisible();
  await page
    .getByRole("button", { name: "Close", exact: true })
    .first()
    .click();
  await expect(button).toHaveCount(0);
  Object.assign(reply, { daily_more: "next-day", resume_at: at(11, 2) });
  await page.clock.fastForward(86_400_000);
  await comeBack(page);
  await expect(button).toHaveCount(1);
  await go(page, "settings");
  await settled(page);
  await expect(
    page.getByText(
      "It goes on by itself tomorrow at 11:00. Go on now with 150 more?",
    ),
  ).toBeVisible();
  await expect(button).toHaveClass(/ch-btn main/);
  await expect(page.getByRole("button", { name: "Turn off" })).toHaveClass(
    /ch-link/,
  );
  await expect(button).toHaveCount(1);
  await expect(
    page.getByRole("spinbutton", { name: "Checks a day" }),
  ).toHaveAttribute("max", "5000");
  await button.click();
  await expect(button).toHaveCount(0);
  expect(versions).toEqual(["next-day"]);
  Object.assign(reply, {
    used_today: 300,
    state: "daily_limit",
    daily_more: null,
    resume_at: at(11, 2),
  });
  await go(page, "settings");
  await page.reload();
  await expect(
    page.getByText(
      "It goes on by itself tomorrow at 11:00. New jobs wait in Not checked.",
    ),
  ).toBeVisible();
  await expect(button).toHaveCount(0);
  await go(page, "jobs?verdict=unchecked");
  await page.reload();
  await expect(
    page.getByText("Claude checks up to 150 a day, unless you let it go on."),
  ).toBeVisible();
  await expect(
    page.getByText("You reached 300 checks in a day.", { exact: true }),
  ).toBeVisible();
  await expect(button).toHaveCount(0);
  Object.assign(reply, { daily_more: "after-reserve", plan: null });
  await comeBack(page);
  await button.click();
  await expect(question).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /Go on, the Claude limit/ }),
  ).toBeVisible();
  expect(versions).toEqual(["next-day", "after-reserve"]);
});

test("the daily status stays in place when its button code is late or fails", async ({
  page,
}) => {
  await showChecks(page, "daily_limit", {
    daily_more: "1:0:150",
    used_today: 150,
  });
  let fail = true;
  let finish = () => {};
  const late = new Promise<void>((resolve) => {
    finish = resolve;
  });
  await page.route(/\/assets\/DailyMore[^/]*\.js$/, async (route) => {
    if (!fail) return route.fallback();
    await late;
    await route.abort();
  });
  await go(page, "jobs");
  await page.reload();
  const status = line(page).getByRole("status");
  await expect(status).toContainText(
    "Your limit of 150 checks a day is reached.",
  );
  const close = line(page).getByRole("button", { name: "Close", exact: true });
  const held = await close.boundingBox();
  expect(held).not.toBeNull();
  finish();
  const retry = line(page).getByRole("button", { name: "Load again" });
  await expect(retry).toBeVisible();
  expect(await close.boundingBox()).toEqual(held);
  await expect(status).toContainText("Go on with 150 more?");
  fail = false;
  await retry.click();
  await expect(
    line(page).getByRole("button", { name: "Go on", exact: true }),
  ).toBeVisible();
  expect(await close.boundingBox()).toEqual(held);
});
