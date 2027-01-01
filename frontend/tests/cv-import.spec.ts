import type { Schema } from "../src/api/client";
import { test, expect, type Page } from "./fixtures";
import {
  alarm,
  offerReading,
  entryByTitle,
  linesOf,
  sheet,
  slip,
  told,
} from "./cv";
import {
  antigravity,
  allowMeanwhile,
  MEANWHILE,
  program,
  showAi,
  showChecks,
} from "./matching";
import { call, findings, fitsViewport, go, settled } from "./session";

// Bring in an old CV (#profile/import): bring, allow, read, check. The AI is
// invented: the tests answer for it, and no program is started.

const choiceChanged =
  "The model or effort changed. Load the page again before you allow it.";
const READ = "**/api/v1/career/import/read";
const PREPARE = "**/api/v1/career/import/prepare";
const count = async (page: Page) =>
  (await call(page, "/career/entries?limit=1")).total as number;

/** Paste a text and go on to the question. */
async function paste(page: Page, text: string) {
  await go(page, "profile/import");
  await page.getByLabel("The text of your CV").fill(text);
  await page.getByRole("button", { name: "Go on" }).click();
}
/** One entry that was found, beside its old lines. */
const found = (page: Page, name: string) =>
  page
    .locator(".cv-found")
    .filter({ has: page.getByRole("checkbox", { name, exact: true }) });

/** A preview after the owner allows a reading. */
async function read(page: Page, entries: Schema<"CVEntry">[]) {
  await offerReading(page, entries);
  await paste(page, entries.map((e) => e.title).join("\n"));
  await page.getByRole("button", { name: "Allow and read once" }).click();
}
const ward = {
  kind: "experience" as const,
  title: "Ward Nurse",
  organization: "Fern Clinic",
};
const skillList = {
  kind: "skill" as const,
  title: "Skills",
  skills: ["First aid", "Wound care"],
};
const fact = (text: string, id = "1.1") => ({
  id,
  text,
  lines: [1],
  missing: false,
});
const ANSWER: Schema<"Preview"> = {
  questions: [],
  looks_for: [],
  profile: { values: { name: "Someone Else" }, lines: [1], marks: [] },
  entries: [
    {
      values: {
        kind: "experience",
        title: "Ward nurse",
        organization: "Fern Clinic",
        facts: ["Trained eight colleagues.", "Built the rota."].map(
          (text, i) => ({
            id: String(i),
            text,
            lines: [3],
            missing: false,
          }),
        ),
      },
      lines: [2, 3],
      marks: ["missing_lines"],
    },
    {
      values: { kind: "education", title: "Nursing" },
      lines: [4],
      marks: [],
    },
  ],
  lines: {
    1: "Someone Else",
    2: "Ward nurse, Fern Clinic",
    3: "Trained eight colleagues. Built the rota.",
    4: "Nursing",
    5: "Volunteer at the repair cafe",
  },
  unused: { 5: "Volunteer at the repair cafe" },
};

test("change volunteering before adding a job to Profile", async ({ page }) => {
  await read(page, [{ ...ward, employment: "volunteer" }]);
  const was = page.getByLabel("What it was");
  await expect(was).toHaveValue("volunteer");
  await was.selectOption({ label: "Internship" });
  await page.getByRole("button", { name: "Add 1 entry" }).click();
  await told(page, "Added 1 entry.");
  expect(await entryByTitle(page, ward.title)).toMatchObject({
    employment: "internship",
  });
});

test("after a failed Add, tabbing back keeps Choose or change facts in sight", async ({
  page,
}) => {
  await read(
    page,
    Array.from({ length: 3 }, (_, i) => ({
      ...ward,
      title: "Developer " + i,
      facts: [
        fact("Built Python services."),
        fact("Wrote the route planner.", "1.2"),
      ],
    })),
  );
  await page.route("**/api/v1/career/import", (route) => route.abort());
  const add = page.getByRole("button", { name: /^Add \d+ entries/ });
  await expect(add).toBeEnabled();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await add.click();
  await expect(alarm(page)).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: /^Change the text/ }).focus();
  const choose = page
    .getByRole("button", { name: /^Choose or change facts/ })
    .last();
  await choose.evaluate((button) => button.scrollIntoView({ block: "start" }));
  await page.keyboard.press("Shift+Tab");
  await expect(choose).toBeFocused();
  const row = (await page.locator(".cv-add").boundingBox())!;
  expect((await choose.boundingBox())!.y).toBeGreaterThanOrEqual(
    row.y + row.height,
  );
});

test("nothing is kept before it is added, and then it waits to be checked", async ({
  page,
}) => {
  await page.goto("/");
  const before = await count(page);
  await read(page, [
    {
      kind: "experience",
      title: "Data analyst",
      organization: "Example Retail",
      location: "Porto",
      dates: { kind: "period", start: "2016", end: "2019", current: false },
      facts: [
        fact("Built the weekly sales dashboard."),
        fact("Cleaned ten years of store data.", "1.2"),
      ],
    },
  ]);
  await expect(
    page.getByText("Nothing is kept until you add it."),
  ).toBeVisible();
  const analyst = found(page, "Data analyst, Example Retail");
  await expect(analyst).toContainText("2016 to 2019, months unknown, Porto");
  // One line of it can stay out.
  await analyst
    .getByRole("button", { name: /^Choose or change facts/ })
    .click();
  await analyst.getByRole("checkbox", { name: "Keep fact 2" }).uncheck();
  expect(await count(page)).toBe(before);
  await page.getByRole("button", { name: "Add 1 entry" }).click();
  await told(page, "Added 1 entry.");
  await expect(page).toHaveURL(/#profile$/);
  expect(await entryByTitle(page, "Data analyst")).toMatchObject({
    kind: "experience",
    organization: "Example Retail",
    verified: false,
    metadata: { location: "Porto" },
  });
  expect(await linesOf(page, "Data analyst")).toMatchObject([
    { text: "Built the weekly sales dashboard.", approved: false },
  ]);
  await slip(page, "Added")
    .getByRole("button", { name: "Start checking" })
    .click();
  await expect(page).toHaveURL(/#profile\/facts$/);
});

for (const back of [false, true])
  test(`after a lost answer ${back ? "and a new reading" : "a second press"} adds each entry once`, async ({
    page,
  }) => {
    await page.goto("/");
    const before = await count(page);
    await read(page, [
      {
        ...ward,
        facts: [
          fact(
            "Introduced a mentoring scheme together with the nurse manager, ward sister and two consultants.",
          ),
          fact("Cut patient falls by 20% in one year.", "1.2"),
        ],
      },
      {
        kind: "experience",
        title: "Backend Engineer",
        unsure: "which part is the employer?",
      },
    ]);
    // What chai is not sure about has no tick, and a question.
    await expect(
      page.getByText("2 entries found, 1 needs a look."),
    ).toBeVisible();
    await expect(page.getByText(/which part is the employer\?/)).toBeAttached();
    await page.getByRole("checkbox", { name: /^Backend Engineer/ }).check();
    await page.route(
      "**/api/v1/career/import",
      async (route) => {
        await route.fetch();
        await route.abort();
      },
      { times: 1 },
    );
    const add = page.getByRole("button", { name: "Add 2 entries" });
    await add.click();
    await expect(alarm(page)).toContainText(
      "Chai could not confirm that this was kept.",
    );
    if (back) {
      await page.getByRole("button", { name: /^Change the text/ }).click();
      await page.getByRole("button", { name: "Go on" }).click();
      await page.getByRole("button", { name: "Allow and read once" }).click();
      // It is there already, so nothing is ticked.
      await expect(
        page.getByText(/may be in your profile already/),
      ).toHaveCount(2);
      await expect(
        page.getByRole("button", { name: "Add 0 entries" }),
      ).toBeDisabled();
    } else {
      await add.click();
      await told(page, "Added 2 entries.");
    }
    expect(await count(page)).toBe(before + 2);
    expect(
      (await linesOf(page, "Ward Nurse")).map((line) => line.text),
    ).toEqual([
      "Introduced a mentoring scheme together with the nurse manager, ward sister and two consultants.",
      "Cut patient falls by 20% in one year.",
    ]);
  });

test("an old CV is added once, after a lost answer and in two windows", async ({
  page,
  context,
}) => {
  await page.goto("/");
  const before = await count(page);
  await read(page, [ward, skillList]);
  const add = (window: Page) =>
    window.getByRole("button", { name: "Add 2 entries" });
  await expect(add(page)).toBeVisible();
  // Another window shows the same two.
  const other = await context.newPage();
  await go(other, "profile/import");
  await expect(add(other)).toBeVisible();

  await page.route(
    "**/api/v1/career/import",
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await add(page).click();
  await expect(alarm(page)).toContainText("Chai could not confirm");
  await page.reload();
  await add(page).click();
  await told(page, "Added 2 entries.");
  expect(await count(page)).toBe(before + 2);

  await add(other).click();
  await told(
    other,
    "Some entries may already be in your profile. Check them before adding them.",
  );
  await expect(other.getByText(/may be in your profile already/)).toHaveCount(
    2,
  );
  await expect(
    other.getByRole("button", { name: "Add 0 entries" }),
  ).toBeDisabled();
  expect(await count(page)).toBe(before + 2);
});

test("a tick on a possible duplicate survives reopening a draft", async ({
  page,
}) => {
  await page.goto("/health");
  await call(page, "/career/import", "POST", {
    entries: [{ title: "Ward Nurse", organization: "Fern Clinic" }],
  });
  const before = await count(page);
  await read(page, [ward]);
  const box = page.getByRole("checkbox", { name: /^Ward Nurse/ });
  await expect(box).not.toBeChecked();
  await box.check();
  const saved = await page.evaluate(() =>
    JSON.parse(localStorage.getItem("chai-draft:cv-import")!),
  );
  expect(saved.found.entries[0].asks).toEqual([
    "this may be in your profile already.",
  ]);
  await page.reload();
  await expect(box).toBeChecked();
  await expect(
    page.getByText("Check this: this may be in your profile already.", {
      exact: true,
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Add 1 entry" }).click();
  await told(page, "Added 1 entry.");
  expect(await count(page)).toBe(before + 1);
});

test("each skill of an old CV stands on Profile once", async ({ page }) => {
  await read(page, [ward, skillList]);
  await page.getByRole("button", { name: "Add 2 entries" }).click();
  await told(page, "Added 2 entries.");
  const cv = page.locator("#content");
  const skills = cv.getByRole("region", { name: "Skills" });
  for (const skill of ["First aid", "Wound care"]) {
    await expect(skills.getByText(skill, { exact: true })).toBeVisible();
    await expect(cv.getByText(skill, { exact: true })).toHaveCount(1);
  }
  // The list itself is one row there, to be checked, changed or deleted.
  const list = skills.getByRole("article");
  await expect(list).toContainText("2 skills");
  await expect(list).toContainText("Not checked");
  await list.getByRole("button", { name: "Edit the list Skills" }).click();
  const edit = sheet(page, "Edit this entry");
  await expect(edit).toContainText("Wound care");
  await page.keyboard.press("Escape");
  await expect(edit).toHaveCount(0);
  await list.getByRole("link", { name: "Check 1 fact: Skills" }).click();
  await expect(page.getByText("Skills: First aid, Wound care")).toBeVisible();
  // A press right after a new fact came is not taken.
  await page.waitForTimeout(450);
  await page.getByRole("button", { name: "Yes, it is true" }).click();
  await page.getByRole("link", { name: "Back to Profile" }).click();
  await expect(list.getByText("Checked", { exact: true })).toBeVisible();
  await expect(list.getByRole("link")).toHaveCount(0);
});

test("an AI reads the text only after the question was answered", async ({
  page,
}) => {
  await showAi(page, {
    claude: program(),
    codex: program("signed_in", {
      account: "work@example.org",
      login_version: "a".repeat(64),
    }),
  });
  let asked: unknown = null;
  await page.route(READ, (route) => {
    asked = route.request().postDataJSON();
    return route.fulfill({ json: ANSWER });
  });
  await paste(page, "Someone Else, someone@example.org\nWard nurse");
  // Two are signed in and none was chosen yet, so nothing can be sent.
  const question = page.getByRole("group", { name: "Allow" });
  await expect(question).toContainText("Which AI may chai ask?");
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await expect(allow).toHaveCount(0);
  const claude = question.getByRole("radio", {
    name: "Claude Code, by Anthropic Signed in as reader@example.org, Example plan",
  });
  const codex = question.getByRole("radio", {
    name: "Codex, by OpenAI Signed in as work@example.org, Example plan",
  });
  await expect(claude).not.toBeChecked();
  await expect(codex).not.toBeChecked();
  expect(await findings(page)).toEqual([]);
  await claude.click();
  await expect(claude).toBeFocused();
  await expect(claude).toBeChecked();
  await expect(question).toContainText(
    /May (Claude Code|Codex) read this once/,
  );
  await expect(question).toContainText(
    "goes to Anthropic, as reader@example.org",
  );
  await question.getByLabel("Name to take out").fill("Someone Else");
  await expect(question).toContainText("[name], [email]");
  await expect(question).toContainText("A postal address");
  await expect(
    question.getByRole("button", { name: /Ward nurse/ }),
  ).toHaveCount(0);
  await question.getByText("Show all 2 lines").click();
  await question.getByRole("button", { name: /Ward nurse/ }).click();
  await expect(
    question.getByRole("button", { name: /Ward nurse stays here/ }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(question.locator("s")).toHaveText("Ward nurse");
  await expect(question).toContainText("2: [removed]");
  await expect(question).toContainText("an account from your employer");
  expect(asked).toBeNull();
  // The other program gets it when it is chosen.
  await codex.click();
  await expect(question).toContainText("goes to OpenAI, as work@example.org");
  await allow.click();
  await expect(
    page.getByText("3 entries found, 1 needs a look."),
  ).toBeVisible();
  expect(asked).toEqual({
    text: "Someone Else, someone@example.org\nWard nurse",
    name: "Someone Else",
    sent: "[name], [email]\n[removed]",
    provider: "codex",
    account: "work@example.org",
    login_version: "a".repeat(64),
    model: "gpt-6.2-sol",
    effort: "medium",
    allow_once: true,
  });
  // The name that is there already stays.
  await expect(
    page.getByText("Already in your profile and not changed: Name."),
  ).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: "Ward nurse, Fern Clinic" }),
  ).not.toBeChecked();
  await page.getByRole("checkbox", { name: "Ward nurse, Fern Clinic" }).check();
  await expect(page.getByText("1 line was not used")).toBeVisible();
  await page.getByRole("button", { name: "Add it as an entry" }).click();
  await page.getByRole("button", { name: "Add 3 entries" }).click();
  await told(page, "Added 3 entries.");
  expect((await call(page, "/career/profile")).name).toBe("Alex Morgan");
  expect(
    await entryByTitle(page, "Volunteer at the repair cafe"),
  ).toMatchObject({ kind: "other" });
});

test("an old CV goes to the AI that checks jobs, and to no other one unasked", async ({
  page,
}) => {
  const shown = await showAi(page, {
    claude: program("signed_in", { account: "work@example.org" }),
    codex: program(),
  });
  await showChecks(page, "off", { harness: "codex" });
  await paste(page, "Ward nurse");
  const question = page.getByRole("group", { name: "Allow" });
  await expect(question).toContainText("goes to OpenAI, as reader@example.org");

  // It is signed out now, and the other one is not taken in its place.
  const { codex } = shown;
  shown.codex = program("signed_out");
  await page.reload();
  await expect(question).toContainText("Codex is signed out.");
  await expect(question).toContainText("You chose Codex for the job checks.");
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await expect(allow).toHaveCount(0);
  await question.getByRole("radio", { name: /^Claude Code/ }).click();
  await expect(question).toContainText(
    "goes to Anthropic, as work@example.org",
  );
  await expect(allow).toBeVisible();

  await page.reload();
  await expect(question).toContainText("Codex is signed out.");
  shown.codex = codex;
  await question.getByRole("button", { name: "Look again" }).click();
  await expect(question).toContainText("goes to OpenAI, as reader@example.org");
});

test("the question names the model and the effort that will read it", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "today");
  await call(page, "/preparation", "PATCH", {
    provider: "codex",
    model: "example-model",
    effort: "high",
  });
  await page.route(READ, (route) =>
    route.fulfill({
      status: 504,
      json: { error: { code: "timeout", message: "", details: null } },
    }),
  );
  await paste(page, "Ward nurse");
  const question = page.getByRole("group", { name: "Allow" });
  await expect(question).not.toContainText("It uses");
  await question.getByRole("radio", { name: /^Claude Code/ }).click();
  await expect(question).toContainText("It uses Opus with medium effort.");
  await question.getByRole("radio", { name: /^Codex/ }).click();
  await expect(question).toContainText(
    "It uses example-model with high effort.",
  );
  await expect(
    question.getByRole("link", { name: "Change it in Settings" }),
  ).toHaveAttribute("href", "#settings?section=preparation");
  await question.getByRole("button", { name: "Allow and read once" }).click();
  await expect(alarm(page)).toContainText(
    "It took longer than 15 minutes. A lower effort is faster.",
  );
});

test("a model chosen after the question was read has to be allowed anew", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  const asked: unknown[] = [];
  await page.route(READ, (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill(
      asked.length > 1
        ? { json: ANSWER }
        : {
            status: 409,
            json: { error: { code: "choice_changed", message: choiceChanged } },
          },
    );
  });
  await paste(page, "Ward nurse");
  const question = page.getByRole("group", { name: "Allow" });
  const allow = question.getByRole("button", { name: "Allow and read once" });
  await expect(question).toContainText("It uses Opus with medium effort");
  await call(page, "/preparation", "PATCH", {
    provider: "claude",
    model: "opus",
    effort: "high",
  });
  await allow.click();
  await expect(alarm(page)).toContainText(
    "Load the page again before you allow it.",
  );
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(question).toContainText("It uses Opus with high effort.");
  await allow.click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  expect(asked).toMatchObject([
    { model: "opus", effort: "medium" },
    { model: "opus", effort: "high" },
  ]);
});

test("Look again keeps its place when only the choice of model could not be read", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  let silent = true;
  await page.route("**/api/v1/preparation", (route) =>
    silent
      ? route.fulfill({
          status: 404,
          json: { error: { code: "not_found", message: "" } },
        })
      : route.fallback(),
  );
  await paste(page, "Ward nurse");
  const look = page.getByRole("button", { name: "Look again" });
  await expect(look).toBeVisible();
  silent = false;
  await look.press("Enter");
  await expect(
    page.getByRole("heading", {
      name: /May (Claude Code|Codex) read this once/,
    }),
  ).toBeFocused();
});

test("an account from before is not shown when chai cannot look again", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page, { claude: program() });
  let silent = false;
  await page.route(/\/api\/v1\/ai(\?|$)/, (route) =>
    silent
      ? route.fulfill({
          status: 500,
          json: { error: { code: "internal", message: "", details: null } },
        })
      : route.fallback(),
  );
  await paste(page, "Ward nurse");
  const main = page.getByRole("main");
  await expect(main).toContainText("goes to Anthropic, as reader@example.org");
  await go(page, "today");
  silent = true;
  await page.clock.fastForward(31_000);
  await go(page, "profile/import");
  await expect(main).toContainText("Chai could not look for them.", {
    timeout: 15_000,
  });
  await expect(main).not.toContainText("reader@example.org");
  await expect(
    page.getByRole("button", { name: "Allow and read once" }),
  ).toHaveCount(0);

  silent = false;
  await page.getByRole("button", { name: "Look again" }).press("Enter");
  await expect(
    page.getByRole("heading", {
      name: /May (Claude Code|Codex) read this once/,
    }),
  ).toBeFocused();
});

test("a double click on Look again does not allow what appears under it", async ({
  page,
}) => {
  const sent: unknown[] = [];
  await page.route(READ, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  const shown = await showAi(page, {
    claude: program(),
    codex: program("signed_out"),
  });
  await showChecks(page, "off", { harness: "codex" });
  await paste(page, "Ward nurse");
  const look = page.getByRole("button", { name: "Look again" });
  /** The first, second or third press of one row of clicks. */
  const press = async (clickCount: number) => {
    await page.mouse.down({ clickCount });
    await page.mouse.up({ clickCount });
  };

  shown.codex = program();
  await look.hover();
  await press(1);
  const allow = page.getByRole("button", { name: "Allow and read once" });
  // In some windows it comes right under the pointer.
  await allow.hover();
  await press(2);
  await press(3);
  await settled(page);
  expect(sent).toEqual([]);
  await press(1);
  await expect.poll(() => sent).toMatchObject([{ provider: "codex" }]);
});

for (const way of MEANWHILE)
  test(`only what was read is allowed for an old CV when ${way.what}`, async ({
    page,
  }) => {
    const sent: unknown[] = [];
    await page.route(READ, (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ json: ANSWER });
    });
    const question = page.getByRole("group", { name: "Allow" });
    const allow = "Allow and read once";
    await allowMeanwhile(
      page,
      way,
      async () => {
        await paste(page, "Ward nurse");
        return question;
      },
      allow,
      () => sent,
    );
    if (!("goOn" in way)) return;
    // The way on is to read who gets it now, and what.
    expect(await findings(page)).toEqual([]);
    const { role, name } = way.goOn;
    await question.getByRole(role, { name }).click();
    await expect(question).toContainText(`as ${way.account}`);
    await question.getByRole("button", { name: allow }).click();
    await expect.poll(() => sent).toMatchObject([{ account: way.account }]);
  });

test("the skills of a job are named as such before anything is added", async ({
  page,
}) => {
  const [nurse, school] = ANSWER.entries;
  const list = { kind: "skill", title: "Skills", skills: ["Excel", "Triage"] };
  await showAi(page, { claude: program() });
  await page.route(READ, (route) =>
    route.fulfill({
      json: {
        ...ANSWER,
        entries: [
          { ...nurse, values: { ...nurse.values, skills: ["Excel", "Rotas"] } },
          school,
          { values: list, lines: [5], marks: [] },
        ],
      },
    }),
  );
  await paste(page, "Ward nurse");
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(
    found(page, "Ward nurse, Fern Clinic").getByText(/^Skills: Excel .*Rotas/),
  ).toBeVisible();
  await expect(found(page, "Nursing").getByText(/^Skills/)).toHaveCount(0);
  // The list is called Skills already.
  await expect(
    found(page, "Skills").getByText(/^Excel .*Triage/),
  ).toBeVisible();
  await fitsViewport(page);
});

test("a skill can have its usual name and be left out on its own", async ({
  page,
}) => {
  const lines = {
    1: "Platform engineer, Elmbridge Maps",
    2: "Ran a k8s cluster.",
    3: "Wrote SQL queries for Postgres.",
  };
  await showAi(page, { codex: program() });
  await page.route(READ, (route) =>
    route.fulfill({
      json: {
        ...ANSWER,
        lines,
        unused: {},
        entries: [
          {
            values: {
              kind: "experience",
              title: "Platform engineer",
              organization: "Elmbridge Maps",
              skills: ["Kubernetes", "SQL", "PostgreSQL"],
              skill_lines: { Kubernetes: [2], SQL: [], PostgreSQL: [3] },
            },
            lines: [1, 2],
            marks: ["invalid_skills"],
          },
        ],
      },
    }),
  );
  await paste(page, Object.values(lines).join("\n"));
  await page.getByRole("button", { name: "Allow and read once" }).click();
  const job = found(page, "Platform engineer, Elmbridge Maps");
  await expect(job.getByText(/Chai left out a skill/)).toBeVisible();
  await expect(job.getByText(/^Skills:/)).toHaveText(
    "Skills: Kubernetes (from “Ran a k8s cluster.”), SQL (No matching line in your old CV.), PostgreSQL (from “Wrote SQL queries for Postgres.”)",
  );
  await expect(
    job.getByRole("checkbox", { name: /^Platform engineer/ }),
  ).toBeChecked();
  await job.getByRole("button", { name: /^Choose skills/ }).click();
  await job.getByRole("checkbox", { name: /^PostgreSQL/ }).uncheck();
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await job.getByRole("button", { name: /^Done choosing/ }).click();
  await expect(job.getByText(/^Skills:/)).not.toContainText("PostgreSQL");
  await page.getByRole("button", { name: "Add 1 entry" }).click();
  await told(page, "Added 1 entry.");
  expect((await entryByTitle(page, "Platform engineer")).skills).toEqual([
    "Kubernetes",
    "SQL",
  ]);
});

test("an account the program does not tell is said, and sent as unknown", async ({
  page,
}) => {
  await showAi(page, { codex: program("signed_in", { account: null }) });
  let account: unknown = "";
  await page.route(READ, (route) => {
    ({ account } = route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  await paste(page, "Ward nurse");
  await expect(
    page.getByText("Codex does not show which account is signed in."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  expect(account).toBeNull();
});

test("without a program that is ready the page says why", async ({ page }) => {
  await showAi(page, { claude: program("signed_out") });
  await go(page, "profile/import");
  await expect(
    page.getByRole("link", { name: "Type my facts" }),
  ).toHaveAttribute("href", /#profile$/);
  await expect(page.getByLabel("The text of your CV")).toHaveCount(0);
  await expect(
    page.getByText("A connected harness can read your CV."),
  ).toBeVisible();
  await expect(page.getByText("Claude Code is signed out.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Get Codex" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Look again" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Allow and read once" }),
  ).toHaveCount(0);
});

for (const [code, status, words, message = ""] of [
  ["timeout", 504, "It took longer than 15 minutes."],
  ["pending_quota", 429, "The limit of your plan is reached."],
  ["account_changed", 409, "does not show the sign-in you allowed."],
  ["choice_changed", 409, "Load the page again", choiceChanged],
  ["unusable_answer", 502, "Chai could not use the answer"],
] as const)
  test(`a reading that fails (${code}) says so and keeps the text`, async ({
    page,
  }) => {
    await showAi(page, { claude: program() });
    await page.route(READ, (route) =>
      route.fulfill({
        status,
        json: { error: { code, message, details: null } },
      }),
    );
    await paste(page, "Ward nurse, Fern Clinic");
    await page.getByRole("button", { name: "Allow and read once" }).click();
    await expect(alarm(page)).toContainText(words);
    await page.getByRole("button", { name: "Change the text" }).click();
    await expect(page.getByLabel("The text of your CV")).toHaveValue(
      "Ward nurse, Fern Clinic",
    );
  });

test("Try again reads the new sign-in before offering the old CV", async ({
  page,
}) => {
  const shown = await showAi(page, { claude: program() });
  await page.route(/\/api\/v1\/ai\?refresh=true$/, (route) => {
    shown.claude.account = "new@example.org";
    return route.fallback();
  });
  await page.route(READ, (route) =>
    route.fulfill({
      status: 409,
      json: { error: { code: "account_changed" } },
    }),
  );
  await paste(page, "Ward nurse");
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("new@example.org").first()).toBeVisible();
});

test("a reading is stopped, or goes on while another page is open", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  let release = () => {};
  const wait = new Promise<void>((resolve) => (release = resolve));
  let times = 0;
  await page.route(READ, async (route) => {
    times += 1;
    if (times === 1) return;
    await wait;
    await route.fulfill({ json: ANSWER });
  });
  await paste(page, "Ward nurse");
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await allow.click();
  await expect(page.getByText("Reading your CV")).toBeVisible();
  await page.getByRole("button", { name: "Stop, keep my text" }).click();
  await allow.click();
  await expect(page.getByText("Reading your CV")).toBeVisible();
  await page.goto("/#preferences");
  await page.goto("/#profile/import");
  await expect(page.getByText("Reading your CV")).toBeVisible();
  release();
  await expect(page.getByText("3 entries found")).toBeVisible();
  // What was found is still there after the page was loaded again.
  await page.reload();
  await expect(page.getByText("3 entries found")).toBeVisible();
  await page.getByRole("button", { name: "Do not bring it in" }).click();
  await told(page, "Threw the old CV away.");
  await expect(page).toHaveURL(/#profile$/);
});

for (const how of [
  "the page was loaded again",
  "chai is being stopped",
  "chai was killed",
])
  test(`a reading that ends because ${how} says how it goes on`, async ({
    page,
  }) => {
    await showAi(page, { claude: program() });
    let times = 0;
    await page.route(READ, (route) => {
      times += 1;
      if (how === "chai was killed") return route.abort();
      if (how === "chai is being stopped")
        return route.fulfill({
          status: 409,
          json: { error: { code: "interrupted", message: "", details: null } },
        });
    });
    await paste(page, "Ward nurse, Fern Clinic");
    await page.getByRole("button", { name: "Allow and read once" }).click();
    if (how === "the page was loaded again") {
      await expect(
        page.getByText("Reloading stops the reading."),
      ).toBeVisible();
      await page.reload();
    }
    await expect(alarm(page)).toContainText("Reading your CV was interrupted.");
    // Nothing starts by itself, and the question comes first again.
    await page.getByRole("button", { name: "Try again" }).click();
    await expect(
      page.getByText(/May (Claude Code|Codex) read this once/),
    ).toBeVisible();
    expect(times).toBe(1);
    await page.getByRole("button", { name: "Change the text" }).click();
    await expect(page.getByLabel("The text of your CV")).toHaveValue(
      "Ward nurse, Fern Clinic",
    );
  });

test("a file becomes text on this computer, or says why not", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await go(page, "profile/import");
  const file = page.locator('input[type="file"]');
  await file.setInputFiles({
    name: "cv.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Ward nurse, Fern Clinic"),
  });
  await told(page, "Took the text out of cv.txt.");
  const text = page.getByLabel("The text of your CV");
  await expect(text).toHaveValue("Ward nurse, Fern Clinic");
  await file.setInputFiles({
    name: "history.markdown",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Ward nurse\n\nFern Clinic"),
  });
  await told(page, "Took the text out of history.markdown.");
  await expect(text).toHaveValue("# Ward nurse\n\nFern Clinic");
  // A long one is not cut: it says by how much it is too long.
  await file.setInputFiles({
    name: "long.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("a".repeat(99_999) + "end"),
  });
  await expect(page.getByText("This is 2 characters too long.")).toBeVisible();
  await expect(text).toHaveValue(/end$/);
  await text.fill("Ward nurse, Fern Clinic");
  await file.setInputFiles({
    name: "cv.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("not a pdf"),
  });
  await expect(alarm(page)).toBeVisible();
  // The text that is there stays.
  await expect(text).toHaveValue("Ward nurse, Fern Clinic");
  await text.fill("");
  await page.getByRole("button", { name: "Go on" }).click();
  await expect(page.getByText("There is no text yet.")).toBeVisible();
});

for (const [width, height] of [
  [1440, 700],
  [1366, 650],
  [390, 664],
])
  test(`at ${width} x ${height} a file can be given at first sight, and its text comes into view`, async ({
    page,
  }) => {
    test.skip(
      test.info().project.name !== "chromium-mobile",
      "The size is set by the test; one project is enough.",
    );
    await page.setViewportSize({ width, height });
    await showAi(page, { claude: program() });
    await go(page, "profile/import");
    await settled(page);
    await expect(
      page.getByRole("button", { name: "Choose a file" }),
    ).toBeInViewport({ ratio: 1 });
    await page.locator('input[type="file"]').setInputFiles({
      name: "cv.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("Ward nurse, Fern Clinic"),
    });
    await told(page, "Took the text out of cv.txt.");
    await expect(page.getByLabel("The text of your CV")).toBeInViewport({
      ratio: 1,
    });
    // Nor does the slip lie over the button. The slip shows before the page
    // has settled and scrolled, so this waits.
    await expect
      .poll(async () => {
        const on = await page
          .getByRole("button", { name: "Go on" })
          .boundingBox();
        const over = await slip(page, "cv.txt").boundingBox();
        return over!.y - (on!.y + on!.height);
      })
      .toBeGreaterThan(0);
  });

test("every step passes axe and fits a narrow window", async ({ page }) => {
  await showAi(page, { claude: program() });
  await page.route(READ, (route) => route.fulfill({ json: ANSWER }));
  await paste(page, "Ward nurse, Fern Clinic");
  await expect(
    page.getByText(/May (Claude Code|Codex) read this once/),
  ).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  // The focus went with the step.
  await expect(page.getByRole("group", { name: "Check" })).toBeFocused();
  expect(await findings(page)).toEqual([]);
  await page.setViewportSize({ width: 320, height: 640 });
  await fitsViewport(page);
});

test("the first preview shows a name below a job title before consent", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await page.goto("/health");
  const { version } = await call(page, "/career/profile");
  await call(page, "/career/profile", "PATCH", {
    expected_version: version,
    name: "",
  });
  const sent: unknown[] = [];
  await page.route(READ, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  await paste(
    page,
    "Cloud Architect\nMira Linden\nPython 3\nSigned by Mira Linden",
  );
  const review = page.getByRole("group", { name: "Lines to check" });
  await expect(review.getByRole("button")).toHaveText([
    "1: [name]",
    "2: Mira Linden",
    "3: Python 3",
    "4: Signed by Mira Linden",
  ]);
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await expect(allow).toBeEnabled();
  const name = page.getByLabel("Name to take out");
  await expect(name).toHaveAccessibleDescription(
    "If you still see your name below, type it here.",
  );
  const copy = (await review.boundingBox())!;
  expect((await allow.boundingBox())!.y).toBeGreaterThanOrEqual(
    copy.y + copy.height,
  );
  await page.getByRole("button", { name: "Change the name" }).press("Enter");
  await expect(name).toBeFocused();
  await name.fill("Mira Linden");
  await expect(review.getByRole("button")).toHaveText([
    "1: Cloud Architect",
    "2: [name]",
    "3: Python 3",
    "4: Signed by [name]",
  ]);
  expect(sent).toEqual([]);
  await allow.click();
  await expect
    .poll(() => sent)
    .toMatchObject([
      {
        name: "Mira Linden",
        sent: "Cloud Architect\n[name]\nPython 3\nSigned by [name]",
      },
    ]);
});

test("a missing name waits for the person, and corrections keep the preview", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await page.goto("/health");
  const profile = await call(page, "/career/profile");
  await call(page, "/career/profile", "PATCH", {
    expected_version: profile.version,
    name: "",
  });
  const sent: unknown[] = [];
  const names: string[] = [];
  await page.route(READ, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  await page.route(PREPARE, (route) => {
    names.push(route.request().postDataJSON().name);
    return route.continue();
  });
  await paste(
    page,
    "Senior Software Engineer\nCall mail@example.org\nHerr Fink\nBorn in spring",
  );
  const allow = page.getByRole("button", { name: "Allow and read once" });
  await expect(page.getByText("Chai found no name. Type yours.")).toBeVisible();
  await expect(allow).toHaveCount(0);
  const review = page.getByRole("group", { name: "Lines to check" });
  await expect(review.getByRole("button")).toHaveCount(4);
  const name = page.getByLabel("Name to take out");
  await name.pressSequentially("Mira Fen");
  await expect(review.getByRole("button")).toHaveCount(4);
  await expect(allow).toBeEnabled();
  expect(names).toEqual([null, "Mira Fen"]);
  await name.clear();
  await expect(allow).toHaveCount(0);
  await page
    .getByRole("checkbox", { name: "There is no name in this CV" })
    .check();
  await allow.click();
  await expect
    .poll(() => sent)
    .toMatchObject([
      {
        name: "",
        sent: "Senior Software Engineer\nCall [email]\nHerr Fink\nBorn in spring",
      },
    ]);
});

test("the name field comes with chai's proposal, never before it", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  let release = () => {};
  const wait = new Promise<void>((resolve) => (release = resolve));
  await page.route(PREPARE, async (route) => {
    await wait;
    await route.continue();
  });
  await page.route(
    PREPARE,
    (route) => route.fulfill({ status: 422, json: {} }),
    { times: 1 },
  );
  await paste(page, "Someone Else\nWard nurse");
  await expect(alarm(page)).toContainText("Chai could not check the text.");
  // A proposal that comes later would stand in front of what is typed.
  const name = page.getByLabel("Name to take out");
  await expect(name).toHaveCount(0);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Checking the text")).toBeVisible();
  await expect(name).toHaveCount(0);
  release();
  await expect(name).toHaveValue("Alex Morgan");
  await name.fill("Someone Else");
  await expect(page.getByRole("group", { name: "Lines to check" })).toHaveText(
    /1: \[name\]$/,
  );
});

test("only the text without the name in the field can be sent", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  const sent: unknown[] = [];
  await page.route(READ, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  const held = new Map<string, () => void>();
  await page.route(PREPARE, async (route) => {
    const { name } = route.request().postDataJSON();
    if (name === "Nobody") return route.fulfill({ status: 422, json: {} });
    if (name !== null)
      await new Promise<void>((resolve) => held.set(name, resolve));
    await route.continue();
  });
  const asked = (name: string) => expect.poll(() => held.has(name)).toBe(true);
  const answer = (name: string) => {
    held.get(name)!();
    held.delete(name);
  };
  await paste(page, "Someone Else\nWard nurse");
  const name = page.getByLabel("Name to take out");
  const lines = page.getByRole("group", { name: "Lines to check" });
  const allow = page.getByRole("button", { name: "Allow and read once" });
  const checking = page.getByRole("button", { name: "Checking the text" });
  await expect(allow).toBeVisible();

  // A check that failed lets nothing go, and the name stays to be corrected.
  await name.fill("Nobody");
  await expect(alarm(page)).toContainText("Chai could not check the text.");
  await expect(allow.or(checking)).toHaveCount(0);
  await expect(name).toHaveValue("Nobody");
  await expect(name).toHaveAccessibleDescription(
    "Check the name and correct it if needed.",
  );
  await expect(name).toBeFocused();

  // The check of half a name is given up once the whole name is there.
  await name.fill("Else");
  await asked("Else");
  const givenUp = page.waitForEvent("requestfailed");
  await name.fill("Someone Else");
  expect((await givenUp).postDataJSON()).toMatchObject({ name: "Else" });
  await asked("Someone Else");
  answer("Someone Else");
  await expect(lines).toHaveText(/1: \[name\]$/);

  // A press right after a correction sends nothing before its answer is there.
  await name.fill("Ward");
  await checking.press("Enter");
  await asked("Ward");
  await checking.press("Enter");
  await name.fill("Someone Else");
  await checking.press("Enter");
  expect(sent).toEqual([]);
  await asked("Someone Else");
  answer("Someone Else");
  await expect(lines).toHaveText(/1: \[name\]$/);
  await allow.click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  expect(sent).toMatchObject([
    { name: "Someone Else", sent: "[name]\nWard nurse" },
  ]);
});

test("a file that is read late never changes a text the person went on with", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await page.goto("/health");
  const { version } = await call(page, "/career/profile");
  await call(page, "/career/profile", "PATCH", {
    expected_version: version,
    name: "",
  });
  let release = () => {};
  await page.route("**/api/v1/career/import/file", async (route) => {
    await new Promise<void>((resolve) => (release = resolve));
    const text = "Alex Morgan\nWard nurse";
    await route.fulfill({ json: { text, empty_pages: [], cut: false } });
  });
  /** Give a file while a text is there already. */
  async function give(text: string) {
    await go(page, "profile/import");
    await page.getByLabel("The text of your CV").fill(text);
    const asked = page.waitForRequest("**/api/v1/career/import/file");
    await page.locator('input[type="file"]').setInputFiles({
      name: "cv.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("invented"),
    });
    await asked;
  }
  const name = page.getByLabel("Name to take out");
  const onward = page.getByRole("button", { name: "Go on" });

  // Going on waits for the file, so its text is the one that is asked about.
  await give("Software developer");
  await page.getByRole("button", { name: "Reading the file" }).press("Enter");
  await expect(page.getByRole("group", { name: "Bring" })).toBeVisible();
  release();
  await told(page, "Took the text out of cv.pdf.");
  await onward.click();
  await expect(name).toHaveValue("Alex Morgan");
  await name.fill("Alex Morgan Fen");
  // Undo also takes the person back to the text it brings back.
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByLabel("The text of your CV")).toHaveValue(
    "Software developer",
  );

  // Somebody can go on with their own text from another page.
  await give("Someone Else\nCook");
  await go(page, "setup?step=cv");
  await page.getByRole("button", { name: "Read it", exact: true }).click();
  await expect(name).toHaveValue("Someone Else");
  await name.fill("Someone");
  release();
  await told(page, "You went on before cv.pdf was read.");
  await expect(name).toHaveValue("Someone");
  const lines = page.getByRole("group", { name: "Lines to check" });
  await expect(lines.getByRole("button")).toHaveText([
    "1: [name] Else",
    "2: Cook",
  ]);
});

test("what stays here is not undone by a change of the text", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  const sent: unknown[] = [];
  await page.route(READ, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: ANSWER });
  });
  const text = page.getByLabel("The text of your CV");
  const name = page.getByLabel("Name to take out");
  const allow = page.getByRole("button", { name: "Allow and read once" });
  const note = page.getByRole("button", { name: /Private note/ });
  const look = page.getByText("Look over the name and the lines again.");
  const old = "Someone Else\nWard nurse\nPrivate note\nFern Clinic";
  /** Go back, write another text, and go on. */
  async function change(to: string) {
    await page.getByRole("button", { name: /^Change the text/ }).click();
    await text.fill(to);
    await page.getByRole("button", { name: "Go on" }).click();
  }
  await paste(page, old);
  await name.fill("Someone Else");
  await page.getByText("Show all 4 lines").click();
  await note.click();
  // Another name leaves the lines as they are.
  await name.fill("Someone");
  await name.fill("Someone Else");
  await expect(note).toHaveAttribute("aria-pressed", "true");

  await change(old.replace("Ward nurse", "2020\nWard sister"));
  await expect(name).toHaveValue("Someone Else");
  await expect(look).toHaveCount(0);
  await allow.click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  expect(sent).toMatchObject([
    {
      name: "Someone Else",
      sent: "[name]\n2020\nWard sister\n[removed]\nFern Clinic",
    },
  ]);

  // Thrown away and taken back, it is as it was.
  await page.getByRole("button", { name: "Do not bring it in" }).click();
  await page.getByRole("button", { name: "Undo" }).click();
  await change(old);
  await expect(name).toHaveValue("Someone Else");
  await page.getByText("Show all 4 lines").click();
  await expect(note).toHaveAttribute("aria-pressed", "true");

  // The line is taken out and comes back: chai says so and shows every line.
  await change(old.replace("Private note\n", ""));
  await change(old);
  await expect(look).toBeVisible();
  await expect(note).toHaveAttribute("aria-pressed", "false");
  await expect(note).toBeVisible();
  await expect(name).toHaveValue("Someone Else");
  await note.click();

  // Another CV begins anew and says so, also after the page was loaded again.
  await change("Mira Fen\nCook, Oak House\nBuilt the menu\n2020 to now");
  await expect(name).toHaveValue("Alex Morgan");
  await page.reload();
  await expect(look).toBeVisible();
  await expect(
    page.getByRole("button", { name: /^1: Mira Fen/ }),
  ).toBeVisible();
  await expect(page.locator(".cv-share [aria-pressed=true]")).toHaveCount(0);
  expect(await findings(page)).toEqual([]);
});

test("a name that is not in the text is said under its field", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  const text = page.getByLabel("The text of your CV");
  const name = page.getByLabel("Name to take out");
  const missing = "Chai did not find this name in the text.";
  // The name in Profile is another one than in this text.
  await paste(page, "Someone Else\nWard nurse\nBuilt the rota\nBerlin");
  await expect(name).toHaveValue("Alex Morgan");
  await expect(name).toHaveAccessibleDescription(new RegExp(missing));
  await expect(
    page.getByRole("group", { name: "Lines to check" }).getByRole("button"),
  ).toHaveText([
    "1: Someone Else",
    "2: Ward nurse",
    "3: Built the rota",
    "4: Berlin",
  ]);
  await name.fill("Someone Else");
  await expect(name).toHaveAccessibleDescription(
    "Check the name and correct it if needed.",
  );
  // The name in the text changes, and the typed one takes nothing out.
  await page.getByRole("button", { name: "Change the text" }).click();
  await text.fill("Mira Fen\nWard nurse\nBuilt the rota\nBerlin");
  await page.getByRole("button", { name: "Go on" }).click();
  await expect(name).toHaveValue("Someone Else");
  await expect(name).toHaveAccessibleDescription(new RegExp(missing));
  await expect(
    page.getByText("Look over the name and the lines again."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "1: Mira Fen" })).toBeVisible();
});

/** Come from the first steps with an AI picked there, and with a text. */
async function fromFirstSteps(page: Page, answer: RegExp, text: string) {
  await showChecks(page, "off");
  await go(page, "setup?step=ai");
  await page.getByRole("radio", { name: answer }).check();
  await page.getByRole("button", { name: /^Go on/ }).click();
  await page.getByLabel("Paste its text here").fill(text);
  await page.getByRole("button", { name: "Read it", exact: true }).click();
  await expect(page.getByRole("main")).toContainText("Bring in an old CV");
}
const nowAt = (page: Page) => page.getByRole("main").locator("[aria-current]");

for (const [what, top] of [
  ["its line is deleted", ""],
  [
    "a heading is put above it",
    "Machine Learning\nMira Fen, Garden Lane 12, Munich\n",
  ],
] as const)
  test(`a name that chai proposed stays out when ${what}`, async ({ page }) => {
    await showAi(page);
    await page.goto("/health");
    const { version } = await call(page, "/career/profile");
    await call(page, "/career/profile", "PATCH", {
      expected_version: version,
      name: "",
    });
    const sent: { sent: string }[] = [];
    await page.route(READ, (route) => {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ json: ANSWER });
    });
    const rest =
      "Fern Clinic\nWard nurse, 2020 to now\nBuilt the rota for eight colleagues\nSigned Mira Fen";
    const name = page.getByLabel("Name to take out");
    const allow = page.getByRole("button", { name: "Allow and read once" });
    const look = page.getByText("Look over the name and the lines again.");
    const old = "Mira Fen, Garden Lane 12, Munich\n" + rest;
    await fromFirstSteps(page, /^Codex/, old);
    await expect(name).toHaveValue("Mira Fen");
    // By the button, and after it was read.
    for (const read of [false, true]) {
      if (read) {
        await allow.click();
        await expect(page.getByText("3 entries found")).toBeVisible();
      }
      await page.getByRole("button", { name: /^Change the text/ }).click();
      await page
        .getByLabel("The text of your CV")
        .fill(read ? old : top + rest);
      await page.getByRole("button", { name: "Go on" }).click();
      await expect(name).toHaveValue("Mira Fen");
      if (!read) await expect(look).toHaveCount(top ? 0 : 1);
    }
    expect(sent).toHaveLength(1);
    expect(sent[0].sent).toContain("Signed [name]");
    expect(sent[0].sent).not.toContain("Mira Fen");

    // Back by the first steps, where another CV gets a proposal of its own.
    await go(page, "setup?step=cv");
    await page
      .getByLabel("Paste its text here")
      .fill("Noor Lind\nCook, Oak House\nSince 2019");
    await page.getByRole("button", { name: "Read it", exact: true }).click();
    await expect(name).toHaveValue("Noor Lind");
    await expect(look).toBeVisible();
  });

test("from the first steps the AI picked there reads it after one press, while the person goes on", async ({
  page,
}) => {
  await showAi(page);
  let release = () => {};
  const wait = new Promise<void>((resolve) => (release = resolve));
  const sent: unknown[] = [];
  await page.route(READ, async (route) => {
    sent.push(route.request().postDataJSON());
    await wait;
    await route.fulfill({ json: ANSWER });
  });
  await fromFirstSteps(page, /^Codex/, "Someone Else\nWard nurse");
  // One bar, that of the first steps.
  await expect(page.getByRole("list", { name: "Steps" })).toHaveCount(1);
  await expect(nowAt(page)).toHaveText("Your CV");
  // Who gets it, the text and one button. Nobody is asked again who reads it.
  const question = page.getByRole("group", { name: "Allow" });
  await expect(question).toContainText("goes to OpenAI, as reader@example.org");
  await expect(question.getByRole("radio")).toHaveCount(0);
  await question.getByLabel("Name to take out").fill("Someone Else");
  expect(await findings(page)).toEqual([]);
  await question.getByText("Show all 2 lines").click();
  await expect(question).toContainText("1: [name]");
  expect(sent).toEqual([]);
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await expect(page.getByText("Reading your CV")).toBeVisible();
  await page.getByRole("button", { name: "Go on meanwhile" }).click();
  await expect(nowAt(page)).toHaveText("You");
  const news = page.getByText("Chai has read your CV.");
  await expect(news).toHaveCount(0);
  await go(page, "setup?step=jobs");
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveText("Where should chai look?");
  const before = await heading.boundingBox();
  release();
  // At first sight, also where the sheet is longer than the window once all of
  // it is there, and nothing moves under the mouse.
  await settled(page);
  await expect(news).toBeInViewport({ ratio: 1 });
  expect(await heading.boundingBox()).toEqual(before);
  // It stands above the step, never over its buttons further down.
  const line = (await news.boundingBox())!;
  expect(line.y + line.height).toBeLessThan(before!.y);
  // At the end of the step it is in sight too, and the buttons are free.
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await expect(news).toBeInViewport({ ratio: 1 });
  for (const name of ["Back", "See the list"])
    expect(
      await page.getByRole("button", { name }).evaluate((button) => {
        const { left, top, width, height } = button.getBoundingClientRect();
        return button.contains(
          document.elementFromPoint(left + width / 2, top + height / 2),
        );
      }),
    ).toBe(true);
  expect(sent).toMatchObject([
    { provider: "codex", account: "reader@example.org" },
  ]);
  expect(await findings(page)).toEqual([]);
  // It waits in this browser also after the page was loaded again.
  await page.reload();
  await page.getByRole("link", { name: "Look over it" }).click();
  await expect(page.getByText("3 entries found")).toBeVisible();
  await expect(nowAt(page)).toHaveText("Your CV");
  await page.getByRole("button", { name: /^Add \d/ }).click();
  await told(page, "Added");
  await expect(nowAt(page)).toHaveText("Where to look");
  await expect(news).toHaveCount(0);
});

test("without a harness First steps goes on to typing facts", async ({
  page,
}) => {
  await showAi(page, {});
  await go(page, "setup?step=ai");
  await page.getByRole("button", { name: "Go on without an AI" }).click();
  await expect(
    page.getByText("A connected harness can read your CV."),
  ).toBeVisible();
  await expect(page.getByLabel("Paste its text here")).toHaveCount(0);
  await page.getByRole("button", { name: "Add work" }).click();
  await expect(page).toHaveURL(/#profile$/);
  await page.getByLabel("Job title").fill("Ward nurse");
  await page.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(nowAt(page)).toHaveText("You");
});

for (const [what, then, says] of [
  [
    "another account is signed in",
    program("signed_in", { account: "other@example.org" }),
    "Codex does not show the same account any more.",
  ],
  ["it is signed out", program("signed_out"), "Codex is signed out."],
] as const)
  test(`when ${what}, the AI of the first steps has to be picked again`, async ({
    page,
  }) => {
    const programs = await showAi(page);
    await fromFirstSteps(page, /^Codex/, "Ward nurse");
    await expect(page.getByText("May Codex read this once?")).toBeVisible();
    programs.codex = then;
    await page.reload();
    const question = page.getByRole("group", { name: "Allow" });
    await expect(question).toContainText("Which AI may chai ask?");
    await expect(question).toContainText(says);
    await expect(
      page.getByRole("button", { name: "Allow and read once" }),
    ).toHaveCount(0);
    await question.getByRole("radio", { name: /^Claude Code/ }).check();
    await expect(question).toContainText("goes to Anthropic");
  });

test("a reading that was interrupted is told in the first steps", async ({
  page,
}) => {
  await showAi(page);
  await page.route(READ, () => {});
  await fromFirstSteps(page, /^Codex/, "Ward nurse");
  await page.getByLabel("Name to take out").fill("Mira Fen");
  await page.getByRole("button", { name: "Allow and read once" }).click();
  await page.getByRole("button", { name: "Go on meanwhile" }).click();
  await expect(nowAt(page)).toHaveText("You");
  await page.reload();
  await expect(page.getByText("Your CV was not read.")).toBeVisible();
  // The line and the dock stay in sight on a phone, but over nothing that has
  // the focus.
  await go(page, "setup?step=about&ask=work");
  for (const height of [560, 620, 680, 740]) {
    await page.setViewportSize({ width: 320, height });
    await page.evaluate(() => scrollTo(0, 0));
    await page.getByRole("link", { name: "Go on tomorrow" }).focus();
    for (const name of ["In your own words", "There is something I rule out"]) {
      const next = page
        .getByLabel(name)
        .or(page.getByRole("button", { name, exact: true }));
      while (!(await next.evaluate((one) => one === document.activeElement)))
        await page.keyboard.press("Tab");
      expect(
        await next.evaluate((one) => {
          const { left, top, height } = one.getBoundingClientRect();
          return [0.2, 0.8].every(
            (part) =>
              document.elementFromPoint(left + 9, top + part * height) === one,
          );
        }),
      ).toBe(true);
    }
  }
  await page.getByRole("link", { name: "See why" }).click();
  await expect(alarm(page)).toContainText("Reading your CV was interrupted.");
});

test("edited facts keep only their own old lines through import and review", async ({
  page,
}) => {
  const title = "Ward supervisor";
  const lines = {
    1: "Ward supervisor, Elm House",
    2: "Night rota for 12 nurses",
    3: "Helped train new starters.",
  };
  await showAi(page, { claude: program() });
  await page.route(READ, (route) =>
    route.fulfill({
      json: {
        lines,
        questions: [
          {
            about: "1.2",
            question: "How far ahead did you plan?",
            why: "Describe the rota.",
          },
          {
            about: "1.1",
            question: "Who trained with you?",
            why: "Show the team.",
          },
        ],
        looks_for: [
          { text: "Night shifts", lines: [2] },
          { text: "Training", lines: [3] },
        ],
        profile: { values: {}, lines: [], marks: [] },
        unused: {},
        entries: [
          {
            lines: [1, 2, 3],
            marks: [],
            values: {
              title,
              organization: "Elm House",
              kind: "experience",
              employment: "work",
              facts: [
                {
                  id: "1.1",
                  text: "Trained new colleagues.",
                  lines: [3],
                  missing: false,
                },
                {
                  id: "1.2",
                  text: "Planned night shifts for 21 nurses.",
                  lines: [2],
                  missing: false,
                },
                {
                  text: "Led a new ward.",
                  lines: [],
                  missing: true,
                },
              ],
            },
          },
        ],
      },
    }),
  );
  await paste(page, Object.values(lines).join("\n"));
  await page.getByRole("button", { name: "Allow and read once" }).click();
  const job = found(page, title + ", Elm House");
  await expect(page.getByText("1 entry found, 1 needs a look.")).toBeVisible();
  await expect(job.getByText("No matching line in your old CV.")).toBeVisible();
  await expect(job.getByRole("listitem").nth(1)).toContainText(lines[2]);
  await fitsViewport(page);
  const choose = job.getByRole("button", { name: /^Choose or change facts/ });
  const first = job.getByRole("listitem").first();
  expect
    .soft((await choose.boundingBox())!.y)
    .toBeLessThan((await first.boundingBox())!.y);
  await expect(job.getByRole("listitem").nth(1)).toContainText(
    "How far ahead did you plan?",
  );
  const shifts = page.getByRole("checkbox", { name: "Night shifts" });
  await expect(shifts).not.toBeChecked();
  await shifts.check();
  await choose.click();
  await job.getByLabel("Keep fact 1").uncheck();
  await job.getByLabel("Keep fact 3").uncheck();
  const corrected = "Planned night shifts for 12 nurses.";
  await job.getByRole("textbox", { name: "Fact 2" }).fill(corrected);
  await expect(page.getByText("1 entry found.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Add my choices" }).click();
  await told(page, "Added your choices.");
  const { sections } = await call(page, "/preferences");
  expect(
    sections.find((s: { section: string }) => s.section === "looking_for")
      .items,
  ).toContainEqual({ text: "Night shifts" });
  expect(
    sections.find((s: { section: string }) => s.section === "looking_for")
      .items,
  ).not.toContainEqual({ text: "Training" });
  const kept = await linesOf(page, title);
  expect(kept).toHaveLength(1);
  expect(kept[0]).toMatchObject({
    text: corrected,
    approved: false,
    needs_check: true,
    cv_source: { "2": lines[2] },
  });
  const article = page.getByRole("article", { name: title });
  await expect(article).toContainText("How far ahead did you plan?");
  await expect(article).not.toContainText("Who trained with you?");
  const old = article.getByText("Show my old CV lines");
  await expect(article.getByText(lines[2], { exact: false })).toBeHidden();
  await old.click();
  await expect(article).toContainText("2. " + lines[2]);
  await expect(article).not.toContainText("In your old CV");
  await expect(article).not.toContainText(lines[3]);
  await old.click();
  await expect(article.getByText(lines[2], { exact: false })).toBeHidden();
  await expect
    .soft(article.getByText(corrected).filter({ visible: true }))
    .toHaveCount(1);
  await article.getByRole("link", { name: /Check 2 facts/ }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  // A second press within 400 ms would belong to the previous fact.
  await page.waitForTimeout(450);
  await page.getByRole("button", { name: "Yes, it is true" }).click();
  await expect(page.getByRole("heading", { name: corrected })).toBeVisible();
  await expect(page.getByText(lines[2], { exact: false })).toBeVisible();
  await fitsViewport(page);
  // Allow the same 400 ms guard on a newly shown fact.
  await page.waitForTimeout(450);
  await page.getByRole("button", { name: "No, take it out" }).click();
  await told(page, "Took it out.");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect
    .poll(async () => (await linesOf(page, title))[0]?.cv_source)
    .toEqual({ "2": lines[2] });
  await expect
    .poll(async () =>
      (await call(page, "/workspace/context?include=questions")).questions.map(
        (q: Schema<"CareerQuestion">) => q.question,
      ),
    )
    .toEqual(["How far ahead did you plan?"]);
});

test("an Antigravity CV reading with no additions asks only about what goes", async ({
  page,
}) => {
  await showAi(page, {
    antigravity: antigravity({
      startup: { hooks: [], servers: [], plugins: [] },
    }),
  });
  await page.route(READ, (route) => route.fulfill({ json: ANSWER }));
  await paste(page, "Ward nurse");
  const question = page.getByRole("group", { name: "Allow" });
  await expect(question).toContainText("Google stores what Antigravity gets");
  await expect(question).not.toContainText(
    /hook|tool server|plugin|Claude Code|Codex/,
  );
  const sent = page.waitForRequest(READ);
  await page
    .getByRole("button", { name: "Allow and read once" })
    .press("Enter");
  expect((await sent).postDataJSON()).toMatchObject({
    provider: "antigravity",
    model: "gemini-helium-medium",
    effort: null,
    login_version: "a".repeat(64),
  });
});

test("an old CV can be compared once without sending it as a chat message", async ({
  page,
}) => {
  await offerReading(page, []);
  const sent: Schema<"ProfileSend">[] = [];
  await page.route("**/career/chat/preview", (route) =>
    route.fulfill({
      json: {
        account: "reader@example.org",
        maker: "Anthropic",
        model: "sonnet",
        effort: "medium",
        digest: "a".repeat(64),
        allowed: false,
        code: null,
        unchecked: 1,
        sent: "E1: Job\n1: Built a mill.",
        sharing: "Hidden or unchecked facts may be proposed again.",
      },
    }),
  );
  await page.route("**/career/chat", (route) => {
    if (route.request().method() === "POST") {
      sent.push(route.request().postDataJSON());
      return route.fulfill({ json: { message_id: "example", version: 1 } });
    }
    return route.fulfill({ json: { messages: [], version: 0 } });
  });
  await paste(page, "Built a mill.");
  await expect(page.getByText("Read adds", { exact: false })).toContainText(
    "Compare also sends your checked profile",
  );
  await page.getByRole("button", { name: "Compare with Profile" }).click();
  const dialog = page.getByRole("dialog", { name: "Compare with Profile" });
  await expect(dialog).toContainText("Hidden or unchecked");
  await dialog.getByText("Show the exact text").click();
  await expect(dialog).toContainText("1: Built a mill.");
  expect(sent).toHaveLength(0);
  await fitsViewport(page);
  await dialog.getByRole("button", { name: "Allow and compare once" }).click();
  await expect(
    page.getByRole("textbox", { name: "Write to chai" }),
  ).toBeVisible();
  expect(sent).toMatchObject([
    { cv: { sent: "Built a mill." }, allow: true, expected_version: 0 },
  ]);
});
