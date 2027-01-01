import { hold } from "./ads";
import { offerReading, changeEntry, entryByTitle, review } from "./cv";
import type { Schema } from "../src/api/client";
import { test, expect, type Locator, type Page } from "./fixtures";
import { startServer, type Server } from "./server";
import { fakeDirectory, inRecovery, MANY } from "./directory";
import {
  antigravity,
  agreed,
  program,
  readWhatGoes,
  showAi,
  showChecks,
  whatGoes,
} from "./matching";
import { showProposals } from "./proposals";
import {
  answerAt,
  call,
  comeBack,
  describeSearch,
  useTheme,
  settled,
  findings,
  fitsViewport,
  go,
  heading,
  loseAnswerOf,
} from "./session";

const PASSWORD = "synthetic-browser-password";

// The way in and the first steps (#setup): AI, Your CV, You with five short
// questions, Where to look, Review. Every answer is kept at once and through an
// existing operation. The browser-test workspace is populated; each test
// starts from it. Reading a CV is tested in profile.spec.ts, the list of the
// reviewed sources in directory.spec.ts.

const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
const sheet = (page: Page) => page.getByRole("region", { name: "First steps" });
const current = (page: Page) => sheet(page).locator("[aria-current=step]");
const press = (page: Page, name: string) =>
  sheet(page).getByRole("button", { name, exact: true }).click();
const pick = (page: Page, name: RegExp) =>
  sheet(page).getByRole("radio", { name }).check();
const words = (page: Page) => page.getByLabel("In your own words");
const DOOR = "Open the door";

type Entry = Partial<Schema<"CareerEntry">>;
const CAREER_ENTRIES = /\/api\/v1\/career\/entries\?/;
/** What Profile holds, invented. Without anything all questions are asked. */
const cvHolds = (page: Page, entries: Entry[]) =>
  page.route(CAREER_ENTRIES, (route) =>
    route.fulfill({
      json: {
        items: entries.map((entry, position) => ({
          visibility: "visible",
          position,
          ...entry,
        })),
        total: entries.length,
      },
    }),
  );

/** The sentences of one part of What I look for. */
const sentences = async (page: Page, section: string) =>
  (await call(page, "/preferences")).sections
    .find((item: { section: string }) => item.section === section)
    .items.map((item: { text: string }) => item.text);

test("five short questions, each kept at once, then where to look", async ({
  page,
}) => {
  await cvHolds(page, []);
  await go(page, "setup?step=about&ask=name");
  await expect(current(page)).toHaveText("You");
  await expect(heading(page)).toHaveText("What is your name?");
  await expect(sheet(page)).toContainText("Only your name is needed.");

  // The name is the one thing that cannot be skipped.
  const name = page.getByLabel("Your name");
  await name.fill(" ");
  await press(page, "Go on");
  await expect(page.getByText("Chai needs your name.")).toBeVisible();
  await expect(name).toBeFocused();
  await name.fill("Alex Example");
  await name.press("Enter");

  await expect(heading(page)).toHaveText("What work do you look for?");
  await expect(words(page)).toBeFocused();
  expect((await call(page, "/career/profile")).name).toBe("Alex Example");
  const work = unique("Registered nurse");
  // It is one line in the sentence, however it was typed.
  await words(page).fill(` ${work.replace(" ", "\n")}`);
  await expect(sheet(page)).toContainText(
    `Chai keeps it like this: “Roles: ${work}”`,
  );
  await press(page, "There is something I rule out");
  const ruled = page.getByLabel("What do you rule out?");
  await expect(ruled).toBeFocused();
  const line = unique("Jobs that need fluent French");
  await ruled.fill(line);
  // On a phone the bar at the bottom covers what is not scrolled to yet.
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await press(page, "Go on");

  await expect(heading(page)).toHaveText("Where do you want to work?");
  await words(page).fill("Zurich or remote");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Which languages do you speak?");
  await expect(heading(page)).toBeFocused();
  expect(await sentences(page, "looking_for")).toEqual(
    expect.arrayContaining([`Roles: ${work}`, "Where: Zurich or remote"]),
  );
  expect(await sentences(page, "ruled_out")).toContain(line);

  // Any language can be kept, by its name.
  const add = page.getByLabel("Add a language");
  await add.fill("Klingon");
  await add.press("Enter");
  await expect(sheet(page)).toContainText("Chai does not know this language");
  await add.fill("Yoruba");
  await add.press("Enter");
  await expect(
    sheet(page).getByRole("button", { name: "Remove Yoruba" }),
  ).toBeVisible();
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await expect(heading(page)).toBeFocused();
  await expect(current(page)).toHaveText("You");

  // Who walks the street stays in this browser. Nobody has to choose.
  const you = page.locator(".quiet .you");
  await expect(you).toHaveAttribute("src", /\/person-(day|dawn)\.png$/);
  await expect(sheet(page).getByRole("radio")).toHaveCount(10);
  const asked: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET") asked.push(request.url());
  });
  await pick(page, /^Long black hair, green dress/);
  await expect(you).toHaveAttribute("src", /\/person-long-(day|dawn)\.png$/);
  await page.reload();
  await expect(
    sheet(page).getByRole("radio", { name: /^Long black hair/ }),
  ).toBeChecked();
  expect(asked).toEqual([]);
  await press(page, "Go on");
  await expect(page).toHaveURL(/#setup\?step=jobs$/);
  await expect(current(page)).toHaveText("Where to look");
  await expect(heading(page)).toBeFocused();
  expect(
    (await call(page, "/preferences")).settings.spoken_languages,
  ).toContain("yo");
});

test("a language that is only typed goes along with one press of Go on", async ({
  page,
}) => {
  await cvHolds(page, []);
  await go(page, "setup?step=about&ask=languages");
  await expect(heading(page)).toHaveText("Which languages do you speak?");
  const taken = sheet(page).getByRole("button", { name: /^Remove / });
  while (await taken.count()) await taken.first().click();
  await page.getByLabel("Add a language").fill("Yoruba");
  const on = sheet(page).getByRole("button", { name: "Go on" });
  // Clear of the dock of a phone.
  await on.evaluate((button) => button.scrollIntoView({ block: "center" }));
  const before = (await on.boundingBox())!;
  await page.mouse.move(before.x + 10, before.y + 10);
  await page.mouse.down();
  // The new word does not push the button away from under the finger. A
  // pressed button goes down by 2 px.
  expect((await on.boundingBox())!.y - before.y).toBeLessThanOrEqual(2);
  await page.mouse.up();
  await expect(page).toHaveURL(/#setup\?step=about&ask=who$/);
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual([
    "yo",
  ]);
});

test("a search begins with the answers, and comes back to the next step", async ({
  page,
}) => {
  await cvHolds(page, []);
  await go(page, "setup?step=about&ask=work");
  const work = unique("Electrician");
  await words(page).fill(work);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Where do you want to work?");
  await words(page).fill("Graz, Austria");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Which languages do you speak?");
  await press(page, "Skip");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await press(page, "Go on");
  await expect(
    page.getByRole("heading", { name: "Search job sites" }),
  ).toBeVisible();
  await expect(page.getByLabel("Job title", { exact: true })).toHaveValue(work);
  await expect(page.getByLabel("Place", { exact: true })).toHaveValue(
    "Graz, Austria",
  );
  await expect(page.getByLabel("Country")).toHaveValue("austria");
  if (page.viewportSize()!.width >= 1100) {
    const actions = sheet(page)
      .locator(".ch-acts")
      .filter({ hasText: "More job titles" });
    const tops = await actions.locator(".ch-link").evaluateAll((buttons) =>
      buttons.map((button) => {
        const words = document.createRange();
        words.selectNodeContents(button);
        return words.getBoundingClientRect().top;
      }),
    );
    expect(tops).toHaveLength(3);
    expect(Math.max(...tops) - Math.min(...tops)).toBeLessThanOrEqual(1);
  }
  await page.getByRole("link", { name: "More job titles" }).click();
  await expect(page.getByLabel("Job titles, one per line")).toHaveValue(work);
  await page.getByRole("link", { name: "Back to the first steps" }).click();
  await expect(heading(page)).toHaveText("Where should chai look?");
  await press(page, "Follow a company");
  const form = page.getByRole("dialog", { name: "Add a source" });
  // At a company their own title could hide a job under another name.
  await expect(form.getByLabel(/title/i).first()).toHaveValue("");
});

/** The same sheet opens from First steps and the header. */
const addSheet = (page: Page) =>
  page.getByRole("dialog", { name: "Add a job" });
const paste = (page: Page) =>
  addSheet(page).getByLabel("Its address, or its whole text");
const inAdd = (page: Page, name: string) =>
  addSheet(page).getByRole("button", { name, exact: true }).click();

/** Start with a job instead of a source. */
async function firstJob(page: Page) {
  await go(page, "setup?step=jobs");
  await sheet(page).getByText("I have one job already").click();
  await press(page, "Add a job");
}

test("one job is added here by its address", async ({ page }) => {
  await firstJob(page);
  await inAdd(page, "Read it");
  await expect(paste(page)).toBeFocused();
  const link = `https://jobs.example.test/${Date.now()}`;
  await paste(page).fill(link);
  await page.route("**/api/v1/jobs", (route) => route.abort(), { times: 1 });
  await inAdd(page, "Read it");
  await expect(addSheet(page)).toContainText("Chai did not answer.");
  await page.keyboard.press("Escape");
  await press(page, "Skip");
  await expect(current(page)).toHaveText("Review");
  await press(page, "Back");
  await sheet(page).getByText("I have one job already").click();
  await press(page, "Add a job");
  await expect(paste(page)).toHaveValue(link);
  await inAdd(page, "Read it");
  await inAdd(page, "Leave it there");
  await expect(current(page)).toHaveText("Review");
  const { items } = await call(
    page,
    `/jobs/resolve?url=${encodeURIComponent(link)}`,
  );
  expect(items).toHaveLength(1);
  await expect(
    sheet(page).getByRole("link", { name: items[0].title }),
  ).toBeVisible();
});

for (const corrected of [false, true])
  test(`replacing an ad in First steps leaves behind its company and ${corrected ? "corrected" : "suggested"} title`, async ({
    page,
  }) => {
    await firstJob(page);
    const form = addSheet(page);
    await paste(page).fill("Baker\nBake bread.");
    await inAdd(page, "Read it");
    await form.getByLabel("Company", { exact: true }).fill("Loaf");
    if (corrected) await form.getByLabel("Job title").fill("Head baker");
    await inAdd(page, "Back");
    await paste(page).fill("Painter\nPaint walls.");
    await inAdd(page, "Read it");
    await inAdd(page, "Begin with the new text");
    await expect(form.getByLabel("Job title")).toHaveValue("Painter");
    await expect(form.getByLabel("Company", { exact: true })).toHaveValue("");
    await inAdd(page, "Keep it");
    await expect(
      sheet(page).getByRole("link", { name: "Painter" }),
    ).toBeVisible();
  });

for (const [kind, url, posting] of [
  ["address", "https://example.org/ad", ""],
  ["text", "", "Baker\nBake bread."],
  ["address and text", "https://example.org/ad", "Baker\nBake bread."],
])
  test(`First steps and Add a job send the same ${kind}`, async ({ page }) => {
    // Stop before any site is read or a duplicate could be created.
    await page.route("**/api/v1/jobs", (route) => route.abort());
    for (const first of [true, false]) {
      if (first) await firstJob(page);
      else
        await page
          .getByRole("banner")
          .getByRole("button", { name: /^Add/ })
          .click();
      await paste(page).fill([url, posting].filter(Boolean).join("\n"));
      const sent = page.waitForRequest("**/api/v1/jobs");
      await inAdd(page, "Read it");
      if (posting) await inAdd(page, "Keep it");
      expect((await sent).postDataJSON()).toMatchObject({
        url,
        posting,
        title: posting ? "Baker" : "",
        company: "",
        location: "",
      });
      await expect(addSheet(page)).toContainText("Chai did not answer.");
      if (posting) await inAdd(page, "Back");
      await inAdd(page, "Cancel");
    }
  });

test("the first pasted job takes its title from the ad and keeps the details I check", async ({
  page,
}) => {
  await firstJob(page);
  const title = unique("Robotics engineer");
  const posting = title + "\nBuild and test robots for small workshops.";
  await paste(page).fill(posting);
  await inAdd(page, "Read it");
  const name = addSheet(page).getByLabel("Job title");
  await expect(addSheet(page).getByText("Check details")).toBeVisible();
  await expect(name).toHaveValue(title);
  await name.clear();
  await expect(name).toHaveValue("");
  await name.fill("Workshop " + title);
  await addSheet(page)
    .getByLabel("Company", { exact: true })
    .fill("Moonbell Works");
  await addSheet(page).getByLabel("Place", { exact: true }).fill("Munich");
  await inAdd(page, "Keep it");
  await expect(current(page)).toHaveText("Review");
  await page.reload();
  await expect(
    sheet(page).getByRole("link", { name: "Workshop " + title }),
  ).toBeVisible();
  const jobs = await call(page, `/jobs?q=${encodeURIComponent(title)}`);
  expect(jobs.items).toMatchObject([
    {
      title: "Workshop " + title,
      company: "Moonbell Works",
      location: "Munich",
    },
  ]);
});

test("a late save cannot take First steps to Review after the sheet was closed", async ({
  page,
}) => {
  await firstJob(page);
  await paste(page).fill("Baker\nBake bread.");
  await inAdd(page, "Read it");
  const pause = hold();
  await page.route("**/api/v1/jobs", async (route) => {
    const response = await route.fetch();
    await pause.held;
    await route.fulfill({ response });
  });
  const sent = page.waitForRequest("**/api/v1/jobs");
  await inAdd(page, "Keep it");
  await sent;
  await page.keyboard.press("Escape");
  await expect(addSheet(page)).toHaveCount(0);
  pause.release();
  await settled(page);
  await expect(current(page)).toHaveText("Where to look");
});

test("after a lost answer one job is added once, and a long one is not cut", async ({
  page,
}) => {
  await firstJob(page);
  const field = paste(page);
  await field.fill("a".repeat(200_001));
  await expect(addSheet(page)).toContainText("This is 1 character too long.");
  await inAdd(page, "Read it");
  await expect(field).toHaveValue("a".repeat(200_001));
  const words = unique("Synthetic ad for one more hand.");
  await field.fill(words);
  await inAdd(page, "Read it");
  await loseAnswerOf(page, "**/api/v1/jobs");
  await inAdd(page, "Keep it");
  await expect(addSheet(page).getByText(/Chai did not answer/)).toBeVisible();
  await inAdd(page, "Keep it");
  await expect(current(page)).toHaveText("Review");
  expect((await call(page, `/jobs?q=${encodeURIComponent(words)}`)).total).toBe(
    1,
  );
});

test("a template alone counts in setup without claiming it is in the profile", async ({
  page,
}) => {
  await page.route("**/api/v1/workspace/context", (route) =>
    route.fulfill({
      json: {
        profile: { name: "" },
        preferences: {},
        career: [],
        templates: [{ name: "Example CV" }],
        counts: { jobs: 0, sources: 0 },
      },
    }),
  );
  await go(page, "setup?step=cv");
  await expect(sheet(page)).toContainText(
    "You already have profile entries or templates in chai.",
  );
});

test("an old CV goes to the page that asks before anything is read", async ({
  page,
}) => {
  await offerReading(page, [{ kind: "experience", title: "Nurse" }]);
  await go(page, "setup?step=cv");
  await press(page, "Read it");
  await expect(page.getByText("There is no text yet.")).toBeVisible();
  const field = page.getByLabel("Paste its text here");
  await field.fill("Nurse at Example Clinic. ".repeat(4_001).slice(0, 100_001));
  await press(page, "Read it");
  await expect(page.getByText("This is too long.")).toBeVisible();
  await field.fill("Nurse at Example Clinic\n2021 to 2024");
  await expect(
    sheet(page).getByRole("link", { name: "Bring the file" }),
  ).toBeVisible();
  await press(page, "Read it");
  await expect(heading(page)).toHaveText("Bring in an old CV");
  await expect(
    page.getByText(/May (Claude Code|Codex) read this once/),
  ).toBeVisible();
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(
    page.getByRole("button", { name: /^Add \d+ entr/ }),
  ).toBeVisible();
  // It waits there, and the first steps say so.
  await go(page, "setup?step=cv");
  await expect(sheet(page)).toContainText("You brought one already.");
  await press(page, "Look at it");
  await expect(heading(page)).toHaveText("Bring in an old CV");
});

/** Every PATCH of the job checks. They are answered as if chai took them. */
async function permissions(page: Page) {
  const sent: unknown[] = [];
  const checks = await showChecks(page, "off");
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    const asked = route.request().postDataJSON();
    sent.push(asked);
    Object.assign(checks, {
      enabled: true,
      harness: asked.provider,
      account: asked.account,
      background: true,
      state: "nothing_waiting",
      version: checks.version + 1,
    });
    return route.fulfill({ json: checks });
  });
  return sent;
}
/** The last step, with Claude Code picked in the first. */
async function atTheEnd(page: Page) {
  await go(page, "setup?step=ai");
  await pick(page, /^Claude Code/);
  await press(page, "Go on");
  await expect(current(page)).toHaveText("Your CV");
  await go(page, "setup?step=done");
}

test("everything but the name can be skipped, and every step goes back", async ({
  page,
}) => {
  await cvHolds(page, []);
  const sent = await permissions(page);
  await showAi(page, {});
  await go(page, "setup?step=ai");
  await expect(heading(page)).toHaveText("Which AI may chai ask?");
  // Without a program the step says so, and holds nobody up.
  await expect(sheet(page)).toContainText("No AI found on this computer");
  await expect(sheet(page).getByRole("radio")).toHaveCount(0);
  for (const [button, title] of [
    ["Go on without an AI", "Your CV"],
    // The name is known here already.
    ["Later", "What work do you look for?"],
    ["Skip", "Where do you want to work?"],
    ["Skip", "Which languages do you speak?"],
    ["Skip", "Who walks your street?"],
    // Who walks the street has nothing to skip.
    ["Go on", "Where should chai look?"],
    ["Skip", "Your street is open"],
  ] as const) {
    // By keyboard, so that the focus has to be where the next step begins,
    // also when the code of that step comes later.
    await sheet(page)
      .getByRole("button", { name: button, exact: true })
      .press("Enter");
    await expect(heading(page)).toHaveText(title);
    await expect(
      sheet(page).locator(":is(h1, [data-focus]):focus"),
    ).toHaveCount(1);
  }
  await expect(sheet(page)).toContainText(
    "Without an AI you sort new jobs yourself.",
  );
  for (const title of [
    "Where should chai look?",
    "Who walks your street?",
    "Which languages do you speak?",
    "Where do you want to work?",
    "What work do you look for?",
    "What is your name?",
    "Your CV",
    "Which AI may chai ask?",
  ]) {
    await press(page, "Back");
    await expect(heading(page)).toHaveText(title);
  }
  await expect(
    sheet(page).getByRole("link", { name: "Go on tomorrow" }),
  ).toHaveAttribute("href", "#today");
  expect(sent).toEqual([]);
});

test("the first step asks for the harness, and the last one for the job checks with all that goes", async ({
  page,
}) => {
  const sent = await permissions(page);
  const login_version = "a".repeat(64);
  await showAi(page, {
    claude: program("signed_in", { login_version, permission: null }),
  });
  await go(page, "setup?step=ai");
  // The only one that is signed in is picked, which allows nothing.
  await expect(
    sheet(page).getByRole("radio", { name: /^Claude Code, by Anthropic/ }),
  ).toBeChecked();
  await expect(sheet(page)).toContainText("This sends nothing yet.");
  await expect(sheet(page)).toContainText(
    "Claude Code uses Sonnet with medium effort for job checks. For everything else it uses Opus with medium effort.",
  );
  await expect(sheet(page)).toContainText(
    "You can change the model and effort any time in Settings under AI.",
  );
  await expect(
    sheet(page).getByRole("heading", { name: "May chai use Claude Code?" }),
  ).toBeVisible();
  await expect(sheet(page)).toContainText(
    "Chai sends what each task needs: ads, your checked facts, your wishes and what you write. It goes to Anthropic, as reader@example.org.",
  );
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  const yes = page.waitForRequest((request) => request.method() === "PATCH");
  await press(page, "Use Claude Code");
  expect((await yes).postDataJSON()).toEqual({
    provider: "claude",
    allowed: true,
    account: "reader@example.org",
    login_version,
  });
  await expect(current(page)).toHaveText("Your CV");
  await press(page, "Back");
  await expect(
    sheet(page).getByRole("button", { name: "Go on", exact: true }),
  ).toBeVisible();
  await go(page, "setup?step=done");
  await expect(sheet(page)).toContainText(
    "Claude Code checks no new jobs yet.",
  );
  const allow = await readWhatGoes(page);
  await expect(whatGoes(page)).toContainText("Goes to Anthropic");
  await expect(
    whatGoes(page).getByRole("heading", { name: "Your background" }),
  ).toBeVisible();
  await expect(allow).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  expect(sent).toEqual([]);
  await allow.press("Enter");
  await expect(whatGoes(page)).toHaveCount(0);
  expect(sent).toEqual([
    {
      expected_version: 1,
      enabled: true,
      allowed: true,
      provider: "claude",
      account: "reader@example.org",
      login_version,
      daily_limit: 150,
      agreed: { ...(await agreed(page)), facts: [], without: [] },
    },
  ]);
  // It is not asked for twice, and the reading goes on at how it stands.
  await expect(page.locator(":focus")).toContainText(
    "Claude Code reads new ads",
  );
  await expect(page.getByRole("button", { name: "See what goes" })).toHaveCount(
    0,
  );
  await go(page, "setup?step=ai");
  await expect(sheet(page)).toContainText("may check new jobs already.");
  await expect(sheet(page).getByRole("radio", { name: /^No AI/ })).toHaveCount(
    0,
  );
});

test("of two programs none is picked", async ({ page }) => {
  const sent = await permissions(page);
  await showAi(page, {
    claude: program(),
    codex: program("signed_in", { account: "work@example.org" }),
  });
  await go(page, "setup?step=ai");
  for (const one of await sheet(page).getByRole("radio").all())
    await expect(one).not.toBeChecked();
  await press(page, "Go on");
  await expect(page.getByRole("alert").first()).toContainText(
    "Pick one first.",
  );
  await expect(current(page)).toHaveText("AI");
  await pick(page, /^Codex/);
  await expect(sheet(page)).toContainText("This sends nothing yet.");
  await pick(page, /^No AI for now/);
  await press(page, "Go on without an AI");
  await expect(current(page)).toHaveText("Your CV");
  // The answer is there on the way back.
  await press(page, "Back");
  await expect(
    sheet(page).getByRole("radio", { name: /^No AI for now/ }),
  ).toBeChecked();
  expect(sent).toEqual([]);
});

test("a permission that chai did not take is asked for again", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await showChecks(page, "off");
  await page.route("**/api/v1/matching", (route) =>
    route.request().method() === "PATCH" ? route.abort() : route.fallback(),
  );
  await atTheEnd(page);
  const allow = await readWhatGoes(page);
  await allow.press("Enter");
  await expect(page.locator(".ch-slip")).toContainText("Chai did not answer.");
  await expect(allow).toBeVisible();
});

for (const [what, change] of [
  [
    "chai was paused meanwhile",
    (page: Page) =>
      page.route("**/api/v1/automation", (route) =>
        route.fulfill({ json: { paused: true, recovery: null } }),
      ),
  ],
  [
    "chai could not look again",
    (page: Page) => page.route(/\/api\/v1\/ai(\?|$)/, (route) => route.abort()),
  ],
] as const)
  test(`what cannot be allowed any more has no button: ${what}`, async ({
    page,
  }) => {
    await page.clock.install();
    const sent = await permissions(page);
    await showAi(page, { claude: program() });
    await atTheEnd(page);
    const allow = await readWhatGoes(page);
    await expect(allow).toBeVisible();
    await change(page);
    await comeBack(page);
    // What fails is tried two times more.
    await expect(async () => {
      await page.clock.runFor(1_000);
      await expect(allow).toHaveCount(0, { timeout: 200 });
    }).toPass();
    expect(sent).toEqual([]);
  });

test("a program that is signed out says what helps, and holds nobody up", async ({
  page,
}) => {
  const sent = await permissions(page);
  const programs = await showAi(page, { claude: program("signed_out") });
  await go(page, "setup?step=ai");
  await expect(sheet(page)).toContainText("Claude Code is signed out");
  await expect(sheet(page)).toContainText("claude auth login");
  await pick(page, /^Claude Code/);
  await expect(sheet(page)).not.toContainText("model and effort");
  const next = sheet(page).getByText("This sends nothing yet.");
  await expect(next).toHaveCount(0);
  // Once it is signed in, the help is gone and the focus is at the question.
  programs.claude = program();
  await sheet(page).getByRole("button", { name: "Look again" }).press("Enter");
  await expect(next).toBeVisible();
  await expect(heading(page)).toBeFocused();
  programs.claude = program("signed_out");
  await page.reload();
  await pick(page, /^Claude Code/);
  await press(page, "Go on");
  await expect(current(page)).toHaveText("Your CV");
  expect(sent).toEqual([]);
});

test("without an answer about the AI the first steps go on", async ({
  page,
}) => {
  await page.route(/\/api\/v1\/ai(\?|$)/, (route) => route.abort());
  await go(page, "setup?step=ai");
  await expect(sheet(page)).toContainText("Could not see which AI is here");
  await press(page, "Go on");
  await expect(current(page)).toHaveText("Your CV");
  // Nobody said "No AI for now".
  await expect(sheet(page)).toContainText(
    "A connected harness can read your CV.",
  );
});

test("a slow look for the AI holds nobody up, and says nothing for them", async ({
  page,
}) => {
  await showChecks(page, "off");
  await page.route(/\/api\/v1\/ai(\?|$)/, () => {});
  await go(page, "setup?step=ai");
  await expect(sheet(page)).toContainText("Looking for the AI");
  await press(page, "Go on");
  await expect(current(page)).toHaveText("Your CV");
  // It was not "No AI for now".
  await expect(sheet(page)).toContainText(
    "A connected harness can read your CV.",
  );
});

test("the AI that was picked is proposed for the names of searches", async ({
  page,
}) => {
  await showProposals(page);
  await showAi(page);
  await showChecks(page, "off");
  await go(page, "setup?step=ai");
  await pick(page, /^Codex/);
  await press(page, "Go on");
  await go(page, "sources/names?from=setup");
  await page.getByRole("button", { name: "Find names of my work" }).click();
  const question = page.getByRole("dialog");
  await expect(question).toContainText("May chai send this to OpenAI?");
  await expect(question).toContainText("signed in as reader@example.org");
  await expect(question.getByRole("radio")).toHaveCount(0);
  // Another one is one quiet press away, and the focus goes to the list.
  await question.getByRole("button", { name: "Ask another AI" }).press("Enter");
  await expect(question.getByRole("radio", { name: /^Codex/ })).toBeFocused();
});

test("in a narrow window only the step of now has its name", async ({
  page,
}) => {
  await showAi(page);
  await showChecks(page, "off");
  for (const [width, colorScheme] of [
    [320, "dark"],
    [360, "light"],
    [390, "light"],
  ] as const) {
    await page.setViewportSize({ width, height: 700 });
    await page.emulateMedia({ colorScheme });
    for (const [step, name] of [
      ["ai", "AI"],
      ["cv", "Your CV"],
      ["about&ask=name", "You"],
      ["jobs", "Where to look"],
      ["done", "Review"],
    ]) {
      await go(page, `setup?step=${step}`);
      await expect(current(page)).toHaveText(name);
      await expect(
        sheet(page).getByLabel("Steps").getByRole("listitem"),
      ).toHaveText(["AI", "Your CV", "You", "Where to look", "Review"]);
      // No name runs over its neighbor or out of the sheet.
      expect(
        await sheet(page)
          .getByLabel("Steps")
          .evaluate((bar) => {
            const names = [...bar.children].map((item) => {
              const words = document.createRange();
              words.selectNodeContents(item);
              return words.getBoundingClientRect();
            });
            const shown = names.filter(({ width }) => width > 0);
            return shown.every(
              ({ right }, at) =>
                right <=
                (shown[at + 1]?.left ?? bar.getBoundingClientRect().right) + 1,
            );
          }),
      ).toBe(true);
      expect(await findings(page)).toEqual([]);
      await fitsViewport(page);
    }
  }
});

/** The dates of a job, from a year on and to another one or to now. */
const from = (start: string, end?: string) => ({
  kind: "period",
  start,
  end,
  current: !end,
});
/** The service sends the newest first. */
const CV: Entry[] = [
  { kind: "experience", title: "Nurse, night shift", dates: from("2021") },
  { kind: "experience", title: "Ward nurse", dates: from("2018", "2021") },
  {
    kind: "experience",
    title: "Support technician",
    dates: from("2014", "2016"),
  },
  { kind: "experience", title: "Hidden job", visibility: "hidden" },
  { kind: "language", title: "Deutsch" },
  { kind: "language", title: "English (C1)" },
  { kind: "language", title: "Klingon" },
];
/** A workspace with that CV, in which nothing is answered but the name. */
async function withCv(page: Page, spoken: string[] = []) {
  await cvHolds(page, CV);
  await go(page, "today");
  await call(page, "/career/profile", "PATCH", {
    name: "Alex Example",
    location: "8010 Graz, Austria",
    expected_version: (await call(page, "/career/profile")).version,
  });
  await call(page, "/settings", "PATCH", {
    spoken_languages: spoken,
    expected_version: (await call(page, "/preferences")).settings.version,
  });
  // Languages are part of what is looked for: they raise its version, too.
  const { sections } = await call(page, "/preferences");
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: sections.find(
      ({ section }: { section: string }) => section === "looking_for",
    ).version,
    items: [],
  });
  await page.goto("about:blank");
}
const chips = (page: Page) =>
  sheet(page).getByRole("button", { name: /^Remove / });
const job = (page: Page, name: RegExp) =>
  sheet(page).getByRole("checkbox", { name });

test("with a CV three questions are left, and nothing is kept without Go on", async ({
  page,
}) => {
  await withCv(page);
  const kept: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET") kept.push(request.url());
  });
  await go(page, "setup?step=about");
  await expect(heading(page)).toHaveText("Is this right?");
  await expect(sheet(page)).toContainText("Chai has this name for you.");
  await expect(sheet(page)).toContainText("Question 1 of 4");
  await expect(page.getByLabel("Your name")).toHaveValue("Alex Example");
  const named = sheet(page).getByRole("group", {
    name: "Your profile names these",
  });
  await expect(named.locator("label")).toHaveText([
    "German “Deutsch”",
    "English “English (C1)”",
  ]);
  for (const box of await named.getByRole("checkbox").all())
    await expect(box).not.toBeChecked();
  await expect(sheet(page)).toContainText(
    "Your profile also says “Klingon”. Add below what is missing.",
  );
  await expect(chips(page)).toHaveCount(0);
  // It is only shown: also this browser keeps nothing before it is touched.
  expect(
    await page.evaluate(() =>
      Object.keys(localStorage).filter((key) => key.includes("first-steps:")),
    ),
  ).toEqual([]);
  // Who goes on from the name does not pass the languages unseen.
  await page.getByLabel("Your name").press("Enter");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "No language is ticked or added yet.",
  );
  await expect(job(page, /^German/)).toBeFocused();
  expect(kept).toEqual([]);
  await page.keyboard.press("Space");
  await expect(sheet(page).getByRole("alert")).toHaveCount(0);
  await page.getByLabel("Add a language").fill("Turkish");
  await page.getByLabel("Add a language").press("Enter");
  await expect(chips(page)).toHaveCount(1);
  // Typed instead of ticked it is the same answer.
  await page.getByLabel("Add a language").fill("English");
  await page.getByLabel("Add a language").press("Enter");
  await expect(job(page, /^English/)).toBeChecked();
  await job(page, /^English/).uncheck();
  // Loading the page again in the middle loses nothing and keeps nothing.
  await page.reload();
  await expect(job(page, /^German/)).toBeChecked();
  await expect(job(page, /^English/)).not.toBeChecked();
  await expect(chips(page)).toHaveAccessibleName("Remove Turkish");
  expect(kept).toEqual([]);
  await sheet(page).getByRole("button", { name: "Go on" }).press("Enter");

  // The past jobs, the newest first and none ticked. The question comes first.
  await expect(heading(page)).toHaveText("What work do you look for?");
  await expect(heading(page)).toBeFocused();
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual([
    "de",
    "tr",
  ]);
  const jobs = sheet(page).getByRole("group", { name: "You worked as these." });
  await expect(jobs.locator("label")).toHaveText([
    "Nurse, night shift 2021 to now",
    "Ward nurse 2018 to 2021",
    "Support technician 2014 to 2016",
  ]);
  for (const box of await jobs.getByRole("checkbox").all())
    await expect(box).not.toBeChecked();
  await page.keyboard.press("Tab");
  await expect(job(page, /^Nurse, night shift/)).toBeFocused();
  await page.keyboard.press("Space");
  await job(page, /^Ward nurse/).check();
  await job(page, /^Ward nurse/).uncheck();
  await page
    .getByLabel("Other work you look for, in your own words")
    .fill("Paramedic, nurse, night shift");
  await expect(sheet(page)).toContainText(
    "Chai keeps it like this: “Roles: Nurse, night shift, Paramedic”",
  );
  // Loading the page again in the middle loses nothing and keeps nothing.
  await page.reload();
  await expect(job(page, /^Nurse, night shift/)).toBeChecked();
  await expect(page.getByLabel(/^Other work/)).toHaveValue("Paramedic");
  expect(await sentences(page, "looking_for")).toEqual([]);
  await press(page, "Go on");

  // The town is offered and never filled in.
  await expect(heading(page)).toHaveText("Where do you want to work?");
  expect(await sentences(page, "looking_for")).toEqual([
    "Roles: Nurse, night shift, Paramedic",
  ]);
  await expect(words(page)).toHaveValue("");
  await expect(sheet(page)).toContainText("You live in Graz.");
  await expect(
    sheet(page).getByRole("button", { name: "Yes, Austria" }),
  ).toBeVisible();
  await words(page).fill("remote");
  await sheet(page).getByRole("button", { name: "Put it in" }).press("Enter");
  await expect(words(page)).toHaveValue("Graz, remote");
  await expect(words(page)).toBeFocused();
  await expect(sheet(page)).not.toContainText("You live in");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await expect(sheet(page)).toContainText("Question 4 of 4.");

  // And back: every answer stands where it was given.
  await press(page, "Back");
  await expect(words(page)).toHaveValue("Graz, remote");
  await press(page, "Back");
  await expect(job(page, /^Nurse, night shift/)).toBeChecked();
  await expect(job(page, /^Ward nurse/)).not.toBeChecked();
  await expect(page.getByLabel(/^Other work/)).toHaveValue("Paramedic");
  await press(page, "Back");
  await expect(heading(page)).toHaveText("Is this right?");
  await expect(job(page, /^German/)).toBeChecked();
  await expect(job(page, /^English/)).not.toBeChecked();
  await expect(chips(page)).toHaveAccessibleName("Remove Turkish");
  // An address of the fourth question of before leads here, too.
  await go(page, "setup?step=about&ask=languages");
  await expect(heading(page)).toHaveText("Is this right?");
});

test("an answer that is there is not replaced by the CV", async ({ page }) => {
  await withCv(page, ["fr", "de"]);
  await go(page, "setup?step=about&ask=name");
  await expect(job(page, /^German/)).toBeChecked();
  await expect(job(page, /^English/)).not.toBeChecked();
  await expect(chips(page)).toHaveAccessibleName("Remove French");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("What work do you look for?");
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual([
    "fr",
    "de",
  ]);
});

test("who speaks none of the languages goes on with a second press", async ({
  page,
}) => {
  await withCv(page);
  await go(page, "setup?step=about&ask=name");
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "No language is ticked or added yet.",
  );
  await expect(heading(page)).toHaveText("Is this right?");
  await page.waitForTimeout(800);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("What work do you look for?");
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual(
    [],
  );
});

/** Whether something is in the window with nothing over it. */
const inSight = (thing: Locator) =>
  thing.evaluate((element) => {
    const box = element.getBoundingClientRect();
    return [box.top + 1, box.bottom - 1].every((y) =>
      element.contains(document.elementFromPoint(box.left + box.width / 2, y)),
    );
  });

test("the name field and the permission to read a CV are in sight above the dock", async ({
  page,
}) => {
  await cvHolds(page, []);
  await showAi(page, { claude: program() });
  const sizes = [
    { width: 390, height: 844 },
    { width: 360, height: 640 },
  ];
  await page.setViewportSize(sizes[0]);
  await go(page, "setup?step=about&ask=name");
  const name = page.getByLabel("Your name");
  const next = sheet(page).getByRole("button", { name: "Go on", exact: true });
  await expect(name).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  for (const size of sizes) {
    await page.setViewportSize(size);
    expect(await inSight(name), String(size.width)).toBe(true);
    expect(await inSight(next), String(size.width)).toBe(true);
  }

  await go(page, "profile/import");
  await page.getByLabel("The text of your CV").fill("Alex Morgan\nWard nurse");
  await page.getByRole("button", { name: "Go on" }).click();
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await expect(allow).toBeVisible();
  for (const size of sizes) {
    await page.setViewportSize(size);
    expect(await inSight(allow), String(size.width)).toBe(true);
  }
  await expect(allow).toHaveAccessibleDescription(
    /Claude Code.*reader@example.org/,
  );
  await page.getByText("Show all 2 lines").click();
  await page.getByRole("button", { name: /Ward nurse/ }).click();
  await expect(
    page.getByRole("button", { name: /Ward nurse stays here/ }),
  ).toBeVisible();
  expect(await inSight(allow)).toBe(true);
});

test("the notice about the languages is seen before a second press counts", async ({
  page,
}) => {
  for (const [width, height] of [
    [1440, 900],
    [1366, 650],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    await withCv(page);
    // The news of a CV that was just added lies over the page. It is a real one.
    await page.unroute(CAREER_ENTRIES);
    await offerReading(page, [
      { kind: "language", title: "German " + width },
      { kind: "language", title: "English " + width },
    ]);
    await go(page, "setup?step=cv");
    await page
      .getByLabel("Paste its text here")
      .fill(`Languages\nGerman ${width}, English ${width}`);
    await press(page, "Read it");
    await page.getByRole("button", { name: "Allow and read once" }).click();
    await page.getByRole("button", { name: /^Add \d+ entr/ }).click();
    await expect(heading(page)).toHaveText("Is this right?");
    await expect(page.getByText(/^Added \d+ entries/)).toBeVisible();
    await page.getByLabel("Your name").focus();
    // A quick second press, or a held key, was not meant for the notice.
    for (let press = 0; press < 3; press += 1)
      await page.keyboard.press("Enter");
    const notice = sheet(page).getByRole("alert");
    await expect(notice).toContainText("No language is ticked or added yet.");
    expect(await inSight(notice)).toBe(true);
    const box = sheet(page).getByRole("checkbox").first();
    await expect(box).toBeFocused();
    expect(await inSight(box.locator(".."))).toBe(true);
    expect(await inSight(page.getByText(/^Added \d+ entries/))).toBe(true);
    await expect(heading(page)).toHaveText("Is this right?");
    // Who ticks one and takes it out again is told again.
    await box.press("Space");
    await expect(notice).toHaveCount(0);
    await box.press("Space");
    await box.press("Enter");
    await expect(notice).toBeVisible();
    await page.waitForTimeout(800);
    await box.press("Enter");
    await expect(heading(page)).toHaveText("What work do you look for?");
  }
});

test("languages that were not kept stay there and are sent again", async ({
  page,
}) => {
  await withCv(page);
  await go(page, "setup?step=about&ask=name");
  await page.getByLabel("Your name").fill("Alexis Example");
  await job(page, /^German/).check();
  await job(page, /^English/).check();
  await page.route(
    "**/api/v1/settings",
    (route) =>
      route.fulfill({
        status: 409,
        json: { error: { code: "conflict", message: "It changed." } },
      }),
    { times: 1 },
  );
  await press(page, "Go on");
  await expect(sheet(page)).toContainText(
    "Your name is kept, the languages are not.",
  );
  await expect(heading(page)).toHaveText("Is this right?");
  await expect(page.getByLabel("Your name")).toHaveValue("Alexis Example");
  await expect(job(page, /^German/)).toBeChecked();
  await expect(job(page, /^English/)).toBeChecked();
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("What work do you look for?");
  expect((await call(page, "/career/profile")).name).toBe("Alexis Example");
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual([
    "de",
    "en",
  ]);
});

test("after leaving and reloading only the languages are tried again", async ({
  page,
}) => {
  await withCv(page);
  await go(page, "setup?step=about&ask=name");
  await page.getByLabel("Your name").fill("Ali Example");
  await job(page, /^German/).check();
  await call(page, "/settings", "PATCH", {
    expected_version: (await call(page, "/preferences")).settings.version,
    no_reply_days: 40,
  });
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toBeVisible();
  const profile = await call(page, "/career/profile");
  expect(profile.name).toBe("Ali Example");
  // With a CV the name has no Skip button.
  await sheet(page).getByRole("link", { name: "Go on tomorrow" }).click();
  await call(page, "/career/profile", "PATCH", {
    expected_version: profile.version,
    name: "Sam Example",
  });
  await go(page, "setup?step=about&ask=name");
  await page.reload();
  await expect(job(page, /^German/)).toBeChecked();
  const writes = trackWrites(page);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("What work do you look for?");
  expect(writes).toEqual(["/api/v1/settings"]);
  expect((await call(page, "/career/profile")).name).toBe("Sam Example");
  expect((await call(page, "/preferences")).settings.spoken_languages).toEqual([
    "de",
  ]);
});

test("after the work is saved the ticks and words follow the latest work", async ({
  page,
}) => {
  await withCv(page);
  await page.clock.install();
  await go(page, "setup?step=about&ask=work");
  await job(page, /^Ward nurse/).check();
  await press(page, "There is something I rule out");
  await page.getByLabel("What do you rule out?").fill("No night shifts");
  await page.route(
    "**/api/v1/preferences/ruled_out",
    (route) =>
      route.fulfill({ status: 409, json: { error: { code: "conflict" } } }),
    { times: 1 },
  );
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "The work is kept, what you rule out is not.",
  );
  expect(await sentences(page, "looking_for")).toEqual(["Roles: Ward nurse"]);
  await setLookingFor(page, "Roles: Support technician, cook");
  await comeBack(page);
  await expect(job(page, /^Ward nurse/)).not.toBeChecked();
  await expect(job(page, /^Support technician/)).toBeChecked();
  await expect(page.getByLabel(/^Other work/)).toHaveValue("cook");
  const writes = trackWrites(page);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Where do you want to work?");
  expect(writes).toEqual(["/api/v1/preferences/ruled_out"]);
  expect(await sentences(page, "ruled_out")).toContain("No night shifts");
});

test("a CV that comes meanwhile changes nothing on the question that is open", async ({
  page,
}) => {
  await withCv(page);
  await cvHolds(page, []);
  await page.clock.install();
  await go(page, "setup?step=about&ask=work");
  await words(page).fill("ward nurse or cook");
  await cvHolds(page, CV);
  const read = page.waitForResponse(/career\/entries/);
  await page.clock.fastForward(11_000);
  await page.evaluate(() => {
    document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
  });
  await read;
  await expect(words(page)).toHaveValue("ward nurse or cook");
  await expect(sheet(page).getByRole("checkbox")).toHaveCount(0);
  // The draft of before is there, with the past job as a tick.
  await page.reload();
  await expect(job(page, /^Ward nurse/)).toBeChecked();
  await expect(page.getByLabel(/^Other work/)).toHaveValue("cook");
});

test("the questions of a CV can be read by all, on every width", async ({
  page,
}) => {
  test.setTimeout(90_000);
  await withCv(page);
  await cvHolds(page, [
    ...CV,
    { kind: "experience", title: "Intensivpflegefachkraft".repeat(8) },
    { kind: "language", title: "Basic Turkish-and-other-words".repeat(6) },
  ]);
  for (const [width, colorScheme] of [
    [320, "light"],
    [320, "dark"],
    [1440, "light"],
    [1440, "dark"],
  ] as const) {
    await page.setViewportSize({ width, height: 800 });
    await page.emulateMedia({ colorScheme });
    for (const ask of ["name", "work", "place"]) {
      await page.goto("about:blank");
      await go(page, `setup?step=about&ask=${ask}`);
      await expect(sheet(page)).toContainText("of 4: name and languages");
      expect(await findings(page)).toEqual([]);
      await fitsViewport(page);
      // As a person sets it who reads better with larger letters.
      await page.evaluate(() => {
        const larger = new CSSStyleSheet();
        larger.replaceSync(
          "* { font-size: 20px !important; line-height: 1.5 !important }",
        );
        document.adoptedStyleSheets = [larger];
      });
      await fitsViewport(page);
    }
  }
});

const lives = (page: Page) => page.getByLabel("Country you live in");
const storedCountry = async (page: Page) =>
  (await call(page, "/preferences")).settings.country;

test("a country is offered, and counts only once it is pressed", async ({
  page,
}) => {
  const checks = await showChecks(page, "nothing_waiting");
  checks.background = false;
  await go(page, "setup?step=about&ask=place");
  await expect(lives(page)).toHaveValue("");
  // The home names it, not the place they want to work.
  await words(page).fill("Munich or remote");
  const yes = sheet(page).getByRole("button", { name: "Yes, Switzerland" });
  await expect(yes).toBeVisible();
  // Nobody has to say it.
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("");
  await press(page, "Back");
  await yes.press("Enter");
  await expect(lives(page)).toBeFocused();
  await expect(lives(page)).toHaveValue("CH");
  await expect(yes).toHaveCount(0);
  // Without the yes to the background it goes nowhere, and nothing says so.
  await expect(sheet(page)).not.toContainText("with your background");
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("CH");
  // It can be taken away again.
  await press(page, "Back");
  await lives(page).selectOption("Not said");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("");
});

/** Another window, where the country is chosen in What I look for. */
async function chooseElsewhere(page: Page, country: string) {
  const other = await page.context().newPage();
  await other.goto(new URL("#preferences", page.url()).href);
  const kept = other.waitForResponse("**/api/v1/settings");
  await lives(other).selectOption(country);
  expect((await kept).ok()).toBe(true);
  await other.close();
}

test("a country that nobody touched here never replaces a newer one", async ({
  page,
}) => {
  await page.clock.install();
  await go(page, "setup?step=about&ask=place");
  await expect(lives(page)).toHaveValue("");
  await chooseElsewhere(page, "Germany");
  // Before this window has read it, and after.
  await words(page).fill("Munich");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("DE");
  await press(page, "Back");
  await expect(lives(page)).toHaveValue("DE");
  await chooseElsewhere(page, "Austria");
  await comeBack(page);
  await expect(lives(page)).toHaveValue("AT");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("AT");
});

test("a country is bound to the settings it was chosen on", async ({
  page,
}) => {
  await page.clock.install();
  await go(page, "setup?step=about&ask=place");
  await lives(page).selectOption("Austria");
  await chooseElsewhere(page, "Germany");
  await comeBack(page);
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "The country is not kept.",
  );
  await expect(sheet(page)).toContainText("The country now saved: Germany");
  expect(await storedCountry(page)).toBe("DE");
  await expect(lives(page)).toHaveValue("AT");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await storedCountry(page)).toBe("AT");
});

test("a place is kept without a country that another window made old", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  const place = unique("Leeds");
  await words(page).fill(place);
  await lives(page).selectOption("Austria");
  const { settings } = await call(page, "/preferences");
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    no_reply_days: 40,
  });
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toHaveText(
    "The place is kept, the country is not. Your settings were changed in another window. Press “Go on” again.",
  );
  await expect(lives(page)).toHaveValue("AT");
  expect(await storedCountry(page)).toBe("");
  expect(await sentences(page, "looking_for")).toContain(`Where: ${place}`);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect((await call(page, "/preferences")).settings).toMatchObject({
    country: "AT",
    no_reply_days: 40,
  });
});

test("after Skip and a reload only the country is tried again", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  await words(page).fill("Munich");
  await lives(page).selectOption("Austria");
  await call(page, "/settings", "PATCH", {
    expected_version: (await call(page, "/preferences")).settings.version,
    country: "DE",
  });
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "The place is kept",
  );
  expect(await sentences(page, "looking_for")).toContain("Where: Munich");
  await press(page, "Skip");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await setLookingFor(page, "Where: Berlin");
  await page.goBack();
  await page.reload();
  await expect(lives(page)).toHaveValue("AT");
  await expect(words(page)).toHaveValue("Berlin");
  await expect(sheet(page)).toContainText("The country now saved: Germany");
  const writes = trackWrites(page);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(writes).toEqual(["/api/v1/settings"]);
  expect(await sentences(page, "looking_for")).toEqual(["Where: Berlin"]);
  expect(await storedCountry(page)).toBe("AT");
});

/** Replace the sentences in What I look for outside the open question. */
async function setLookingFor(page: Page, text: string) {
  const { sections } = await call(page, "/preferences");
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: sections.find(
      ({ section }: { section: string }) => section === "looking_for",
    ).version,
    items: [{ text }],
  });
}

/** Record each write while the person tries again. */
function trackWrites(page: Page) {
  const writes: string[] = [];
  page.on("request", (request) => {
    if (["PATCH", "PUT"].includes(request.method()))
      writes.push(new URL(request.url()).pathname);
  });
  return writes;
}

test("what was typed and not kept is there tomorrow", async ({ page }) => {
  await go(page, "setup?step=about&ask=place");
  const place = unique("Leeds");
  await words(page).fill(place);
  await sheet(page).getByRole("link", { name: "Go on tomorrow" }).click();
  await expect(heading(page)).not.toHaveText("Where do you want to work?");
  await page.reload();
  await go(page, "setup?step=about&ask=place");
  await expect(words(page)).toHaveValue(place);
  expect(await sentences(page, "looking_for")).not.toContain(`Where: ${place}`);
});

for (const [how, said] of [
  ["is refused", "Your answer was not kept."],
  ["gets no answer", "Chai did not answer."],
])
  test(`an answer that ${how} stays, and can be sent again`, async ({
    page,
  }) => {
    await go(page, "setup?step=about&ask=place");
    let sent = 0;
    await page.route("**/api/v1/preferences/looking_for", (route) => {
      if (++sent > 1) return route.continue();
      return how === "gets no answer"
        ? route.abort()
        : route.fulfill({
            status: 409,
            json: { error: { code: "version_conflict", message: "Changed." } },
          });
    });
    const place = unique("Porto");
    await words(page).fill(place);
    await press(page, "Go on");
    await expect(page.getByText(said)).toBeVisible();
    await expect(words(page)).toHaveValue(place);
    expect(sent).toBe(1);
    await press(page, "Go on");
    await expect(heading(page)).toHaveText("Who walks your street?");
    expect(await sentences(page, "looking_for")).toContain(`Where: ${place}`);
  });

/** Pause the first write until the person has typed or left the question. */
async function holdPlace(page: Page) {
  const { promise, resolve } = Promise.withResolvers<void>();
  await page.route(
    "**/api/v1/preferences/looking_for",
    async (route) => {
      await promise;
      await route.continue();
    },
    { times: 1 },
  );
  const writing = page.waitForRequest("**/api/v1/preferences/looking_for");
  await press(page, "Go on");
  await writing;
  return resolve;
}

test("clearing the place while it is being saved leaves the clearing to send", async ({
  page,
}) => {
  await withCv(page);
  await go(page, "setup?step=about&ask=place");
  await words(page).fill("Munich");
  await lives(page).selectOption("Austria");
  const release = await holdPlace(page);
  await words(page).fill("");
  release();
  await expect(
    sheet(page).getByRole("button", { name: "Keeping it" }),
  ).toHaveCount(0);
  expect(await sentences(page, "looking_for")).toContain("Where: Munich");
  await expect(words(page)).toHaveValue("");
  await page.reload();
  await expect(words(page)).toHaveValue("");
  await expect(sheet(page).getByRole("alert")).toHaveCount(0);
  const writes = trackWrites(page);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(writes).toEqual(["/api/v1/preferences/looking_for"]);
  expect(await sentences(page, "looking_for")).toEqual([]);
});

test("returning before a save finishes does not reopen the saved draft", async ({
  page,
}) => {
  await page.clock.install();
  await go(page, "setup?step=about&ask=place");
  await words(page).fill("Munich");
  const release = await holdPlace(page);
  await press(page, "Skip");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await press(page, "Back");
  await expect(words(page)).toHaveValue("Munich");
  release();
  await expect(
    sheet(page).getByRole("button", { name: "Keeping it" }),
  ).toHaveCount(0);
  expect(await sentences(page, "looking_for")).toContain("Where: Munich");
  await setLookingFor(page, "Where: Berlin");
  await comeBack(page);
  await expect(words(page)).toHaveValue("Berlin");
});

test("a slow answer is sent once and moves no other question on", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=work");
  await press(page, "Skip");
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  let sent = 0;
  await page.route("**/api/v1/preferences/looking_for", async (route) => {
    sent += 1;
    await wait;
    await route.continue();
  });
  const place = unique("Turin");
  await words(page).fill(place);
  await press(page, "Go on");
  const busy = sheet(page).getByRole("button", { name: "Keeping it" });
  await expect(busy).toBeVisible();
  await busy.click({ force: true });
  await page.goBack();
  await expect(heading(page)).toHaveText("What work do you look for?");
  await expect(busy).toBeVisible();
  release();
  await expect(busy).toHaveCount(0);
  await expect(heading(page)).toHaveText("What work do you look for?");
  expect(sent).toBe(1);
  expect(await sentences(page, "looking_for")).toContain(`Where: ${place}`);
});

test("a chai without a reviewed list offers the other ways", async ({
  page,
}) => {
  await page.route("**/api/v1/sources/directory", (route) =>
    route.fulfill({ json: { directory_version: 1, items: [] } }),
  );
  await go(page, "setup?step=jobs");
  await expect(
    sheet(page).getByRole("button", { name: "See the list" }),
  ).toHaveCount(0);
  await expect(
    sheet(page).getByRole("button", { name: "Follow a company" }),
  ).toBeVisible();
  await expect(
    sheet(page).getByRole("heading", { name: "Search job sites" }),
  ).toBeVisible();
});

test("the reviewed list is opened from here and leads back", async ({
  page,
}) => {
  await fakeDirectory(page);
  await go(page, "setup?step=jobs");
  await expect(sheet(page)).toContainText(
    "3 sources in Germany. Choose where to look",
  );
  await page.getByRole("button", { name: "See the list" }).press("Enter");
  await expect(heading(page)).toHaveText("Reviewed sources");
  await page.getByRole("link", { name: "Back to the first steps" }).click();
  await expect(heading(page)).toHaveText("Where should chai look?");
});

test("the reviewed list says how many sources are in the person's cities", async ({
  page,
}) => {
  await fakeDirectory(page, { entries: MANY, yours: ["Kiel", "Munich"] });
  await go(page, "setup?step=jobs");
  // One employer in both cities counts once.
  await expect(sheet(page)).toContainText(
    "11 sources in Kiel and Munich and 2 for all of Germany.",
  );
  await fakeDirectory(page, { entries: MANY, yours: ["Passau"] });
  await page.reload();
  await expect(sheet(page)).toContainText(
    "2 sources for all of Germany, none in Passau.",
  );
});

const done = async (page: Page) => {
  await go(page, "setup?step=done");
  await expect(heading(page)).toHaveText("Your street is open");
};

test("Done: the AI that checks new ads is one of the things that happen", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await showChecks(page, "judging");
  await done(page);
  await expect(sheet(page)).toContainText("Claude Code reads new ads");
  expect(await findings(page)).toEqual([]);
});

test("Done: checks that are on but wait for the person say why", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  for (const [state, lead] of [
    ["pending_login", "Claude Code is signed out"],
    ["search_not_described", "Chai does not know what you look for"],
  ] as const) {
    await showChecks(page, state);
    await done(page);
    await expect(sheet(page)).toContainText(lead);
    await expect(sheet(page)).toContainText("Claude Code checks no ads yet.");
    await expect(
      sheet(page).getByRole("link", { name: "Put it right" }),
    ).toHaveAttribute("href", "#settings?section=preparation");
    await page.goto("about:blank");
  }
});

test("Done: it says how chai looks from now on, or that it does not", async ({
  page,
}) => {
  const sources = (items: Record<string, unknown>[], total = items.length) =>
    page.route(
      (url) => url.pathname === "/api/v1/sources",
      (route) => route.fulfill({ json: { items, total } }),
    );
  await go(page, "today");
  const [one] = (await call(page, "/sources?limit=1")).items;
  const source = {
    ...one,
    enabled: true,
    managed: false,
    schedule: { kind: "interval", minutes: 360 },
    last_run: null,
  };
  await sources([]);
  await done(page);
  await expect(sheet(page)).toContainText("Chai looks nowhere yet");
  await sheet(page).getByRole("link", { name: "Choose where to look" }).click();
  await expect(heading(page)).toHaveText("Where should chai look?");

  for (const [items, total, words] of [
    [[source], 1, "Chai looks on its own every 6 hours."],
    [[source], 900, "You have 900 sources."],
    [[{ ...source, enabled: false }], 1, "until you turn one on."],
  ] as const) {
    await page.unroute((url) => url.pathname === "/api/v1/sources");
    await page.goto("about:blank");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await sources([...items], total);
    await done(page);
    await expect(sheet(page)).toContainText(words);
  }

  // It never claims to look while something holds it.
  await page.goto("about:blank");
  await sources([source]);
  await inRecovery(page);
  await done(page);
  await expect(sheet(page)).toContainText(
    "Chai waits until you have looked at your data.",
  );
  await page.unroute("**/api/v1/automation");
  await page.route("**/api/v1/automation", (route) => route.abort());
  await page.goto("about:blank");
  await done(page);
  await expect(sheet(page)).toContainText("could not see when it looks again");
});

for (const what of ["career/profile", "career/entries*"])
  test(`first steps that cannot be read say so, and Try again reads them: ${what}`, async ({
    page,
  }) => {
    await go(page, "today");
    await page.route(`**/api/v1/${what}`, (route) => route.abort());
    await page.goto("about:blank");
    await go(page, "setup?step=about");
    await expect(
      page.getByText("Could not open the first steps"),
    ).toBeVisible();
    await page.unroute(`**/api/v1/${what}`);
    await press(page, "Try again");
    await expect(
      page.getByLabel(/Your name|in your own words|Add a/i).first(),
    ).toBeVisible();
  });

test.describe("the way in", () => {
  test.use({ signedIn: false });

  test("a wrong password is said at its field, and nothing is loaded before", async ({
    page,
  }) => {
    const asked: string[] = [];
    page.on("request", (request) => {
      const { pathname } = new URL(request.url());
      if (pathname.startsWith("/api/")) asked.push(pathname);
    });
    await page.goto("/");
    await expect(heading(page)).toHaveText("Welcome back");
    const password = page.getByLabel("Password", { exact: true });
    await expect(password).toBeFocused();
    await expect(password).toHaveAttribute("autocomplete", "current-password");
    // The street is a picture: nothing on it can be reached.
    await expect(page.getByRole("button")).toHaveText(["Show", DOOR]);
    expect(await findings(page)).toEqual([]);
    await fitsViewport(page);
    expect([...new Set(asked)]).toEqual(["/api/v1/auth/session"]);

    await page.getByRole("button", { name: DOOR }).click();
    await expect(page.getByRole("alert")).toContainText("Type your password.");
    await password.fill("not-the-password");
    await password.press("Enter");
    await expect(page.getByRole("alert")).toContainText("That is not it.");
    await expect(password).toBeFocused();
    await page.route(
      "**/api/v1/auth/login",
      (route) =>
        route.fulfill({
          status: 429,
          json: {
            error: {
              code: "login_rate",
              message: "",
              details: { retry_after_seconds: 40 },
            },
          },
        }),
      { times: 1 },
    );
    await password.press("Enter");
    await expect(page.getByRole("main")).toContainText(
      "These were too many tries. Try again in 40 seconds.",
    );
    await password.fill(PASSWORD);
    await password.press("Enter");
    await expect(page.getByRole("navigation").first()).toBeVisible();
    await expect(page.getByRole("button", { name: DOOR })).toHaveCount(0);
  });

  test("the password is shown on request, and hidden when it is sent", async ({
    page,
  }) => {
    await page.goto("/");
    const password = page.getByLabel("Password", { exact: true });
    const show = page.getByRole("button", { name: "Show password" });
    await expect(password).toHaveAttribute("type", "password");
    await expect(show).toHaveText("Show");
    await expect(show).toHaveAccessibleDescription("Password");
    const { width, height } = (await show.boundingBox())!;
    expect(Math.min(width, height)).toBeGreaterThanOrEqual(44);
    const field = await password.boundingBox();

    // Whoever looks up a letter goes on typing where they were.
    await password.pressSequentially("synthetic");
    for (let left = 0; left < 3; left++) await password.press("ArrowLeft");
    await show.click();
    await expect(password).toHaveAttribute("type", "text");
    await expect(password).toHaveAttribute("autocomplete", "current-password");
    expect(await password.boundingBox()).toEqual(field);
    await expect(password).toBeFocused();
    await page.keyboard.type("-");
    await expect(password).toHaveValue("synthe-tic");
    expect(await findings(page)).toEqual([]);
    await fitsViewport(page);
    await page.getByRole("button", { name: "Hide password" }).click();
    await expect(password).toHaveAttribute("type", "password");
    await page.keyboard.type("-");
    await expect(password).toHaveValue("synthe--tic");

    await show.click();
    await password.press("Enter");
    await expect(page.getByRole("alert")).toContainText("That is not it.");
    await expect(password).toHaveAttribute("type", "password");
    await expect(password).toHaveValue("synthe--tic");
  });

  test("without an answer it says that chai is not running", async ({
    page,
  }) => {
    await page.route("**/api/v1/auth/login", (route) => route.abort());
    await page.goto("/");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: DOOR }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Chai is not running. Start it, then try again.",
    );
    await expect(page.getByLabel("Password", { exact: true })).toHaveValue(
      PASSWORD,
    );
  });

  test("without an answer another device asks whether the computer is awake", async ({
    page,
  }) => {
    const origin = "http://chai.example.test";
    await page.goto("/");
    await answerAt(page, origin);
    await page.route("**/api/v1/auth/login", (route) => route.abort());
    await page.goto(origin);
    await page.getByRole("button", { name: "Use your password" }).click();
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: DOOR }).click();
    await expect(page.getByRole("alert")).toContainText(
      "Chai cannot be reached. Is the computer that runs chai awake? Is this device in the same network?",
    );
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });
});

test.describe("a new installation", () => {
  test.use({ signedIn: false });
  const CODE = "Setup code";
  const first = (page: Page) => page.getByLabel("Choose a password");
  const again = (page: Page) => page.getByLabel("The same again");
  const enter = (page: Page) =>
    page.getByRole("button", { name: DOOR }).click();

  test.beforeEach(async ({ page }) => {
    await page.route("**/api/v1/auth/session", (route) =>
      route.fulfill({
        json: { configured: false, setup_code: true, authenticated: false },
      }),
    );
  });
  /** What was sent. Every code is refused. */
  async function refused(page: Page) {
    const sent: unknown[] = [];
    await page.route("**/api/v1/auth/setup", (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({
        status: 403,
        json: { error: { code: "setup_code", message: "Invalid code." } },
      });
    });
    return sent;
  }

  test("a local link asks only for a new password", async ({ page }) => {
    await page.goto("/#setup?code=K7QM-3XPA");
    await expect(heading(page)).toHaveText("Come in");
    await expect(first(page)).toBeFocused();
    await expect(page.locator("form input")).toHaveCount(2);
    await expect(
      page.locator('form input[type="password"][autocomplete="new-password"]'),
    ).toHaveCount(2);
    await expect(page).toHaveURL("/#setup");
    await expect(page.getByRole("main")).not.toContainText(
      "the code is in the terminal",
    );
    // Short passwords and two that differ are said before anything is sent.
    await first(page).fill("short");
    await enter(page);
    await expect(page.getByRole("main")).toContainText("This is too short.");
    await first(page).fill(PASSWORD);
    await enter(page);
    await expect(page.getByRole("alert")).toContainText(
      "The two passwords are not the same.",
    );
    await expect(again(page)).toBeFocused();
    await page.reload();
    await expect(page.getByLabel(CODE)).toHaveValue("");
    await expect(page.getByRole("main")).toContainText(
      "Type uv run chai again to open this page without a code.",
    );
  });

  test("each of the two passwords has its own button to show it", async ({
    page,
  }) => {
    await page.goto("/#setup?code=K7QM-3XPA");
    const show = page.getByRole("button", { name: "Show password" });
    await expect(show).toHaveCount(2);
    await expect(show.first()).toHaveAccessibleDescription("Choose a password");
    await expect(show.last()).toHaveAccessibleDescription("The same again");
    await show.first().click();
    await expect(first(page)).toHaveAttribute("type", "text");
    await expect(again(page)).toHaveAttribute("type", "password");
    await enter(page);
    await expect(first(page)).toHaveAttribute("type", "password");
  });

  test("a link that is too old asks for the code and keeps both passwords", async ({
    page,
  }) => {
    const sent = await refused(page);
    await page.goto("/#setup?code=K7QM-3XPA");
    await first(page).fill(PASSWORD);
    await again(page).fill(PASSWORD);
    await enter(page);
    await expect(page.getByRole("alert")).toContainText(
      "This link is too old. Start chai again for a fresh one.",
    );
    const code = page.getByLabel(CODE);
    await expect(code).toBeFocused();
    await expect(code).toHaveValue("");
    await code.fill("ABCD-2345");
    await enter(page);
    await expect(page.getByRole("alert")).toContainText(
      "This is not the code.",
    );
    expect(sent).toEqual([
      { password: PASSWORD, setup_code: "K7QM-3XPA" },
      { password: PASSWORD, setup_code: "ABCD-2345" },
    ]);
  });

  test("asks for the code from the terminal", async ({ page }) => {
    const sent = await refused(page);
    await page.goto("/");
    const code = page.getByLabel(CODE);
    await expect(code).toBeFocused();
    await expect(page.getByRole("main")).toContainText(
      "With uv run chai dashboard, the code is in the terminal.",
    );
    await code.fill("k7qm-3xpa");
    await first(page).fill(PASSWORD);
    await again(page).fill(PASSWORD);
    await enter(page);
    await expect(page.getByRole("alert")).toContainText(
      "This is not the code.",
    );
    expect(sent).toEqual([{ password: PASSWORD, setup_code: "k7qm-3xpa" }]);
  });
});

test.describe("a new workspace", () => {
  // Its own first-run server: only the password is set, nothing else.
  test.use({ signedIn: false });
  let server: Server;
  test.beforeAll(async () => {
    test.setTimeout(120_000);
    server = await startServer({
      empty: true,
      timeout: 110_000,
      env: { CHAI_E2E_SIGNED_IN: "1" },
    });
  });
  test.afterAll(async () => server?.stop());
  test.beforeEach(async ({ page }) => {
    const reset = await fetch(server.url + "/__e2e__/reset", {
      method: "POST",
    });
    expect(reset.status).toBe(204);
    await showAi(page, {});
    await page.goto(server.url + "/");
    await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await page.getByRole("button", { name: DOOR }).click();
    await expect(page.getByRole("button", { name: DOOR })).toHaveCount(0);
  });
  const open = (page: Page, address: string) =>
    page.goto(server.url + "/#" + address);
  /** Let the fake provider answer the checks with one synthetic job. */
  async function collect() {
    const collected = await fetch(server.url + "/__e2e__/collect", {
      method: "POST",
    });
    expect(collected.status).toBe(204);
  }

  /** The saved work and wishes of a software developer, with one optional site. */
  async function developer(page: Page, site = true) {
    await expect(heading(page)).toHaveText("Street");
    await call(page, "/career/profile", "PATCH", {
      expected_version: (await call(page, "/career/profile")).version,
      name: "Deniz Kaya",
    });
    const job = await call(page, "/career/entries", "POST", {
      title: "Backend developer",
      organization: "Lindeck",
      dates: from("2022"),
      skills: ["Go", "PostgreSQL"],
      narrative: "Wrote a tool to replay orders.",
    });
    await review(page, "entry", job, { verified: true });
    await call(page, "/settings", "PATCH", {
      spoken_languages: ["en", "de"],
      expected_version: (await call(page, "/preferences")).settings.version,
    });
    await describeSearch(page, {
      looking_for: ["Backend work in Munich, up to two days a week on site."],
      ruled_out: ["Night shifts"],
    });
    if (site)
      await call(page, "/sources", "POST", {
        name: "Birkensteg",
        kind: "greenhouse",
        config: { board: "birkensteg" },
        enabled: true,
      });
    else
      await call(page, "/jobs", "POST", {
        title: "Software developer",
        company: "Birkensteg",
        posting: "Build tools to track orders.",
      });
  }

  /** Select a signed-in harness in First steps without allowing a check. */
  async function chooseHarness(page: Page) {
    const login = await page.request.get(server.url + "/api/v1/ai");
    const shown = await showAi(page, await login.json());
    await open(page, "setup?step=ai");
    await pick(page, /^Claude Code/);
    await press(page, "Use Claude Code");
    await expect(current(page)).toHaveText("Your CV");
    await open(page, "setup?step=done");
    return shown;
  }

  /** Keep the selection on the sheet only, using the keyboard. */
  async function read(page: Page) {
    await sheet(page)
      .getByRole("button", { name: "See what goes" })
      .press("Enter");
    await whatGoes(page)
      .getByRole("button", { name: "Back to review" })
      .press("Enter");
    await expect(whatGoes(page)).toHaveCount(0);
  }

  test("Review saves Start chai at login only when I ask", async ({ page }) => {
    await developer(page);
    const writes: unknown[] = [];
    page.on("request", (request) => {
      if (request.method() === "PATCH" && request.url().endsWith("/at-login"))
        writes.push(request.postDataJSON());
    });
    await open(page, "setup?step=done");
    const choice = sheet(page).getByRole("switch", {
      name: "Start chai at login?",
    });
    await expect(choice).toBeVisible();
    await expect(choice).not.toBeChecked();
    await choice.press("Space");
    await expect(choice).toBeChecked();
    await open(page, "settings?section=advanced");
    const saved = page.getByRole("switch", {
      name: "Start chai at login",
      exact: true,
    });
    await expect(saved).toBeChecked();
    await open(page, "setup?step=done");
    await expect(choice).toBeChecked();
    await press(page, "Start looking");
    await expect(heading(page)).toHaveText("Street");
    expect(writes).toEqual([{ on: true }]);
  });

  test("Review omits Start chai at login where it cannot work", async ({
    page,
  }) => {
    await developer(page);
    const why = "Run chai outside the container.";
    await page.route("**/api/v1/at-login", (route) =>
      route.fulfill({
        status: 409,
        json: { error: { code: "at_login", message: why } },
      }),
    );
    await open(page, "setup?step=done");
    await expect(
      sheet(page).getByRole("button", { name: "Start looking" }),
    ).toBeVisible();
    await settled(page);
    await expect(page.getByText(/Start chai at login/)).toHaveCount(0);
    await expect(page.getByText(why)).toHaveCount(0);
    await open(page, "settings?section=advanced");
    await expect(page.getByText(why)).toBeVisible();
    await expect(
      page.getByRole("switch", { name: "Start chai at login" }),
    ).toHaveCount(0);
  });

  test("Review puts the heading above an exclusion in the person's own words", async ({
    page,
  }) => {
    const exclusion = "I rule out any job requiring overnight travel.";
    await developer(page);
    await describeSearch(page, { ruled_out: [exclusion] });
    await chooseHarness(page);
    const preferences = sheet(page).getByRole("region", {
      name: "What I look for",
    });
    await expect(
      preferences.getByRole("heading", { name: "I rule out", exact: true }),
    ).toBeVisible();
    await expect(
      preferences.getByText(exclusion, { exact: true }),
    ).toBeVisible();
  });

  test("Review cannot start checks after the displayed model changes", async ({
    page,
  }) => {
    await developer(page);
    await chooseHarness(page);
    await read(page);
    await page.route("**/api/v1/matching", (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      const body = route.request().postDataJSON();
      expect(body.agreed).toMatchObject({ model: "sonnet", effort: "medium" });
      body.agreed.model = "haiku";
      return route.continue({ postData: JSON.stringify(body) });
    });
    await press(page, "Start search and checks");
    await expect(sheet(page).getByRole("alert")).toContainText(
      "Load the page again",
    );
    expect((await call(page, "/matching")).before_start).toBeTruthy();
  });

  test("Review waits for a job check setting that is still being saved", async ({
    page,
  }) => {
    await developer(page);
    await chooseHarness(page);
    await sheet(page)
      .getByRole("region", { name: "Which jobs fit?" })
      .getByRole("link", { name: "Change" })
      .click();
    await page
      .getByLabel("Model for Checking new jobs, Claude Code")
      .selectOption("haiku");
    // A slow save: the person goes back before chai has answered.
    await page.route("**/api/v1/matching", async (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      await new Promise((later) => setTimeout(later, 1_000));
      await route.continue();
    });
    await page
      .getByRole("region", { name: "Model and effort" })
      .getByRole("button", { name: "Save", exact: true })
      .click();
    await page.getByRole("link", { name: "Back to the start page" }).click();
    await expect(sheet(page)).toContainText("Haiku with medium effort");
    await expect(sheet(page).getByRole("alert")).toHaveCount(0);
  });

  test("Review holds the lines, sites and account until Start, even on a second press", async ({
    page,
  }) => {
    await developer(page);
    const sent: unknown[] = [];
    const checks = await call(page, "/matching");
    const text = await call(page, "/career/background");
    await page.route("**/api/v1/matching", (route) => {
      if (route.request().method() !== "PATCH") return route.fallback();
      sent.push(route.request().postDataJSON());
      return route.fulfill({
        json: {
          ...checks,
          version: checks.version + 1,
          before_start: null,
          enabled: true,
        },
      });
    });
    const shown = await chooseHarness(page);
    for (const word of [
      "Deniz Kaya, Backend developer",
      "English, German",
      "1 entry",
      "2 skills",
      "All facts checked",
      "Night shifts",
      "Birkensteg",
      "every hour",
      "Claude Code",
      "Sonnet with medium effort",
      "deniz@example.org",
      "150 automatic checks",
    ])
      await expect(sheet(page)).toContainText(word);
    await press(page, "See what goes");
    await whatGoes(page).getByRole("button", { name: "Not now" }).click();
    await expect(
      sheet(page).getByRole("button", { name: /^Start/ }),
    ).toHaveCount(0);
    await press(page, "See what goes");
    const line = whatGoes(page).getByRole("checkbox", {
      name: /replay orders/,
    });
    await line.uncheck();
    await whatGoes(page)
      .getByRole("button", { name: "Back to review" })
      .click();
    await press(page, "See what goes");
    await expect(line).not.toBeChecked();
    await whatGoes(page)
      .getByRole("button", { name: "Back to review" })
      .click();
    expect(sent).toEqual([]);
    const start = sheet(page).getByRole("button", {
      name: "Start search and checks",
    });
    await start.focus();
    await page.keyboard.down("Enter");
    await page.keyboard.down("Enter");
    expect(sent).toEqual([]);
    await page.keyboard.up("Enter");
    await expect(page).toHaveURL(/#today$/);
    expect(sent).toEqual([
      {
        expected_version: checks.version,
        start: checks.before_start,
        enabled: true,
        allowed: true,
        provider: "claude",
        account: "deniz@example.org",
        login_version: shown.claude.login_version,
        daily_limit: 150,
        agreed: {
          person_version: text.person_version,
          model: "sonnet",
          effort: "medium",
          facts: [],
          without: [
            text.lines.find((line: { text: string }) =>
              line.text.includes("replay orders"),
            ).id,
          ],
        },
      },
    ]);
  });

  for (const close of ["Escape", "Close", "Not now", "Look again"])
    test(`Review keeps an exclusion after ${close} in the text allowed at Start`, async ({
      page,
    }) => {
      await developer(page);
      await chooseHarness(page);
      await read(page);
      await press(page, "See what goes");
      const preview = whatGoes(page);
      const line = preview.getByRole("checkbox", { name: /replay orders/ });
      await line.uncheck();
      if (close === "Look again") {
        await preview.getByRole("button", { name: "Back to review" }).click();
        await call(page, "/matching", "PATCH", {
          expected_version: (await call(page, "/matching")).version,
          daily_limit: 8,
        });
        await press(page, "Start search and checks");
        await press(page, "Look again");
        await expect(sheet(page)).toContainText("8 automatic checks");
      } else if (close === "Escape") await page.keyboard.press("Escape");
      else
        await preview.getByRole("button", { name: close, exact: true }).click();
      await expect(preview).toHaveCount(0);
      await expect(
        sheet(page).getByRole("button", { name: /^Start/ }),
      ).toHaveCount(0);
      await press(page, "See what goes");
      await expect(line).not.toBeChecked();
      await preview.getByRole("button", { name: "Back to review" }).click();
      await press(page, "Start search and checks");
      await expect(page).toHaveURL(/#today$/);
      const { text } = await call(page, "/career/background");
      expect(text).toContain("Backend developer");
      expect(text).not.toContain("replay orders");
    });

  test("changed and new lines wait for a tick even when the previous words could go", async ({
    page,
  }) => {
    await developer(page);
    await chooseHarness(page);
    await read(page);
    await changeEntry(page, "Backend developer", {
      narrative: "Maintained the order system.",
    });
    const job = await entryByTitle(page, "Backend developer");
    await review(page, "entry", job, { verified: true });
    const line = await call(page, "/career/highlights", "POST", {
      career_id: job.id,
      text: "Tested new releases.",
    });
    await review(page, "highlight", line, { verified: true });
    await press(page, "Start search and checks");
    await press(page, "Look again");
    await press(page, "See what goes");
    const preview = whatGoes(page);
    const changed = preview.getByRole("checkbox", { name: /order system/ });
    await expect(changed).not.toBeChecked();
    await expect(
      preview.getByRole("checkbox", { name: /new releases/ }),
    ).not.toBeChecked();
    await changed.check();
    await preview.getByRole("button", { name: "Back to review" }).click();
    await press(page, "Start search and checks");
    await expect(page).toHaveURL(/#today$/);
    const { text } = await call(page, "/career/background");
    expect(text).toContain("order system");
    expect(text).not.toContain("new releases");
  });

  test("Review counts a skill named only by its title and links back from Preferences", async ({
    page,
  }) => {
    await developer(page);
    const skill = await call(page, "/career/entries", "POST", {
      kind: "skill",
      title: "Kotlin",
    });
    await review(page, "entry", skill, { verified: true });
    await chooseHarness(page);
    await expect(sheet(page)).toContainText("3 skills");
    await press(page, "See what goes");
    await expect(whatGoes(page)).toContainText("Kotlin");
    await whatGoes(page).getByRole("link", { name: "Preferences" }).click();
    const back = page.getByRole("link", { name: "Back to the start page" });
    await expect(heading(page)).toBeVisible();
    await settled(page);
    await back.click();
    await expect(
      sheet(page).getByRole("heading", { name: "What I look for" }),
    ).toBeFocused();
  });

  test("Settings shows the job model and daily limit before Start without a return address", async ({
    page,
  }) => {
    await developer(page);
    await chooseHarness(page);
    await open(page, "settings?section=preparation");
    await expect(
      page.getByLabel("Model for Checking new jobs, Claude Code"),
    ).toBeVisible();
    await expect(page.getByLabel("Checks a day")).toHaveValue("150");
  });

  test("Review asks again after a fact, a wish or the account changes", async ({
    page,
  }) => {
    await developer(page, false);
    const shown = await chooseHarness(page);
    // The browser saw a different sign-in from the one the server will find at Start.
    shown.claude.login_version = "a".repeat(64);
    await page.reload();
    await read(page);
    await changeEntry(page, "Backend developer", {
      title: "Platform developer",
    });
    await press(page, "Start job checks");
    await expect(sheet(page).getByRole("alert")).toContainText("Look again");
    await press(page, "Look again");
    await expect(sheet(page)).toContainText("Platform developer");
    await read(page);
    await describeSearch(page, {
      looking_for: ["Backend in Graz"],
      ruled_out: [],
    });
    await press(page, "Start job checks");
    await press(page, "Look again");
    await expect(sheet(page)).toContainText("Backend in Graz");
    await read(page);
    shown.claude = program("signed_in", {
      account: "another@example.org",
      login_version: "b".repeat(64),
    });
    await press(page, "Start job checks");
    await expect(sheet(page).getByRole("alert")).toHaveText(
      "Check the signed-in account again before you start.",
    );
    await press(page, "Look again");
    await expect(sheet(page)).toContainText("another@example.org");
    await expect(
      sheet(page).getByRole("button", { name: "See what goes" }),
    ).toBeVisible();
    expect((await call(page, "/matching")).enabled).toBe(false);
  });

  test("a signed-out harness can be checked or changed and one pasted ad can be read without AI", async ({
    page,
  }) => {
    await developer(page, false);
    const shown = await chooseHarness(page);
    shown.claude = program("signed_out");
    await page.reload();
    await expect(sheet(page)).toContainText("Claude Code is signed out");
    await expect(
      sheet(page).getByRole("link", { name: "Choose another harness" }),
    ).toHaveAttribute("href", /#setup\?step=ai/);
    await expect(
      sheet(page).getByRole("link", { name: "Read the ad" }),
    ).toHaveAttribute("href", "#jobs");
    await page.route(
      "**/api/v1/ai?refresh=true",
      (route) => route.fulfill({ status: 403, json: {} }),
      { times: 1 },
    );
    await press(page, "Look again");
    await expect(sheet(page)).toContainText(
      "Chai could not check your sign-in",
    );
    await expect(sheet(page)).not.toContainText("Your sign-in changed");
    await expect(
      sheet(page).getByRole("button", { name: "Look again" }),
    ).toHaveCount(1);
    await expect(
      sheet(page).getByRole("link", { name: "Choose another harness" }),
    ).toBeVisible();
    shown.claude = program("signed_in", { login_version: "b".repeat(64) });
    await press(page, "Look again");
    await expect(sheet(page)).toContainText("reader@example.org");
    await press(page, "Without AI");
    await sheet(page).getByRole("link", { name: "Read in Jobs" }).click();
    await expect(
      page.getByRole("link", { name: "Software developer" }).first(),
    ).toBeVisible();
    expect((await call(page, "/matching")).before_start).toBeTruthy();
  });

  test("each Change and Check my facts return to the same part with the saved answers", async ({
    page,
  }) => {
    await developer(page);
    await call(page, "/career/entries", "POST", {
      title: "Software tester",
      organization: "Red Elm",
    });
    await chooseHarness(page);
    const back = page.getByRole("link", { name: "Back to the start page" });
    for (const name of [
      "Profile",
      "What I look for",
      "Where chai looks",
      "Which jobs fit?",
    ]) {
      const part = sheet(page).getByRole("region", { name, exact: true });
      await part.getByRole("link", { name: "Change" }).press("Enter");
      await expect(heading(page)).toBeVisible();
      await settled(page);
      if (name === "Which jobs fit?") {
        await page.getByLabel("Checks a day").fill("32");
        await page
          .getByRole("region", { name: "At most" })
          .getByRole("button", { name: "Save", exact: true })
          .click();
        await expect(
          page
            .getByRole("region", { name: "At most" })
            .getByRole("button", { name: "Save", exact: true }),
        ).toHaveCount(0);
        await page
          .getByLabel("Model for Checking new jobs, Claude Code")
          .selectOption("haiku");
        await page
          .getByRole("region", { name: "Model and effort" })
          .getByRole("button", { name: "Save", exact: true })
          .click();
        await expect(
          page
            .getByRole("region", { name: "Model and effort" })
            .getByRole("button", { name: "Save", exact: true }),
        ).toHaveCount(0);
      }
      await back.press("Enter");
      await expect(
        part.getByRole("heading", { name, exact: true }),
      ).toBeFocused();
    }
    await expect(sheet(page)).toContainText("Haiku with medium effort");
    await expect(sheet(page)).toContainText("32 automatic checks");
    await expect(sheet(page)).toContainText("1 fact not checked");
    await sheet(page).getByRole("link", { name: "Check my facts" }).click();
    const yes = page.getByRole("button", { name: "Yes, it is true" });
    await yes.click();
    await expect(page.getByText("You have checked every fact.")).toBeVisible();
    await back.click();
    await expect(sheet(page)).toContainText("All facts checked");
    expect((await call(page, "/matching")).before_start).toBeTruthy();
  });

  test("missing choices stay optional and a failed site read cannot start a search", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await open(page, "setup?step=done");
    for (const words of [
      "No name yet",
      "No skills listed",
      "No sites chosen",
      "No wishes yet",
    ])
      await expect(sheet(page)).toContainText(words);
    await expect(
      sheet(page).getByRole("link", { name: "Add a job or site" }),
    ).toBeVisible();
    await page.route(/\/api\/v1\/sources\?/, (route) =>
      route.fulfill({ status: 403, json: {} }),
    );
    await page.reload();
    await expect(sheet(page)).toContainText("Could not read your choices");
    await expect(
      sheet(page).getByRole("button", { name: /^Start/ }),
    ).toHaveCount(0);
  });

  for (const theme of ["light", "dark"])
    test(`Review fits the window and has no serious accessibility finding in ${theme}`, async ({
      page,
    }) => {
      const width = page.viewportSize()!.width < 720 ? 360 : 1280;
      await page.setViewportSize({ width, height: 800 });
      await useTheme(page, theme);
      await developer(page);
      await call(page, "/career/entries", "POST", {
        title: "Software tester",
        organization: "Red Elm",
      });
      const shown = await chooseHarness(page);
      shown.claude.account = "a".repeat(90) + "@example.org";
      await page.reload();
      await read(page);
      await expect(sheet(page)).toContainText(shown.claude.account);
      await fitsViewport(page);
      expect(await findings(page)).toEqual([]);
      if (width === 360)
        for (const button of await sheet(page).locator("a,button").all()) {
          const box = await button.boundingBox();
          expect(box?.height, await button.innerText()).toBeGreaterThanOrEqual(
            44,
          );
          expect(box?.width).toBeGreaterThanOrEqual(44);
        }
    });

  test("a change beyond the first 500 sites requires a new look before the next poll", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    const { before_start } = await call(page, "/matching");
    const sites = Array.from({ length: 501 }, (_, n) => ({
      id: "board" + n,
      name: "Company " + n,
      version: 1,
      kind: "greenhouse",
      enabled: true,
      schedule: { kind: "interval", minutes: 60 },
      config: {},
    }));
    const checks = await showChecks(page, "off", {
      waiting: 0,
      before_start: {
        ...before_start,
        sources: Object.fromEntries(sites.map((s) => [s.id, s.version])),
      },
    });
    await page.route(/\/api\/v1\/sources\?/, (route) => {
      const offset = Number(
        new URL(route.request().url()).searchParams.get("offset"),
      );
      return route.fulfill({
        json: { total: sites.length, items: sites.slice(offset, offset + 500) },
      });
    });
    await open(page, "setup?step=done");
    await press(page, "Show all 501 sites");
    await expect(sheet(page)).toContainText("Company 500");
    const last = sites[500];
    last.name = "Red Elm";
    last.version++;
    checks.before_start!.sources[last.id] = last.version;
    await press(page, "Start looking");
    await expect(sheet(page).getByRole("alert")).toContainText("sites changed");
    await press(page, "Look again");
    await press(page, "Show all 501 sites");
    await expect(sheet(page)).toContainText("Red Elm");
  });

  test("leaving while Start checks the saved facts does not release a late request", async ({
    page,
  }) => {
    await developer(page);
    await chooseHarness(page);
    await read(page);
    let release!: () => void;
    const wait = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(
      "**/api/v1/career/background",
      async (route) => {
        await wait;
        await route.fallback();
      },
      { times: 1 },
    );
    const requests: unknown[] = [];
    page.on("request", (r) => {
      if (r.method() === "PATCH" && r.url().endsWith("/matching"))
        requests.push(r.postDataJSON());
    });
    const pending = page.waitForRequest("**/api/v1/career/background");
    await press(page, "Start search and checks");
    await pending;
    await sheet(page).getByRole("link", { name: "Go on tomorrow" }).click();
    await expect(page).toHaveURL(/#today$/);
    release();
    const back = page.getByRole("link", { name: "Go to Start" });
    await expect(back).toHaveClass(/main/);
    await back.click();
    await expect(
      sheet(page).getByRole("button", { name: "See what goes" }),
    ).toBeVisible();
    expect(requests).toEqual([]);
  });

  test("a poll cannot approve a different board on the same schedule", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await page.clock.install();
    const site = await call(page, "/sources", "POST", {
      name: "Red Elm",
      kind: "greenhouse",
      config: { board: "redelm" },
      enabled: true,
    });
    await open(page, "setup?step=done");
    await page.reload();
    await expect(sheet(page)).toContainText("Red Elm");
    await call(page, `/sources/${site.id}`, "PATCH", {
      expected_version: site.version,
      name: "Blue Elm",
      config: { board: "blueelm" },
    });
    const poll = page.waitForResponse("**/api/v1/matching");
    await page.clock.fastForward(31000);
    await poll;
    await expect(sheet(page)).toContainText("Red Elm");
    await press(page, "Look again");
    await expect(sheet(page)).toContainText("Blue Elm");
    expect((await call(page, "/collection/runs")).total).toBe(0);
  });

  test("Start accepts the reviewed list without a separate confirmation", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await call(page, "/settings", "PATCH", {
      expected_version: 0,
      city: { id: 2867714, km: 25 },
    });
    await open(page, "setup?step=done");
    await expect(sheet(page)).toContainText(
      "1 reviewed source for your places.",
    );
    await expect(sheet(page)).toContainText("Arbeitnow Germany");
    await expect(
      sheet(page).getByRole("link", { name: "Change the list" }),
    ).toHaveAttribute("href", "#sources/reviewed?from=setup");
    expect((await call(page, "/collection/runs")).total).toBe(0);
    await sheet(page)
      .getByRole("button", { name: "Start looking" })
      .press("Enter");
    await expect(page).toHaveURL(/#today$/);
    expect((await call(page, "/collection/runs")).total).toBe(1);
  });

  test("Review shows the outgoing city for a board confirmed before Start", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    const { before_start } = await call(page, "/matching");
    const board = {
      id: "managed_example",
      version: 1,
      enabled: true,
      managed: true,
      kind: "radancy",
      name: "Example Works",
      config: {},
      schedule: { kind: "interval", minutes: 1440 },
    };
    await page.route(/\/api\/v1\/sources\?/, (route) =>
      route.fulfill({ json: { total: 1, items: [board] } }),
    );
    await showChecks(page, "off", {
      waiting: 0,
      before_start: {
        ...before_start,
        sources: { [board.id]: board.version },
        reviewed: { names: [], searches: ["Munich"], digest: "saved" },
      },
    });
    await open(page, "setup?step=done");
    const where = sheet(page).getByRole("region", { name: "Where chai looks" });
    await expect(where).toContainText("Example Works");
    await expect(where).toContainText("Chai sends “Munich” to some sources.");
    await expect(where).not.toContainText("0 reviewed sources");
  });

  test("the reviewed sources wait through a reload and a visit to Street", async ({
    page,
  }) => {
    await open(page, "setup?step=jobs");
    await expect(sheet(page)).toContainText(
      "Chai checks most reviewed sources every 30 minutes.",
    );
    await press(page, "See the list");
    await page.getByRole("button", { name: "Confirm", exact: true }).click();
    await expect(current(page)).toHaveText("Review");
    await expect(
      page.getByRole("link", { name: "Search job sites" }),
    ).toHaveAttribute("href", "#sources/names?from=setup");
    await collect();
    expect((await call(page, "/collection/runs")).total).toBe(0);
    await page.reload();
    await page.getByRole("link", { name: "Go on tomorrow" }).click();
    await page.getByRole("link", { name: "Go to Start" }).click();
    await press(page, "Start looking");
    await expect(page).toHaveURL(/#today$/);
    expect((await call(page, "/collection/runs")).total).toBe(1);
    await collect();
    await page.reload();
    await open(page, "setup?step=done");
    await press(page, "Back");
    await expect(sheet(page)).toContainText("Your choice is saved");
    await expect(sheet(page)).toContainText("Your source works.");
  });

  test("the job list and the sites show how to start instead of promising a visit", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await call(page, "/sources", "POST", {
      name: "Example",
      kind: "greenhouse",
      config: { board: "example" },
      enabled: true,
    });
    await open(page, "jobs");
    await page.reload();
    const start = page.getByRole("link", { name: "Go to Start" });
    await expect(start.first()).toHaveAttribute("href", "#setup?step=done");
    await expect(
      page.getByText(/That is all for today|Next check at|checked next at/),
    ).toHaveCount(0);
    await open(page, "sources");
    await expect(start).toBeVisible();
    await expect(page.getByText(/^Next check /)).toHaveCount(0);
    await page.getByRole("button", { name: "More about Example" }).click();
    const source = page.getByRole("region", { name: "Example", exact: true });
    await expect(
      source.getByRole("link", { name: "Go to Start" }),
    ).toBeVisible();
    await source.getByRole("button", { name: "Pause", exact: true }).click();
    await source.getByRole("button", { name: "Go on", exact: true }).click();
    await page
      .locator(".ch-slip")
      .getByRole("link", { name: "Go to Start" })
      .click();
    await expect(current(page)).toHaveText("Review");
    expect((await call(page, "/collection/runs")).total).toBe(0);
  });

  for (const pause of ["one source", "all checks"])
    test(`after pausing ${pause}, the way back to the sources comes before Start`, async ({
      page,
    }) => {
      await expect(heading(page)).toHaveText("Street");
      await call(page, "/sources", "POST", {
        name: "Example",
        kind: "greenhouse",
        config: { board: "example" },
        enabled: pause === "all checks",
      });
      if (pause === "all checks")
        await call(page, "/collection", "PATCH", {
          enabled: false,
          expected_version: (await call(page, "/collection")).version,
        });
      await open(page, "jobs");
      await page.reload();
      const start = page.getByRole("link", { name: "Go to Start" });
      const sources = page.getByRole("link", { name: "See the sources" });
      await expect(sources.last()).toBeVisible();
      await expect(start).toHaveCount(0);
      await sources.last().click();
      await expect(
        page.getByRole("button", { name: "More about Example" }),
      ).toBeVisible();
      await expect(start).toHaveCount(0);
      if (pause === "one source")
        await page.getByRole("button", { name: "More about Example" }).click();
      await page.getByRole("button", { name: "Go on", exact: true }).click();
      await expect(start.first()).toBeVisible();
      expect((await call(page, "/collection/runs")).total).toBe(0);
    });

  test("Start is in reach with an ad already in the list", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await expect(heading(page)).toHaveText("Street");
    await call(page, "/sources", "POST", {
      name: "Example",
      kind: "greenhouse",
      config: { board: "example" },
      enabled: true,
    });
    await call(page, "/jobs", "POST", {
      title: "Teacher",
      company: "Example",
      posting: "Teach mathematics.",
    });
    await open(page, "jobs");
    await page.reload();
    await expect(
      page.getByRole("link", { name: "Teacher" }).first(),
    ).toBeVisible();
    await expect(page.getByRole("link", { name: "Go to Start" })).toBeVisible();
    await fitsViewport(page);
  });

  test("the first steps go on where they were left, and stay there", async ({
    page,
  }) => {
    // A new chai begins with the AI, until that is answered.
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=ai$/);
    await open(page, "today");
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=ai$/);
    await press(page, "Go on without an AI");
    await expect(page).toHaveURL(/#setup\?step=cv$/);
    await open(page, "today");
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=cv$/);
    await press(page, "Later");
    await expect(page).toHaveURL(/#setup\?step=about&ask=name$/);
    await page.getByLabel("Your name").fill("Alex Example");
    await press(page, "Go on");
    await expect(heading(page)).toHaveText("What work do you look for?");
    await open(page, "today");
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=about&ask=work$/);
    await words(page).fill("Teacher");
    await press(page, "Go on");
    await expect(heading(page)).toHaveText("Where do you want to work?");
    await open(page, "today");
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=jobs$/);
  });

  test("who has begun without the question about the AI does not land there", async ({
    page,
  }) => {
    await open(page, "setup?step=about&ask=name");
    await page.getByLabel("Your name").fill("Alex Example");
    await press(page, "Go on");
    await expect(heading(page)).toHaveText("What work do you look for?");
    await open(page, "today");
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=about&ask=work$/);
  });

  test("who has only said what they rule out does not land at the AI either", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    const { sections } = await call(page, "/preferences");
    await call(page, "/preferences/ruled_out", "PUT", {
      expected_version: sections.find(
        ({ section }: { section: string }) => section === "ruled_out",
      ).version,
      items: [{ text: "Jobs that need fluent French" }],
    });
    await page.reload();
    await open(page, "setup");
    await expect(page).toHaveURL(/#setup\?step=about&ask=name$/);
  });

  test("a CV that was brought in fills in what comes next", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await offerReading(
      page,
      [
        {
          kind: "experience",
          title: "Ward Nurse",
          organization: "Fern Clinic",
        },
        { kind: "language", title: "German (native)" },
        { kind: "language", title: "English C1" },
      ],
      "Alex Example",
    );
    await open(page, "setup?step=cv");
    await page.reload();
    await expect(sheet(page)).toContainText(
      "Then you type less: the next step offers what stands in it.",
    );
    await page
      .getByLabel("Paste its text here")
      .fill(
        "Alex Example\nalex@example.org\n\nExperience\nWard Nurse, Fern Clinic\n2020 - Present\n\nLanguages\nGerman (native), English C1",
      );
    await press(page, "Read it");
    await page.getByRole("button", { name: "Allow and read once" }).click();
    await page.getByRole("button", { name: /^Add \d/ }).click();
    await expect(heading(page)).toHaveText("Is this right?");
    await expect(page.getByLabel("Your name")).toHaveValue("Alex Example");
    await job(page, /^German/).check();
    await press(page, "Go on");
    await expect(job(page, /^Ward Nurse/)).not.toBeChecked();
  });

  for (const [written, offered] of [
    [
      "English, C1\nGerman, A2",
      ["English “English, C1”", "German “German, A2”"],
    ],
    ["German | A2", ["German “German | A2”"]],
    [
      "English\nFull professional proficiency\nGerman\nElementary proficiency",
      ["English", "German"],
    ],
    [
      "German A2 English C1",
      ["German “German A2 English C1”", "English “German A2 English C1”"],
    ],
    [
      "English (C1)\nGerman (B1 in progress)",
      ["English “English (C1)”", "German “German (B1 in progress)”"],
    ],
  ] as const)
    test(`the CV says “${written.replaceAll("\n", " / ")}” and nothing is ticked`, async ({
      page,
    }) => {
      await expect(heading(page)).toHaveText("Street");
      await offerReading(
        page,
        [
          {
            kind: "experience",
            title: "Ward Nurse",
            organization: "Fern Clinic",
          },
          ...written
            .split("\n")
            .map((title) => ({ kind: "language" as const, title })),
        ],
        "Alex Example",
      );
      await open(page, "setup?step=cv");
      await page.reload();
      await page
        .getByLabel("Paste its text here")
        .fill(
          `Alex Example\nalex@example.org\n\nExperience\nGerman Teacher, Fern School\n2020 - Present\n\nLanguages\n${written}`,
        );
      await press(page, "Read it");
      await page.getByRole("button", { name: "Allow and read once" }).click();
      await page.getByRole("button", { name: /^Add \d/ }).click();
      const named = sheet(page).getByRole("group", {
        name: "Your profile names these",
      });
      await expect(named.locator("label")).toHaveText([...offered]);
      for (const box of await named.getByRole("checkbox").all())
        await expect(box).not.toBeChecked();
      await expect(chips(page)).toHaveCount(0);
    });

  for (const [way, bring] of [
    [
      "type it by hand",
      async (page: Page) => {
        await expect(
          sheet(page).getByRole("button", { name: "Add work" }),
        ).toBeVisible();
        await press(page, "Add work");
        await page.getByLabel("Job title").fill("Ward nurse");
        await page
          .getByRole("button", { name: "Keep it", exact: true })
          .click();
        await expect(current(page)).toHaveText("Review");
        await expect(sheet(page)).toContainText("1 entry");
        expect((await call(page, "/workspace/context")).career).toHaveLength(1);
      },
    ],
    ["pass it over", (page: Page) => press(page, "Go on")],
    [
      "add it",
      async (page: Page) => {
        await offerReading(page, [
          {
            kind: "experience",
            title: "Ward Nurse",
            organization: "Fern Clinic",
          },
        ]);
        await page.reload();
        await page
          .getByLabel("Paste its text here")
          .fill("Experience\nWard Nurse, Fern Clinic\n2020 - Present");
        await press(page, "Read it");
        await page.getByRole("button", { name: "Allow and read once" }).click();
        await page.getByRole("button", { name: /^Add \d/ }).click();
      },
    ],
  ] as const)
    test(`who lacks only the CV is done once they ${way}`, async ({ page }) => {
      await expect(heading(page)).toHaveText("Street");
      await call(page, "/career/profile", "PATCH", {
        name: "Alex Example",
        expected_version: (await call(page, "/career/profile")).version,
      });
      const { sections } = await call(page, "/preferences");
      await call(page, "/preferences/looking_for", "PUT", {
        expected_version: sections.find(
          ({ section }: { section: string }) => section === "looking_for",
        ).version,
        items: [{ text: "Roles: Nurse" }],
      });
      await call(page, "/jobs", "POST", { url: "https://jobs.example.test/1" });
      await page.reload();
      await open(page, "setup");
      await expect(page).toHaveURL(/#setup\?step=cv$/);
      await bring(page);
      await expect(current(page)).toHaveText("Review");
    });

  test("a company is visited only after Start", async ({ page }) => {
    await open(page, "setup?step=about&ask=work");
    await words(page).fill("platform engineer");
    await press(page, "Go on");
    await expect(heading(page)).toHaveText("Where do you want to work?");
    await open(page, "setup?step=jobs");
    await press(page, "Follow a company");
    const board = `synthetic${Date.now()}`;
    const form = page.getByRole("dialog", { name: "Add a source" });
    await form
      .getByLabel("Their careers page")
      .fill(`https://boards.greenhouse.io/${board}`);
    await page.route("**/api/v1/sources/preview", (route) => route.abort());
    await form.getByRole("button", { name: "Test it" }).click();
    await form.getByRole("button", { name: "Follow this company" }).click();
    await expect(current(page)).toHaveText("Review");
    expect((await call(page, "/collection/runs")).total).toBe(0);
    await press(page, "Start looking");
    await expect(page).toHaveURL(/#today$/);
    const name = board[0].toUpperCase() + board.slice(1);
    await open(page, "sources");
    const row = page.getByRole("row", { name });
    await expect(row).toContainText("Waiting for its turn");
    await collect();
    await page.reload();
    await expect(row).toContainText("1 new");
  });
  test("Review distinguishes an unchecked reading from earlier imports", async ({
    page,
  }) => {
    await expect(heading(page)).toHaveText("Street");
    await call(page, "/career/import", "POST", {
      entries: [
        {
          title: "Assistant",
          organization: "Fern Clinic",
          highlights: ["Helped on rounds."],
        },
        {
          title: "Ward nurse",
          organization: "Fern Clinic",
          highlights: ["Made rounds."],
          cv_sources: [{ 1: "Rounds" }],
        },
      ],
    });
    await open(page, "setup?step=done");
    await expect(sheet(page)).toContainText(
      "Job checks can use this job and this line only after you check them.",
    );
    await expect(sheet(page)).not.toContainText("before you check them");
  });
});

test("Antigravity alone is selected before any permission is given", async ({
  page,
}) => {
  const sent = await permissions(page);
  const programs = await showAi(page, {
    antigravity: antigravity({ permission: null }),
  });
  await go(page, "setup?step=ai");
  const first = sheet(page);
  await expect(
    first.getByRole("radio", { name: /^Antigravity, by Google/ }),
  ).toBeChecked();
  await expect(first.getByRole("radio")).toHaveCount(2);
  await expect(first.getByRole("link", { name: /^Get / })).toHaveCount(2);
  await expect(first).toContainText(
    "Gemini Helium (Medium) for job checks and everything else.",
  );
  await expect(first).not.toContainText(/effort|Google stores/);
  await expect(first).toContainText("tool server “Notes”");
  await fitsViewport(page);
  await first
    .getByRole("button", { name: "Not now", exact: true })
    .press("Enter");
  await expect(current(page)).toHaveText("Your CV");
  expect(programs.antigravity.permission).toBeNull();
  expect(sent).toEqual([]);
});

test("the person picks one Paris, keeps their own words and can clear the city", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  const city = page.getByLabel("City", { exact: true });
  const km = page.getByLabel("Within (km)");
  await expect(km).toHaveValue("30");
  await city.fill("Paris");
  const france = sheet(page).getByRole("button", {
    name: "Paris, Île-de-France, France",
  });
  const texas = sheet(page).getByRole("button", {
    name: "Paris, Texas, United States",
  });
  await expect(texas).toBeVisible();
  await press(page, "Go on");
  await expect(city).toBeFocused();
  await city.press("ArrowDown");
  await expect(france).toBeFocused();
  await france.press("Enter");
  await km.fill("201");
  await press(page, "Go on");
  await expect(km).toBeFocused();
  await km.fill("34");
  await words(page).fill("Remote in Europe");
  await lives(page).selectOption("Germany");
  await page.reload();
  await expect(km).toHaveValue("34");
  await expect(words(page)).toHaveValue("Remote in Europe");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  const saved = await call(page, "/preferences");
  expect(saved.settings.city).toMatchObject({
    name: "Paris",
    country: "France",
    km: 34,
  });
  expect(saved.settings.country).toBe("DE");
  expect(await sentences(page, "looking_for")).toContain(
    "Where: Remote in Europe",
  );
  await press(page, "Back");
  await press(page, "Clear city");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect((await call(page, "/preferences")).settings.city).toBeNull();
  await press(page, "Back");
  await expect(words(page)).toHaveValue("Remote in Europe");
});

test("a failed city lookup can be tried again and an unknown town can stay in words", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  await page.route(
    "**/collection?place=*",
    (route) => route.fulfill({ status: 503, json: {} }),
    { times: 1 },
  );
  const city = page.getByLabel("City", { exact: true });
  await city.fill("Frankfurt");
  await press(page, "Try again");
  await expect(
    sheet(page).getByText("Frankfurt (Oder), Brandenburg, Germany"),
  ).toBeVisible();
  await fitsViewport(page);
  await city.fill("Imaginarytown");
  await expect(sheet(page)).toContainText("Chai could not find this town.");
  await press(page, "Clear city");
  await words(page).fill("Imaginarytown");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect(await sentences(page, "looking_for")).toContain(
    "Where: Imaginarytown",
  );
});

test("an older city choice waits while the owner reads the newer one", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  await page.getByLabel("City", { exact: true }).fill("Paris");
  await press(page, "Paris, Texas, United States");
  const settings = (await call(page, "/preferences")).settings;
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    city: { id: 2988507, km: 45 },
  });
  await press(page, "Go on");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "The city is not kept.",
  );
  await expect(sheet(page)).toContainText(
    "Within 45 km of Paris, Île-de-France, France",
  );
  expect((await call(page, "/preferences")).settings.city.country).toBe(
    "France",
  );
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  expect((await call(page, "/preferences")).settings.city.state).toBe("Texas");
});

test("the landmark beside a namesake stays with the city after saving", async ({
  page,
}) => {
  await go(page, "setup?step=about&ask=place");
  await page.getByLabel("City", { exact: true }).fill("San Antonio");
  await press(page, "Show more cities");
  const name = "San Antonio, Central Luzon, Philippines";
  const subic = name + " (17.3 km from Subic)";
  const papaya = name + " (2.7 km from Papaya)";
  await expect(sheet(page).getByRole("button", { name: subic })).toBeVisible();
  await press(page, papaya);
  await expect(sheet(page)).toContainText(papaya);
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Who walks your street?");
  await press(page, "Back");
  await page.reload();
  await expect(sheet(page)).toContainText(papaya);
  await fitsViewport(page);
});
