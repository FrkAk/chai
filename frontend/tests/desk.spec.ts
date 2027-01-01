import { test, expect, type Locator, type Page } from "./fixtures";
import { goTimed, hold } from "./ads";
import {
  answersAgain,
  attachSource,
  comeBack,
  connected,
  blockButton,
  call,
  drawLate,
  findings as axe,
  fitsViewport,
  go,
  heading,
  isPhone,
  localDay,
  loseAnswerOf,
  oldLine,
  settled,
  stopAnswering,
  syntheticPdf,
  syntheticTex,
  themes,
  upload,
  useTheme,
  poll,
} from "./session";
import {
  allowMeanwhile,
  MEANWHILE,
  program,
  showAi,
  showChecks,
} from "./matching";
import {
  PREVIEW,
  more,
  pick,
  proposal,
  run,
  showControls,
  showWriting,
  tab,
} from "./desk";

// One application, whose page follows its stage, with the loop of the ready
// ones: read, send, stamp, next.
// Each test starts from the seeded workspace (fixtures.ts).
test.beforeEach(async ({ page }) => {
  await go(page, "today");
});

// A poll may still be reading a response when the last assertion passes.
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
const slip = (page: Page) => page.locator(".ch-slip.at");
const STAMP = "Stamp “Applied”";
/** A paper among those of an application that is not finished. */
const row = (page: Page, name: string) =>
  page.getByRole("group", { name, exact: true });
/** Choose the files of a paper as the chooser would hand them on. */
const addFile = (
  page: Page,
  word: "CV" | "letter",
  file: Parameters<Locator["setInputFiles"]>[0],
) =>
  page.getByLabel(`Your ${word} as a PDF`, { exact: true }).setInputFiles(file);
const pdfFile = (name: string, text: string) => ({
  name,
  mimeType: "application/pdf",
  buffer: syntheticPdf(text),
});
/** Look at a desk that has just opened, longer than a double click takes. */
const look = (page: Page) => page.waitForTimeout(600);
/** A sheet of the desk by its first words: "CV" for "CV, version 2". */
const sheet = (page: Page, name: string) =>
  page.getByRole("region", { name: new RegExp(`^${name}(,|$)`) });
const dialog = (page: Page) => page.locator("dialog[open]").last();

/** The visible one of a control the page shows twice (head and phone bar). */
const visible = (page: Page, name: string) =>
  page
    .getByRole("button", { name: new RegExp(`^${name}`) })
    .filter({ visible: true })
    .first();

interface Options {
  url?: string;
  ready?: boolean;
  /** They ask for a letter too. */
  letter?: boolean;
  /** The text of the CV and the letter that make it ready to send. */
  texts?: { cv: string; letter: string };
  stage?: string;
  deadline?: string;
  requirements?: unknown[];
  appliedDaysAgo?: number;
  posting?: string;
}
/** A job and its application, set up through the API as the test's own data. */
async function make(page: Page, title: string, options: Options = {}) {
  const job = await call(page, "/jobs", "POST", {
    title,
    url: options.url,
    company: "Example Labs",
    location: "Zurich, Switzerland",
    posting:
      options.posting ??
      `${title} at Example Labs.\n\nBuild reliable services with a small team.`,
  });
  const started = await call(page, "/applications/batch", "POST", {
    items: [
      {
        job_id: job.id,
        deadline: options.deadline,
        requirements: options.requirements ?? [],
        ...(options.letter && { required_documents: ["cv", "letter"] }),
      },
    ],
  });
  let application = started.items[0].result;
  if (options.ready)
    for (const kind of ["cv", "letter"] as const) {
      const document = await call(page, "/documents", "POST", {
        application_id: application.id,
        kind,
        title: kind === "cv" ? "CV" : "Letter",
        pdf: { name: `${kind}.pdf`, size: 1 },
      });
      await attachSource(
        page,
        document.id,
        options.texts?.[kind] ?? "Synthetic text.",
        kind,
      );
    }
  application = await call(page, `/applications/${application.id}`);
  if (options.stage) {
    // Noon of that day where the browser is.
    const sent = await page.evaluate((days) => {
      const day = new Date();
      day.setDate(day.getDate() - days);
      day.setHours(12, 0, 0, 0);
      return day.toISOString();
    }, options.appliedDaysAgo ?? 0);
    application = await call(page, `/applications/${application.id}`, "PATCH", {
      expected_version: application.version,
      stage: options.stage,
      ...(options.appliedDaysAgo !== undefined ? { applied_at: sent } : {}),
    });
  }
  return call(page, `/applications/${application.id}`);
}
const read = (page: Page, id: string) => call(page, `/applications/${id}`);

/** Close every ready application of the seed, so the queue is the test's own. */
async function emptyQueue(page: Page) {
  const ready = await call(page, "/applications?stage=ready&limit=200");
  if (!ready.items.length) return;
  await call(page, "/applications/bulk", "POST", {
    action: "close",
    outcome: "not_pursued",
    items: ready.items.map((item: { id: string; version: number }) => ({
      id: item.id,
      expected_version: item.version,
    })),
  });
}

test("five ready applications are sent from Street with five stamps and no navigation", async ({
  page,
}) => {
  test.setTimeout(60000);
  await emptyQueue(page);
  const prefix = unique("Send loop");
  const queue = [];
  for (let index = 1; index <= 5; index++)
    queue.push(
      await make(page, `${prefix} ${index}`, {
        ready: true,
        deadline: `2000-01-0${index}`,
      }),
    );
  await page.reload();
  await page.locator(`a[href="#applications/${queue[0].id}"]`).first().click();
  await expect(page).toHaveURL(new RegExp(`#applications/${queue[0].id}$`));
  await expect(page.getByText("1 of 5 ready to send")).toBeVisible();
  for (const [index, app] of queue.entries()) {
    await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
    await expect(
      page
        .getByRole("region", { name: "This application" })
        .getByText(`${prefix} ${index + 1}`),
    ).toBeVisible();
    await look(page);
    await visible(page, STAMP).click();
    await expect(slip(page)).toContainText("Applied to Example Labs.");
    await expect(page.locator("#content")).toBeFocused();
  }
  await expect(heading(page)).toHaveText("All sent");
  await expect(page).toHaveTitle(/^All sent/);
  await expect(
    page.getByText(/^You sent \d+ applications today: /),
  ).toContainText("Example Labs");
  await expect(
    page.getByRole("link", { name: "Back to Street" }),
  ).toHaveAttribute("href", "#today");
  for (const app of queue) {
    const sent = await read(page, app.id);
    expect([sent.stage, !!sent.applied_at]).toEqual(["applied", true]);
  }
  // Undo brings the last one back, ready and never sent.
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(page).toHaveURL(new RegExp(`#applications/${queue[4].id}$`));
  await expect(visible(page, STAMP)).toBeVisible();
  await expect
    .poll(async () => {
      const back = await read(page, queue[4].id);
      return [back.stage, back.applied_at, back.ready];
    })
    .toEqual(["shortlisted", null, true]);
  // The keyboard: Shift and Enter stamp it again.
  await look(page);
  await page.locator("body").press("Shift+Enter");
  await expect(heading(page)).toHaveText("All sent");
  expect((await read(page, queue[4].id)).stage).toBe("applied");
});

test("every desk links to the ad and names its site, if the address names one", async ({
  page,
}) => {
  const app = await make(page, unique("Linked"), { ready: true });
  const unfinished = await make(page, unique("Linked too"));
  const sent = await make(page, unique("Linked and sent"), {
    stage: "applied",
  });
  let url = "https://good.example.test/jobs/1";
  await page.route(/\/api\/v1\/applications\/[^/?]+(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: { ...body, job: { ...body.job, url } },
    });
  });
  await go(page, `applications/${app.id}`);
  const link = page.getByRole("link", { name: "Open their site" }).first();
  await expect(link).toHaveAttribute("href", url);
  await expect(sheet(page, "Send it in three steps")).toContainText(
    "Opens good.example.test in a new tab.",
  );
  const ad = page
    .getByRole("region", { name: "This application" })
    .getByRole("link", { name: "Open the ad on good.example.test" });
  for (const desk of [
    app.id,
    `${app.id}?look=cv`,
    unfinished.id,
    `${unfinished.id}?look=writing`,
    sent.id,
  ]) {
    await go(page, `applications/${desk}`);
    if (isPhone(page) && desk.includes("?look="))
      await page
        .getByRole("link", { name: "Back to your papers" })
        .first()
        .click();
    await showControls(page);
    await expect(ad).toHaveAttribute("href", url);
    await expect(ad).toHaveAttribute("rel", "noreferrer noopener");
    await expect(page.getByRole("link", { name: /^Open the ad/ })).toHaveCount(
      1,
    );
    await fitsViewport(page);
  }
  url = "https://good.example.test\\.other.example.test/";
  await go(page, `applications/${app.id}`);
  await page.reload();
  await expect(page.getByText("can be read in two ways")).toHaveCount(1);
  await expect(link).toHaveCount(0);
  await showControls(page);
  await expect(page.getByRole("link", { name: /^Open the ad/ })).toHaveCount(0);
});

test("in a low window the next step and the way to the ad are in sight at once", async ({
  page,
}) => {
  test.skip(isPhone(page), "The heights are those of a laptop.");
  const unfinished = await make(page, unique("Low"));
  await call(page, `/applications/${unfinished.id}`, "PATCH", {
    expected_version: unfinished.version,
    priority: 1,
  });
  const ready = await make(page, unique("Low and ready"), { ready: true });
  const met = await make(page, unique("Low and met"), { stage: "applied" });
  await call(page, `/applications/${met.id}`, "PATCH", {
    expected_version: met.version,
    reply: { kind: "interview", interview: { day: localDay(1) } },
  });
  await page.route(/\/api\/v1\/applications\/[^/?]+(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const job = {
      ...body.job,
      title: "Software Engineer for Test Benches and Measurement Data",
      company: "Beispielwerke Automotive Engineering GmbH & Co. KG",
      url: "https://good.example.test/jobs/1",
    };
    await route.fulfill({ response, json: { ...body, job } });
  });
  const card = page.getByRole("region", { name: "This application" });
  for (const height of [900, 830, 790, 650]) {
    await page.setViewportSize({ width: 1440, height });
    for (const app of [unfinished, ready, met]) {
      await go(page, `applications/${app.id}`);
      await settled(page);
      await expect(card.getByText("Next:")).toBeInViewport({ ratio: 1 });
      await expect(
        card.getByRole("link", { name: "Open the ad on good.example.test" }),
      ).toBeInViewport({ ratio: 1 });
    }
  }
});

test("a stamp that is refused leaves the desk in place", async ({ page }) => {
  const app = await make(page, unique("Refused"), { ready: true });
  await go(page, `applications/${app.id}`);
  await page.route(/\/api\/v1\/applications\/[^/?]+$/, (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({
          status: 409,
          json: {
            error: {
              code: "conflict",
              status: 409,
              message: "Changed elsewhere.",
              details: { current_version: app.version + 1, id: app.id },
            },
          },
        })
      : route.continue(),
  );
  await look(page);
  await visible(page, STAMP).click();
  // It stays until it is put away, and is read out at once.
  await expect(page.getByRole("alert")).toContainText(
    "This application changed somewhere else meanwhile.",
  );
  await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
  await expect(visible(page, STAMP)).toBeFocused();
  expect((await read(page, app.id)).stage).toBe("shortlisted");
});

test("a form question keeps its draft, choices and answer through removal and undo", async ({
  page,
}) => {
  const app = await make(page, unique("Office hours"));
  await go(page, `applications/${app.id}`);
  const add = page.getByRole("button", { name: "Add a question" });
  const form = dialog(page);
  const label = form.getByLabel("Their question");
  const submit = form.getByRole("button", { name: "Add it" });
  await add.click();
  await label.fill("Which shift?");
  await form.getByLabel("Character limit").fill("0");
  await expect(submit).toBeDisabled();
  await form.getByLabel("Kind of answer").selectOption("choice");
  await form.getByLabel("Choices").fill("Early\nEarly");
  await expect(submit).toBeDisabled();
  await form.getByLabel("Choices").fill("Early\nLate");
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays");
  await page.reload();
  await add.click();
  await expect(label).toHaveValue("Which shift?");
  await expect(form.getByLabel("Choices")).toHaveValue("Early\nLate");
  await submit.click();
  await page.getByRole("button", { name: "Write it: Which shift?" }).click();
  await form.getByRole("radio", { name: "Late" }).check();
  const keep = form.getByRole("button", { name: "Keep it", exact: true });
  await keep.click();
  // The dialog also says “Late”. It closes only after the save succeeds.
  await expect(form).toHaveCount(0);
  await expect(page.getByText("Late", { exact: true })).toBeVisible();
  const { questions, answers } = await read(page, app.id);
  expect(questions[0]).toMatchObject({
    type: "choice",
    options: ["Early", "Late"],
    max_length: null,
  });
  expect(answers).toEqual({ [questions[0].id]: "Late" });
  await pick(
    page,
    page.getByRole("button", { name: "More for Which shift?" }),
    "Edit question",
  );
  await label.fill("Preferred shift?");
  await keep.click();
  await pick(
    page,
    page.getByRole("button", { name: "More for Preferred shift?" }),
    "Take out",
  );
  await expect(slip(page)).toContainText("Took out the question");
  await expect(add).toBeFocused();
  expect(await read(page, app.id)).toMatchObject({
    questions: [],
    answers: {},
  });
  await undo(page);
  await expect(
    page.getByText("Preferred shift?", { exact: true }),
  ).toBeVisible();
  expect(await read(page, app.id)).toMatchObject({
    questions: [{ ...questions[0], label: "Preferred shift?" }],
    answers,
  });
  await fitsViewport(page);
});

/** The current version and lines of Facts about me. */
const answerFacts = async (page: Page) =>
  (await call(page, "/preferences")).sections.find(
    (s: { section: string }) => s.section === "facts",
  );

test("the person picks a fact for a starting salary in their own order", async ({
  page,
}) => {
  const app = await make(page, unique("Salary"));
  const label = "What is your expected starting salary?";
  await elsewhere(page, app.id, { questions: [{ id: "pay", label }] });
  const lines = [
    "Available from February 2027.",
    "I ask for EUR 80,000 a year.",
  ];
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items: lines.map((text) => ({ text })),
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Write it: " + label }).click();
  const form = dialog(page);
  const choices = form.getByRole("button", { name: "Use this" });
  await expect(choices).toHaveCount(2);
  await choices.nth(1).click();
  await expect(form.getByLabel(label)).toHaveValue(lines[1]);
});

test("any form language can use a folded list of facts and reopen it after saving", async ({
  page,
}) => {
  const app = await make(page, unique("Languages"));
  const label = "いつから働けますか？";
  await elsewhere(page, app.id, { questions: [{ id: "day", label }] });
  const items = Array.from({ length: 7 }, (_, i) => ({
    text: `Line ${i + 1}`,
  }));
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items,
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Write it: " + label }).click();
  const form = dialog(page);
  const fold = form.getByText("Facts about me", { exact: true });
  await expect(fold).toBeVisible();
  await expect(form.getByText(/Line 1/)).not.toBeVisible();
  await fold.click();
  const use = form.getByRole("button", { name: "Use this" });
  await expect(use).toHaveCount(7);
  await use.last().click();
  await expect(form.getByLabel(label)).toHaveValue("Line 7");
  await form.getByRole("button", { name: "Keep it", exact: true }).click();
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items: items.slice(0, 2),
  });
  await page.reload();
  await page.getByRole("button", { name: "Change: " + label }).click();
  await expect(fold).toBeVisible();
  await expect(form.getByText(/Line 1/)).not.toBeVisible();
  await fold.click();
  await expect(form.getByText(/Line 1/)).toBeVisible();
});

test("saving a new fact names who can read it before the button", async ({
  page,
}) => {
  const app = await make(page, unique("Permission"));
  await elsewhere(page, app.id, {
    questions: [{ id: "start", label: "Start date" }],
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Write it: Start date" }).click();
  await dialog(page).getByLabel("Start date").fill("May");
  await expect(dialog(page)).toContainText(
    /Chai saves this fact on the computer it runs on.*Connected agents and scripts with access can read it.*Keep it for next time/,
  );
});

for (const kind of ["boolean", "text"]) {
  test(`an old answer draft needs a decision after a change to ${kind}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Permit"));
    const old = {
      id: "permit",
      label: "Do you have a work permit?",
      type: "boolean",
    };
    await elsewhere(page, app.id, { questions: [old] });
    await go(page, `applications/${app.id}`);
    const write = page.getByRole("button", { name: /^Write it:/ });
    const form = dialog(page);
    await write.click();
    await form.getByRole("radio", { name: "Yes" }).check();
    await page.keyboard.press("Escape");
    const label =
      kind === "boolean" ? "Do you need visa sponsorship?" : old.label;
    await elsewhere(page, app.id, {
      questions: [{ ...old, label, type: kind }],
    });
    await page.reload();
    await write.click();
    await expect(form).toContainText("Your earlier draft");
    await expect(form).toContainText(old.label);
    await expect(form).toContainText("Yes");
    await expect(form).toContainText(label);
    await expect(form.getByRole("radio", { checked: true })).toHaveCount(0);
    const keep = form.getByRole("button", { name: "Keep it", exact: true });
    await expect(keep).toBeDisabled();
    await page.keyboard.press("Escape");
    await write.click();
    await form
      .getByRole("button", {
        name: kind === "boolean" ? "Start again" : "Use this draft",
      })
      .click();
    if (kind === "boolean")
      await form.getByRole("radio", { name: "No" }).check();
    else await expect(form.getByLabel(label)).toHaveValue("Yes");
    expect((await read(page, app.id)).answers).toEqual({});
    await keep.click();
    await expect(slip(page)).toContainText("Kept your answer");
    expect((await read(page, app.id)).answers).toEqual({
      permit: kind === "boolean" ? false : "Yes",
    });
  });
}

test("keeping a desk answer preserves the earlier facts", async ({ page }) => {
  const app = await make(page, unique("Languages"));
  const label = "Which languages do you speak?";
  await elsewhere(page, app.id, { questions: [{ id: "languages", label }] });
  const facts = await answerFacts(page);
  const agent = await connected(page);
  await agent("/preferences/facts", "PUT", {
    expected_version: facts.version,
    items: [],
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Write it: " + label }).click();
  const form = dialog(page);
  await form.getByLabel(label).fill("English");
  await form.getByRole("button", { name: "Keep it for next time" }).click();
  await expect(form.getByRole("status")).toContainText(
    "Kept in Facts about me",
  );
  expect(await answerFacts(page)).toMatchObject({
    items: [{ text: label + "\nAnswer: English" }],
    before: { items: facts.items },
  });
});

test("a form question keeps a new fact on request", async ({ page }) => {
  const app = await openReady(page, "Languages");
  const notice = { text: "My notice period is one month" };
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items: [notice],
  });
  const form = dialog(page);
  const keep = form.getByRole("button", { name: "Keep it", exact: true });
  const add = page.getByRole("button", { name: "Add a question" });
  await add.click();
  await form.getByLabel("Their question").fill("Which languages do you speak?");
  await form.getByLabel("Character limit").fill("12");
  await form.getByRole("button", { name: "Add it" }).click();
  const write = page.getByRole("button", {
    name: /^Write it: Which languages/,
  });
  await write.click();
  await expect(form).toContainText(notice.text);
  const words = form.getByLabel("Which languages do you speak?");
  await words.fill("English and German");
  await expect(form.getByRole("alert")).toContainText("too long");
  await words.fill("English");
  expect((await answerFacts(page)).items).toEqual([notice]);
  await form.getByRole("button", { name: "Keep it for next time" }).click();
  await expect(form.getByRole("status")).toContainText(
    "Kept in Facts about me",
  );
  expect((await answerFacts(page)).items).toEqual([
    notice,
    { text: "Which languages do you speak?\nAnswer: English" },
  ]);
  expect((await read(page, app.id)).answers).toEqual({});
  await words.fill("");
  await form.getByRole("button", { name: "Use this" }).last().click();
  await expect(words).toHaveValue("English");
  await keep.click();
  await expect(slip(page)).toContainText("Kept your answer");
  await add.click();
  await form.getByLabel("Their question").fill("Kündigungsfrist");
  await form.getByRole("button", { name: "Add it" }).click();
  await page.getByRole("button", { name: "Write it: Kündigungsfrist" }).click();
  await form.getByRole("button", { name: "Use this" }).first().click();
  await expect(form.getByLabel("Kündigungsfrist")).toHaveValue(notice.text);
  await fitsViewport(page);
});

test("a numeric form answer survives conflicting facts and a change of kind needs a decision", async ({
  page,
}) => {
  const app = await make(page, unique("Expected pay"));
  const permit = { text: "I need a visa to work in Canada" };
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items: [permit],
  });
  await go(page, `applications/${app.id}`);
  const form = dialog(page);
  const label = form.getByLabel("Their question");
  const kind = form.getByLabel("Kind of answer");
  const keep = form.getByRole("button", { name: "Keep it", exact: true });
  await page.getByRole("button", { name: "Add a question" }).click();
  await label.fill("Expected salary");
  await kind.selectOption("number");
  await form.getByRole("button", { name: "Add it" }).click();
  await page.getByRole("button", { name: "Write it: Expected salary" }).click();
  const salary = form.getByLabel("Expected salary");
  await salary.fill("75000");
  const save = form.getByRole("button", { name: "Keep it for next time" });
  await expect(save).toBeVisible();
  const other = { text: "I can start in April" };
  await call(page, "/preferences/facts", "PUT", {
    expected_version: (await answerFacts(page)).version,
    items: [permit, other],
  });
  await save.click();
  await expect(form.getByRole("alert")).toContainText(
    "changed in another window",
  );
  await expect(salary).toHaveValue("75000");
  await save.click();
  await expect(form.getByRole("status")).toContainText(
    "Kept in Facts about me",
  );
  expect((await answerFacts(page)).items).toEqual([
    permit,
    other,
    { text: "Expected salary\nAnswer: 75000" },
  ]);
  await keep.click();
  await expect(slip(page)).toContainText("Kept your answer");
  const {
    questions: [{ id }],
  } = await read(page, app.id);
  await pick(
    page,
    page.getByRole("button", { name: "More for Expected salary" }),
    "Edit question",
  );
  await label.fill("Do you need a work permit?");
  await kind.selectOption("boolean");
  await keep.click();
  await expect(form.getByRole("alert")).toBeVisible();
  expect((await read(page, app.id)).answers).toEqual({ [id]: 75000 });
  await form.getByRole("checkbox", { name: /Remove my answer/ }).check();
  await keep.click();
  await page.getByRole("button", { name: /Write it: Do you need/ }).click();
  await expect(form).toContainText(permit.text);
  await expect(form.getByRole("radio", { checked: true })).toHaveCount(0);
  await form.getByRole("radio", { name: "No" }).check();
  await keep.click();
  await expect(slip(page)).toContainText("Kept your answer");
  expect((await read(page, app.id)).answers).toEqual({ [id]: false });
});

test("a form question changed in another window shows both versions and protects the answer draft", async ({
  page,
}) => {
  const app = await make(page, unique("Two questions"));
  const q = { id: "shift", label: "Shift" };
  await elsewhere(page, app.id, { questions: [q] });
  await go(page, `applications/${app.id}`);
  await pick(
    page,
    page.getByRole("button", { name: "More for Shift" }),
    "Edit question",
  );
  const form = dialog(page);
  await form.getByLabel("Their question").fill("Which shift?");
  await elsewhere(page, app.id, {
    questions: [{ ...q, label: "Preferred hours" }],
  });
  const keep = form.getByRole("button", { name: "Keep it", exact: true });
  await keep.click();
  await expect(form).toContainText("Preferred hours");
  await expect(form).toContainText("Which shift?");
  await form.getByRole("button", { name: "Keep mine" }).click();
  await page.getByRole("button", { name: "Write it: Which shift?" }).click();
  await form.getByLabel("Which shift?").fill("Mornings");
  await elsewhere(page, app.id, {
    questions: [{ ...q, label: "How many days?", type: "number" }],
  });
  await keep.click();
  await expect(form.getByRole("alert")).toContainText("changed somewhere else");
  await expect(form.getByLabel("Which shift?")).toHaveValue("Mornings");
  expect((await read(page, app.id)).answers).toEqual({});
});

test("a form question cannot be added once another window records sending", async ({
  page,
}) => {
  const app = await openReady(page, "Sent");
  const add = page.getByRole("button", { name: "Add a question" });
  const form = dialog(page);
  await add.click();
  await form.getByLabel("Their question").fill("When can you start?");
  await elsewhere(page, app.id, {
    stage: "applied",
    questions: [{ id: "start", label: "Start date" }],
    answers: { start: "April" },
  });
  await form.getByRole("button", { name: "Add it" }).click();
  await expect(form.getByRole("alert")).toContainText("changed somewhere else");
  await expect(form.getByLabel("Their question")).toHaveValue(
    "When can you start?",
  );
  await form.getByRole("button", { name: "Back" }).click();
  await page.reload();
  await page.getByText("Your answers on their form").click();
  await expect(page.getByText("April", { exact: true })).toBeVisible();
  await expect(add).toHaveCount(0);
  await expect(
    page.getByRole("button", {
      name: /^(Edit question|Take out question|More for Start date|Change: Start date)/,
    }),
  ).toHaveCount(0);
  expect((await read(page, app.id)).questions).toHaveLength(1);
});

test("a question only shows its own answer", async ({ page }) => {
  const app = await make(page, unique("Florist"));
  const path = `/applications/${app.id}`;
  const answers = { years: 0, weekends: false };
  await call(page, path, "PATCH", {
    expected_version: app.version,
    questions: [
      { id: "constructor", label: "Preferred shift", required: true },
      { id: "years", label: "Years of experience", type: "number" },
      { id: "weekends", label: "Weekend availability", type: "boolean" },
    ],
    answers,
  });
  await go(page, `applications/${app.id}`);
  const rows = page
    .getByRole("region", { name: "Questions on their form" })
    .getByRole("listitem");
  const shift = rows.filter({ hasText: "Preferred shift" });
  const copy = shift.getByRole("button", {
    name: "Copy the answer to Preferred shift",
  });
  await expect(shift.getByText("No answer yet")).toBeVisible();
  await expect(shift.getByText(/they need one/)).toBeVisible();
  await expect(copy).toHaveCount(0);
  const years = rows.filter({ hasText: "Years of experience" });
  const weekends = rows.filter({ hasText: "Weekend availability" });
  await expect(years.getByText("0", { exact: true })).toBeVisible();
  await expect(weekends.getByText("No", { exact: true })).toBeVisible();

  // It is written here, with the others left as they are.
  await shift.getByRole("button", { name: /^Write it/ }).click();
  const asked = page.getByRole("dialog", { name: "Your answer" });
  await asked.getByLabel("Preferred shift").fill("Mornings");
  await asked.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(
    shift.getByRole("button", { name: "Change: Preferred shift" }),
  ).toBeFocused();
  await expect(shift.getByText("Mornings")).toBeVisible();
  await expect(copy).toBeVisible();
  expect((await read(page, app.id)).answers).toEqual({
    ...answers,
    constructor: "Mornings",
  });
  // A number is one, and yes or no is picked.
  await years.getByRole("button", { name: /^Change/ }).click();
  await asked.getByLabel("Years of experience").fill("four");
  await expect(asked).toContainText("This is not a number.");
  await asked.getByLabel("Years of experience").fill("4");
  await asked.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(years.getByText("4", { exact: true })).toBeVisible();
  await weekends.getByRole("button", { name: /^Change/ }).click();
  await asked.getByRole("radio", { name: "Yes" }).check();
  await expect(
    asked.getByText("Facts about me", { exact: true }),
  ).toBeVisible();
  await asked.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(weekends.getByText("Yes", { exact: true })).toBeVisible();
});

test("a PDF CV makes an application ready to send, and a letter can still be added", async ({
  page,
}) => {
  const title = unique("PDF only");
  const made = await make(page, title);
  expect(made.missing).toEqual(["cv"]);
  // The agent's salary expectation shows in Before you send.
  const app = await call(page, `/applications/${made.id}`, "PATCH", {
    expected_version: made.version,
    salary: "CHF 98,000 a year",
  });
  await go(page, `applications/${app.id}`);
  await expect(page.getByRole("region", { name: "Your papers" })).toContainText(
    "0 of 1 here",
  );
  const letter = row(page, "Letter");
  await expect(letter).toContainText("Optional, unless they ask for one");
  await addFile(page, "CV", pdfFile("cv.pdf", "Synthetic CV"));
  await expect(slip(page)).toContainText("Added the CV.", { timeout: 15000 });
  await expect.poll(async () => (await read(page, app.id)).ready).toBe(true);
  // Nothing is missing: its desk is the one of a ready application.
  await expect(visible(page, STAMP)).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "1. Take your papers" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "This application" }),
  ).toContainText("Your CV is here.");
  // The optional letter can still be drafted or added here.
  await expect(
    page.getByRole("button", { name: "Ask in the chat" }),
  ).toBeVisible();
  await expect(letter).toHaveCount(0);
  await expect(
    page.getByText("A letter is optional, unless they ask for one."),
  ).toBeVisible();
  await fitsViewport(page);
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page
      .getByRole("button", { name: "Add a PDF as your letter" })
      .press("Enter"),
  ]);
  await chooser.setFiles(pdfFile("letter.pdf", "Synthetic letter"));
  await expect(slip(page)).toContainText("Added the letter.");
  await expect(page.getByRole("button", { name: "Letter PDF" })).toBeVisible();
  await expect(page.getByText("A letter is optional")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Ask in the chat" }),
  ).toHaveCount(0);
  await expect(page.locator("#content")).toBeFocused();
  await expect(page.getByText("You ask for CHF 98,000 a year")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Copy CHF 98,000 a year" }),
  ).toBeVisible();
  // The row in the list says it too.
  await go(page, "applications?stage=ready");
  await expect(page.getByRole("row", { name: title })).toContainText(
    "You ask for CHF 98,000 a year",
  );
});

/** The desk is ready with the CV alone, and its line about the letter is there. */
async function withoutLetter(page: Page) {
  await expect(
    page.getByText("A letter is optional, unless they ask for one."),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "This application" }),
  ).toContainText("Your CV is here.");
  await expect(page.getByRole("button", { name: "CV PDF" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Letter PDF" })).toHaveCount(0);
  await expect(page.getByText("There is no text")).toHaveCount(0);
}
/** The letters that are stored, each with whether its PDF is there. */
const lettersOf = async (page: Page, id: string): Promise<boolean[]> =>
  (await call(page, `/documents?application_id=${id}`)).items
    .filter((item: { kind: string }) => item.kind === "letter")
    .map((item: { complete: boolean }) => item.complete);

test("a letter whose PDF was still on its way when the page was loaded again is not here", async ({
  page,
}) => {
  const app = await makeCv(page, unique("On its way"), CLEAN_CV, false);
  await go(page, `applications/${app.id}`);
  await withoutLetter(page);
  const answer = hold();
  await page.route("**/api/v1/transfers*", async (route) => {
    await answer.held;
    await route.abort();
  });
  await addFile(page, "letter", pdfFile("letter.pdf", "Synthetic letter"));
  await expect.poll(() => lettersOf(page, app.id)).toEqual([false]);
  await page.reload();
  answer.release();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await withoutLetter(page);
  // The next file completes that version, and no second one is made.
  await addFile(page, "letter", pdfFile("letter.pdf", "Synthetic letter"));
  await expect(slip(page)).toContainText("Added the letter.");
  await expect(page.getByRole("button", { name: "Letter PDF" })).toBeEnabled();
  await expect(
    page.getByRole("region", { name: "This application" }),
  ).toContainText("Everything is here.");
  expect(await lettersOf(page, app.id)).toEqual([true]);
});

test("a letter that is refused is not here, and the reason stays", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Refused letter"), CLEAN_CV, false);
  await go(page, `applications/${app.id}`);
  // What was made for it cannot be removed again.
  await page.route("**/api/v1/documents/*", (route) =>
    route.request().method() === "DELETE" ? route.abort() : route.fallback(),
  );
  await addFile(page, "letter", {
    name: "letter.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("no PDF at all"),
  });
  const reason = page
    .getByRole("alert")
    .filter({ hasText: "letter.pdf was not added." });
  await expect(reason).toBeVisible();
  await expect.poll(() => lettersOf(page, app.id)).toEqual([false]);
  await comeBack(page);
  await settled(page);
  await expect(reason).toBeVisible();
  await withoutLetter(page);
  await page.unroute("**/api/v1/documents/*");
  await addFile(page, "letter", pdfFile("letter.pdf", "Synthetic letter"));
  await expect(page.getByRole("button", { name: "Letter PDF" })).toBeEnabled();
  await expect(reason).toHaveCount(0);
  expect(await lettersOf(page, app.id)).toEqual([true]);
});

test("a PDF the person adds replaces a version of which only the source is here", async ({
  page,
}) => {
  /** Store the source of a paper whose PDF then never comes. */
  const sourceOnly = (id: string, kind: "cv" | "letter") =>
    call(page, "/documents", "POST", {
      application_id: id,
      kind,
      title: "From a program",
      source: syntheticTex("Written by a program").toString(),
      pdf: { name: `${kind}.pdf`, size: 1 },
    });
  /** The versions of a paper, the newest first. */
  const versions = async (id: string, kind: string) =>
    (await call(page, `/documents?application_id=${id}`)).items
      .filter((item: { kind: string }) => item.kind === kind)
      .map((item: { complete: boolean; text_from: string }) => [
        item.complete,
        item.text_from,
      ]);
  const replaced = [
    [true, "pdf"],
    [false, "tex"],
  ];
  const app = await makeCv(page, unique("Letter source"), CLEAN_CV, false);
  await sourceOnly(app.id, "letter");
  await go(page, `applications/${app.id}`);
  await withoutLetter(page);
  await addFile(page, "letter", pdfFile("letter.pdf", "Synthetic letter"));
  await expect(slip(page)).toContainText("Added the letter.");
  await expect(page.getByRole("button", { name: "Letter PDF" })).toBeEnabled();
  expect(await versions(app.id, "letter")).toEqual(replaced);

  // A paper that is still missing too.
  const missing = await make(page, unique("CV source"));
  await sourceOnly(missing.id, "cv");
  await go(page, `applications/${missing.id}`);
  await expect(row(page, "CV")).toContainText("Its PDF is not here yet");
  await addFile(page, "CV", pdfFile("cv.pdf", CLEAN_CV));
  await expect(page.getByRole("button", { name: "CV PDF" })).toBeEnabled();
  expect(await versions(missing.id, "cv")).toEqual(replaced);
});

for (const [kind, name, other] of [
  ["cv", "CV", "letter"],
  ["letter", "letter", "cv"],
])
  test(`new versions of a ${name} they do not want are said without their PDF, and can be removed`, async ({
    page,
  }) => {
    const app = await make(page, unique("New version"), { ready: true });
    await call(page, `/applications/${app.id}`, "PATCH", {
      expected_version: app.version,
      required_documents: [other],
    });
    let [last] = (
      await call(page, `/documents?application_id=${app.id}`)
    ).items.filter((item: { kind: string }) => item.kind === kind);
    for (const title of ["Second", "Third"])
      last = await call(page, "/documents", "POST", {
        application_id: app.id,
        kind,
        title,
        previous_id: last.id,
        pdf: { name: `${kind}.pdf`, size: 1 },
      });
    await go(page, `applications/${app.id}`);
    const pdf = page.getByRole("button", {
      name: new RegExp(`^${name} PDF`, "i"),
    });
    await expect(pdf).toHaveCount(0);
    await fitsViewport(page);
    for (const number of [3, 2]) {
      const left = page.getByRole("alert").filter({
        hasText: `Version ${number} of your ${name} is here without its PDF.`,
      });
      await expect(left).toContainText(
        `Version ${number - 1} is no longer in use.`,
      );
      await left
        .getByRole("button", { name: `Remove version ${number}` })
        .click();
      await expect(slip(page)).toContainText(
        `Version ${number - 1} is in use again.`,
      );
    }
    await expect(pdf).toBeEnabled();
    await expect(page.getByRole("main")).toBeFocused();
  });

test("a letter they ask for has to be there, and can be left out again", async ({
  page,
}) => {
  const app = await make(page, unique("Asked for"));
  await go(page, `applications/${app.id}`);
  const papers = page.getByRole("region", { name: "Your papers" });
  const letter = row(page, "Letter");
  await letter
    .getByRole("button", { name: "They do want one: a letter" })
    .click();
  await expect(slip(page)).toContainText("wants a letter.");
  await expect(letter).toContainText("Not here yet");
  await expect(papers).toContainText("0 of 2 here");
  await expect(page.getByText("Missing: CV, letter")).toBeVisible();
  await letter
    .getByRole("button", { name: "They do not want one: a letter" })
    .click();
  await expect(letter).toContainText("Optional, unless they ask for one");
  await expect(papers).toContainText("0 of 1 here");
});

test("a shortlisted page says what is missing once, with one upload each and a requirement field on intent", async ({
  page,
}) => {
  const title = unique("Preparing");
  const app = await make(page, title);
  // The form can finish saving before the first requirement is drawn.
  await drawLate(page);
  await page.goto("about:blank");
  await go(page, `applications/${app.id}`);
  // "Missing" once (its building), and each paper has its own way here.
  await expect(
    page.getByText(/missing/i).filter({ visible: true }),
  ).toHaveCount(1);
  await expect(page.getByText(/Missing: CV$/)).toBeVisible();
  await expect(
    row(page, "CV").getByRole("button", { name: "Add a PDF as your CV" }),
  ).toBeVisible();
  await expect(
    row(page, "Letter").getByRole("button", {
      name: "Add a PDF as your letter",
    }),
  ).toBeVisible();
  // The whole title is on the page at every width.
  await expect(
    page.getByRole("region", { name: "This application" }).getByText(title),
  ).toBeVisible();
  // No requirement field at rest; it opens on intent and closes with Esc.
  await expect(page.getByLabel("What else do they ask for?")).toHaveCount(0);
  const asked = page.getByRole("region", { name: "What they ask for" });
  await expect(asked).toHaveCount(0);
  await tab(page, "Job ad");
  await more(page, "Add a requirement");
  await expect(page.getByLabel("What else do they ask for?")).toBeFocused();
  await expect(asked.getByRole("button", { name: "Cancel" })).toBeInViewport({
    ratio: 1,
  });
  await page.keyboard.press("Escape");
  await expect(asked).toHaveCount(0);
  await expect(page.getByRole("main")).toBeFocused();
  // Beside one that is there the button is in the list, and goes with it.
  await more(page, "Add a requirement");
  await asked.getByLabel("What else do they ask for?").fill("A work sample");
  await page.keyboard.press("Enter");
  await expect(
    asked.getByRole("button", { name: "Add a requirement" }),
  ).toBeVisible();
  await expect(asked.getByRole("heading")).toBeFocused();
  await asked.getByRole("button", { name: "Add a requirement" }).click();
  await asked.getByRole("button", { name: "Cancel" }).click();
  await expect(asked.getByRole("heading")).toBeFocused();
  await asked.getByRole("button", { name: "Take out: A work sample" }).click();
  await expect(asked).toHaveCount(0);
  await expect(page.locator("#content")).toBeFocused();
});

test("the building, the work and the chosen sheet follow one another on each desk", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Beside"), CLEAN_CV);
  const review = await proposal(page, app.id);
  const shown = await showWriting(page, app.id);
  const card = sheet(page, "This application");
  const phone = isPhone(page);
  for (const [step, title, first] of [
    ["Papers", "Your papers", "Job ad"],
    ["New CV", "CV", "Job ad"],
    ["Changes", "CV", "CV"],
  ]) {
    if (step === "Changes") {
      // A late answer must not close a note or take the keyboard away.
      await page.getByRole("button", { name: "Show every change" }).click();
      await page.getByRole("button", { name: "Add a note" }).click();
      const note = dialog(page).getByLabel("Your note");
      await note.fill("Ask about the team.");
      const answer = page.waitForResponse(
        async (response) =>
          response.url().endsWith(`/applications/${app.id}/cv`) &&
          (await response.json())?.state === "review",
      );
      shown.now = review;
      await answer;
      await settled(page);
      await expect(note).toBeFocused();
      await expect(note).toHaveValue("Ask about the team.");
      await page.keyboard.press("Escape");
      await expect(
        page.getByRole("group", { name: "Changes", exact: true }),
      ).toBeFocused();
      await expect(
        page.getByRole("heading", { name: "Questions for you" }),
      ).toBeVisible();
    } else {
      if (step === "New CV") {
        shown.now = run(app.id);
        // A fresh visit: the papers already asked for the latest CV.
        await page.goto("about:blank");
      }
      await go(
        page,
        `applications/${app.id}?look=${step === "Papers" ? "papers" : "writing"}`,
      );
    }
    await settled(page);
    const work = sheet(page, title);
    const tabs = page.getByRole("tablist");
    const chosen = page.getByRole("tab", { selected: true });
    await expect(tabs.getByRole("tab")).toHaveText([
      ...(phone ? [step] : []),
      "Job ad",
      "CV",
      "Notes",
      "Chai",
    ]);
    await expect(chosen).toHaveText(phone ? step : first);
    await expect(card).toBeVisible();
    await expect(work).toBeVisible();
    if (phone) {
      await expect(sheet(page, "Job ad")).toBeHidden();
      await chosen.focus();
      await page.keyboard.press("ArrowRight");
      await expect(chosen).toHaveText("Job ad");
      await expect(sheet(page, "Job ad")).toBeVisible();
      await expect(work).toBeHidden();
      await expect(card).toBeHidden();
    } else {
      const paper = sheet(page, first === "CV" ? "As it will look" : "Job ad");
      await expect(paper).toBeVisible();
      const left = (box: Locator) =>
        box.evaluate((el) => el.getBoundingClientRect().left);
      expect(await left(card)).toBeLessThan(await left(work));
      expect(await left(work)).toBeLessThan(await left(paper));
      await card.getByRole("button", { name: "Closed" }).focus();
      await page.keyboard.press("Tab");
      await expect(work.locator(":focus")).toHaveCount(1);
      await work
        .locator(
          "a[href]:visible,button:enabled:visible,input:enabled:visible,summary:visible",
        )
        .last()
        .focus();
      await page.keyboard.press("Tab");
      await expect(chosen).toBeFocused();
    }
    await page.keyboard.press("End");
    if (phone) {
      await page.getByRole("dialog", { name: "Chai" }).press("Escape");
      await page.getByRole("tab", { name: "Notes" }).click();
    } else {
      await expect(chosen).toHaveText("Chai");
      await page.keyboard.press("ArrowLeft");
    }
    await expect(chosen).toHaveText("Notes");
    await expect(chosen).toBeFocused();
    await expect(sheet(page, "Notes and history")).toBeVisible();
    if (step === "Changes")
      await expect(
        page.getByRole("button", { name: "Show less" }),
      ).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("button", { name: "Add a note" }),
    ).toBeFocused();
  }
});

test("beside a long desk the building and the ad stay in sight, and nothing is stretched", async ({
  page,
}) => {
  test.skip(isPhone(page), "On a phone the papers lie one under the other.");
  await page.setViewportSize({ width: 1440, height: 760 });
  const app = await make(page, unique("Long"), {
    posting: "Build reliable services with a small team.\n\n".repeat(60),
    requirements: Array.from({ length: 20 }, (_, index) => ({
      text: `Work sample ${index + 1}`,
    })),
  });
  await go(page, `applications/${app.id}`);
  const height = (part: Locator) =>
    part.evaluate((box) => box.getBoundingClientRect().height);
  const building = page.getByRole("region", { name: "This application" });
  const ad = page.getByRole("region", { name: "Job ad" });
  const papers = page.getByRole("region", { name: "Your papers" });
  const stamp = building.getByRole("button", { name: "Closed" });
  const last = row(page, "Letter");
  await expect(
    papers.getByText("Work sample 20", { exact: true }),
  ).toBeVisible();
  expect(await height(ad)).toBeLessThanOrEqual(760 - 32);
  expect(await height(building)).toBeLessThanOrEqual(760 - 32);
  expect(await height(papers)).toBeGreaterThan(1200);

  await papers.getByText("Work sample 12").scrollIntoViewIfNeeded();
  await expect(stamp).toBeInViewport({ ratio: 1 });
  await expect(ad.getByText("Job ad")).toBeInViewport({ ratio: 1 });
  // The keys scroll the ad by itself, and its name stays above it.
  await expect(ad).toHaveAttribute("tabindex", "0");
  await ad.focus();
  const before = await page.evaluate(() => scrollY);
  await page.keyboard.press("End");
  await expect(ad.getByRole("paragraph").last()).toBeInViewport();
  await expect(ad.getByText("Job ad")).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => scrollY)).toBe(before);

  // A short desk beside a long ad ends with its own last line.
  const short = await make(page, unique("Short"), {
    posting: "Build reliable services with a small team.\n\n".repeat(60),
  });
  await go(page, `applications/${short.id}`);
  await expect(last).toBeVisible();
  expect(await height(papers)).toBeLessThan((await height(ad)) - 100);
  await ad.evaluate((box) => box.scrollIntoView({ block: "end" }));
  await expect(stamp).toBeInViewport({ ratio: 1 });
  // An ad that is seen in full is no stop of the Tab key.
  const whole = await make(page, unique("Whole"));
  await go(page, `applications/${whole.id}`);
  await expect(ad).toContainText("Whole");
  await expect(ad).not.toHaveAttribute("tabindex");
});

test("an open blocking requirement keeps an application from being ready until ticked", async ({
  page,
}) => {
  const app = await make(page, unique("Blocked"), {
    ready: true,
    requirements: [
      { kind: "reference", text: "Two references", blocking: true },
    ],
  });
  expect(app.ready).toBe(false);
  await go(page, `applications/${app.id}`);
  await expect(page.getByText("Must be done before sending")).toBeVisible();
  await page.getByRole("checkbox", { name: /Two references/ }).click();
  await expect.poll(async () => (await read(page, app.id)).ready).toBe(true);
  await expect(visible(page, STAMP)).toBeVisible();
});

test("there is nothing to tick until the papers above it are read", async ({
  page,
}) => {
  const app = await make(page, unique("Reading"), {
    ready: true,
    requirements: [
      { kind: "reference", text: "Two references", blocking: true },
    ],
  });
  // A row grows when its paper is read, and would move the box away under a
  // finger that is pressing it.
  const gate = hold();
  await page.route(/\/api\/v1\/documents\/[0-9a-f]+$/, async (route) => {
    await gate.held;
    await route.continue();
  });
  await go(page, `applications/${app.id}`);
  await expect(row(page, "CV")).toContainText("Opening it");
  const box = page.getByRole("checkbox", { name: /Two references/ });
  await expect(box).toHaveCount(0);
  gate.release();
  await expect(box).toBeVisible();
});

test("a stamp records what came and moves the status by its kind", async ({
  page,
}) => {
  const prefix = unique("Reply");
  for (const [stamp, title, action, status, outcome] of [
    ["Interview", "Stamp: Interview", "Stamp it", "interview", null],
    ["Offer", "Stamp: Offer", "Stamp it", "offer", null],
    ["Closed", "Stamp: Closed", "Close it", "closed", "rejected"],
  ] as const) {
    const app = await make(page, `${prefix} ${stamp}`, { stage: "applied" });
    await go(page, `applications/${app.id}`);
    // The stamps are one press away on a phone.
    const card = page.getByRole("region", { name: "This application" });
    await expect(card).toContainText("You sent it on");
    await showControls(page);
    const stamps = card.getByRole("group", { name: "Stamp it" });
    const button = stamps.getByRole("button", { name: stamp });
    expect((await button.boundingBox())!.y).toBeLessThan(
      page.viewportSize()!.height,
    );
    await expect(
      stamps.getByRole("button", { name: "Applied" }),
    ).toHaveAttribute("aria-pressed", "true");
    await button.click();
    const asked = page.getByRole("dialog", { name: title });
    await asked.getByRole("textbox").last().fill(`Synthetic ${stamp} note.`);
    await asked.getByRole("button", { name: action }).click();
    await expect(asked).toHaveCount(0);
    await expect
      .poll(async () => {
        const after = await read(page, app.id);
        return [after.stage, after.outcome ?? null, after.replies[0]?.note];
      })
      .toEqual([status, outcome, `Synthetic ${stamp} note.`]);
    await showControls(page);
    await expect(stamps.getByRole("button", { name: stamp })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    // Undo takes the answer back with the stamp.
    await slip(page).getByRole("button", { name: "Undo" }).click();
    await expect
      .poll(async () => {
        const after = await read(page, app.id);
        return [after.stage, after.replies.length];
      })
      .toEqual(["applied", 0]);
  }
});

test("the first reply opens the same choices as the key r", async ({
  page,
}) => {
  const app = await make(page, unique("First reply"), { stage: "applied" });
  await go(page, `applications/${app.id}`);
  await more(page, "They answered");
  await dialog(page).getByRole("button", { name: "Something else" }).click();
  await dialog(page)
    .getByLabel("In a few words")
    .fill("Please send your degree.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept what Example Labs wrote.");
  await more(page, "Another answer");
  await expect(dialog(page).getByLabel("In a few words")).toBeVisible();
});

test("the first reply after closing as No reply offers every kind of answer", async ({
  page,
}) => {
  const app = await make(page, unique("Late reply"), {
    stage: "applied",
    appliedDaysAgo: 60,
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Close as no reply" }).click();
  await expect(sheet(page, "How it ended")).toBeVisible();
  await more(page, "They answered after all");
  await expect(dialog(page).getByRole("button")).toHaveText([
    "×",
    "They want to talk",
    "They made an offer",
    "They said no",
    "Something else",
  ]);
});

test("a message leads to Notes before the next reminder", async ({ page }) => {
  const app = await make(page, unique("Message"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "other", note: "Please send a copy of your degree." },
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Open Notes" }).click();
  await expect(page.getByRole("tab", { name: "Notes" })).toBeFocused();
  await expect(sheet(page, "Notes and history")).toContainText(
    "Please send a copy of your degree.",
  );
});

test("the key r asks what they wrote, and an answer that is no stamp moves nothing", async ({
  page,
}) => {
  const app = await make(page, unique("Other"), { stage: "applied" });
  await go(page, `applications/${app.id}`);
  await settled(page);
  await page.keyboard.press("r");
  const asked = dialog(page);
  await expect(asked.getByRole("button")).toHaveText([
    "×",
    "They want to talk",
    "They made an offer",
    "They said no",
    "Something else",
  ]);
  await asked.getByRole("button", { name: "Something else" }).click();
  const other = page.getByRole("dialog", { name: "Something else" });
  await expect(other.getByRole("button", { name: "Keep it" })).toBeDisabled();
  await other.getByLabel("In a few words").fill("Two references by Friday.");
  await other.getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept what Example Labs wrote.");
  const after = await read(page, app.id);
  expect([after.stage, after.replies[0].kind]).toEqual(["applied", "other"]);
  await tab(page, "Notes");
  await expect(
    page.getByRole("region", { name: "Notes and history" }),
  ).toContainText("They wrote to youTwo references by Friday.");
});

test("a stamp pressed again comes off, and Undo puts it back", async ({
  page,
}) => {
  const made = await make(page, unique("Off again"), { stage: "applied" });
  await call(page, `/applications/${made.id}`, "PATCH", {
    expected_version: made.version,
    reply: { kind: "interview", note: "By video." },
  });
  await go(page, `applications/${made.id}`);
  await showControls(page);
  const stamps = page.getByRole("group", { name: "Stamp it" });
  const state = async () => {
    const { stage, replies } = await read(page, made.id);
    return [stage, replies.map((reply: { note: string }) => reply.note)];
  };
  await stamps.getByRole("button", { name: "Interview" }).click();
  await expect(slip(page)).toContainText("Took the stamp “Interview” off");
  expect(await state()).toEqual(["applied", []]);
  await undo(page);
  await expect.poll(state).toEqual(["interview", ["By video."]]);
  await expect(
    stamps.getByRole("button", { name: "Interview" }),
  ).toHaveAttribute("aria-pressed", "true");
  // Twice more, and it was never sent.
  await stamps.getByRole("button", { name: "Interview" }).click();
  await expect.poll(state).toEqual(["applied", []]);
  await expect(stamps.getByRole("button", { name: "Applied" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await stamps.getByRole("button", { name: "Applied" }).click();
  await expect.poll(state).toEqual(["shortlisted", []]);
  await expect(page.getByText("Not finished").first()).toBeVisible();
  await expect(page.locator("#content")).toBeFocused();
});

test("a quiet application: asked again, waited for, closed as no reply, each with Undo", async ({
  page,
}) => {
  const app = await make(page, unique("No reply"), {
    stage: "applied",
    appliedDaysAgo: 60,
  });
  await go(page, `applications/${app.id}`);
  await expect(
    page.getByRole("heading", { name: "No word for 60 days" }),
  ).toBeVisible();
  // Street leads here to decide: both ways are in sight without scrolling.
  await settled(page);
  for (const name of ["I asked again today", "Close as no reply"])
    await expect(page.getByRole("button", { name })).toBeInViewport();
  if (isPhone(page)) {
    const close = (await page
      .getByRole("button", { name: "Close as no reply" })
      .boundingBox())!;
    expect(close.y + close.height).toBeLessThanOrEqual(
      (await page.locator(".ch-dock").boundingBox())!.y,
    );
  }
  const press = (name: string) => page.getByRole("button", { name }).click();
  await press("I asked again today");
  await expect(slip(page)).toContainText(
    "Written down: you asked Example Labs again today.",
  );
  expect((await read(page, app.id)).asked_again_on).toBe(localDay());
  const card = page.getByRole("region", { name: "This application" });
  await expect(card).toContainText("You asked again on");
  await undo(page);
  await expect(card).toContainText("Quiet for 60 days");
  expect((await read(page, app.id)).asked_again_on).toBeNull();

  await press("Wait 14 more days");
  await expect(slip(page)).toContainText("can wait until");
  expect((await read(page, app.id)).snoozed_until).toBe(localDay(14));
  await undo(page);
  await press("Close as no reply");
  await expect(slip(page)).toContainText(
    "Closed Example Labs. No answer came.",
  );
  expect(await read(page, app.id)).toMatchObject({
    outcome: "no_response",
    closed_on: localDay(),
  });
  await undo(page);
  await expect
    .poll(async () => (await read(page, app.id)).stage)
    .toBe("applied");
  await expect(
    page.getByRole("heading", { name: "No word for 60 days" }),
  ).toBeVisible();
});

test("applications are closed as no reply in bulk from the list", async ({
  page,
}) => {
  test.skip(isPhone(page), "Bulk selection is a desktop pattern.");
  const prefix = unique("No reply");
  const single = await make(page, `${prefix} single`, {
    stage: "applied",
    appliedDaysAgo: 60,
  });
  const first = await make(page, `${prefix} one`, {
    stage: "applied",
    appliedDaysAgo: 50,
  });
  const second = await make(page, `${prefix} two`, {
    stage: "applied",
    appliedDaysAgo: 55,
  });
  await go(page, `applications?stage=applied&q=${encodeURIComponent(prefix)}`);
  const cells = page
    .getByRole("row", { name: prefix })
    .locator("td:nth-child(3)");
  await expect(cells).toHaveCount(3);
  await cells.first().click({ modifiers: ["ControlOrMeta"] });
  await cells.nth(1).click({ modifiers: ["ControlOrMeta"] });
  const bar = page.getByRole("group", { name: "With what is picked" });
  await expect(bar).toContainText("2 picked");
  await expect(bar.getByRole("button")).toContainText([
    "Close as no reply",
    "Close",
    "Set priority",
  ]);
  await bar.getByRole("button", { name: "Close as no reply" }).click();
  await expect(page.locator(".ch-slip.at")).toContainText(
    "Closed 2 applications.",
  );
  const closed = await Promise.all(
    [first, second, single].map(
      async (app) => (await read(page, app.id)).outcome ?? null,
    ),
  );
  expect(closed.filter((value) => value === "no_response")).toHaveLength(2);
});

test("a second press cannot delete an application changed since the question opened", async ({
  page,
}) => {
  const app = await make(page, unique("Changed before deletion"));
  await go(page, `applications/${app.id}`);
  await more(page, "Delete for good");
  const remove = dialog(page).getByRole("button", { name: "Delete for good" });
  await expect(remove).toBeVisible();
  const saved = await elsewhere(page, app.id, { priority: 2 });
  await remove.press("Enter");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  await expect(remove).toBeDisabled();
  await expect(
    dialog(page).getByRole("button", { name: "Back" }),
  ).toBeFocused();
  expect((await read(page, app.id)).version).toBe(saved.version);
});

test("an application is deleted for good from its desk; the job stays, and nothing shows it again", async ({
  page,
}) => {
  const title = unique("Delete me");
  const app = await make(page, title);
  await go(page, `applications/${app.id}`);
  await more(page, "Delete for good");
  await expect(dialog(page)).toContainText("The ad, in Jobs");
  await dialog(page).getByRole("button", { name: "Delete for good" }).click();
  await expect(slip(page)).toContainText("Deleted Example Labs.");
  await expect(page).toHaveURL(/#applications$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Applications",
  );
  await expect(page.getByRole("row", { name: title })).toHaveCount(0);
  expect((await call(page, `/applications?q=${title}`)).total).toBe(0);
  expect((await call(page, `/jobs/${app.job.id}`)).title).toBe(title);
  // Without a reload: not even for a moment from what was read before.
  await page.evaluate(() => {
    new MutationObserver(() => {
      if (document.querySelector(".bcard")) document.body.dataset.ghost = "";
    }).observe(document.body, { childList: true, subtree: true });
  });
  await page.goBack();
  await expect(heading(page)).toHaveText("This application no longer exists");
  await expect(page.locator("[data-ghost]")).toHaveCount(0);
});

test("a CV's changes from the version before, then its newest version removed", async ({
  page,
}) => {
  const app = await make(page, unique("Two versions"), { letter: true });
  const revision = async (text: string, previous_id?: string) => {
    const document = await call(page, "/documents", "POST", {
      application_id: app.id,
      kind: "cv",
      title: "CV",
      pdf: { name: "cv.pdf", size: 1 },
      previous_id,
    });
    await attachSource(page, document.id, text, "cv");
    return document;
  };
  const first = await revision("Data engineer in Zurich");
  await revision("Senior data engineer in Basel", first.id);
  await go(page, `applications/${app.id}`);
  const cv = row(page, "CV");
  await expect(cv).toContainText("Version 2");
  /** Choose something in the menu of the CV. */
  const actions = (item: string) =>
    pick(page, cv.getByRole("button", { name: "More for your CV" }), item);

  await actions("Older versions");
  await expect(dialog(page)).toContainText("Version 2");
  await dialog(page)
    .getByRole("button", { name: "What changed since version 1" })
    .click();
  const changes = page.getByRole("dialog", {
    name: "What changed from 1 to 2",
  });
  await expect(changes.getByRole("list")).toHaveText([
    "Senior data engineer in Basel",
    "Data engineer in Zurich",
  ]);
  await expect(changes.getByText("Added", { exact: true })).toBeVisible();
  await expect(changes.getByText("Taken out", { exact: true })).toBeVisible();
  await changes.getByRole("button", { name: "Back to the versions" }).click();
  await expect(dialog(page)).toContainText("In use");
  await page.keyboard.press("Escape");

  await page.route("**/api/v1/documents/*?*", async (route) => {
    if (route.request().method() !== "DELETE") return route.fallback();
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), cleanup_pending: true },
    });
  });
  await actions("Remove version 2");
  await expect(dialog(page)).toContainText("Version 1 stays.");
  await dialog(page).getByRole("button", { name: "Remove version 2" }).click();
  await expect(slip(page)).toContainText("Removed version 2.");
  await expect(slip(page)).toContainText("will clear the old files from disk");
  await expect(cv).toContainText("Version 1");
  const left = await call(page, `/documents?application_id=${app.id}`);
  expect(left.items.map((item: { id: string }) => item.id)).toEqual([first.id]);
});

test("an older version is used again as a new one", async ({ page }) => {
  const app = await makeCv(page, unique("Again"), "Data engineer in Zurich");
  await go(page, `applications/${app.id}`);
  await expect(row(page, "CV")).toContainText("Version 1");
  await addFile(page, "CV", pdfFile("cv.pdf", "Data engineer in Basel"));
  await expect(row(page, "CV")).toContainText("Version 2");
  await pick(
    page,
    row(page, "CV").getByRole("button", { name: /^More/ }),
    "Older versions",
  );
  await dialog(page).getByRole("button", { name: "Look at version 1" }).click();
  await dialog(page)
    .getByRole("button", { name: "Use version 1 again" })
    .click();
  await expect(slip(page)).toContainText("Version 1 is in use again.");
  await expect(row(page, "CV")).toContainText("Version 3");
  const { items } = await call(page, `/documents?application_id=${app.id}`);
  expect(items).toHaveLength(3);
});

const CLEAN_CV = "Alex Morgan, data engineer. alex@example.test";
const ODD_LETTER =
  "Team player. I baked 4711 loaves. <img src=x onerror=alert7391>";
const hints = (page: Page) =>
  page.getByRole("region", { name: "Things to look at" });
/** The hints are a tab of their own on a phone. */
async function seeHints(page: Page) {
  if (isPhone(page))
    await page.getByRole("tab", { name: /^To look at/ }).click();
}
/** Lay one paper on the desk, beside what the check found in it. */
const check = (page: Page, id: string, kind: "cv" | "letter") =>
  go(page, `applications/${id}?look=${kind}`);

/** An application with a CV. A letter is still missing, unless it needs none. */
async function makeCv(page: Page, title: string, text: string, letter = true) {
  const app = await make(page, title, { letter });
  const document = await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await attachSource(page, document.id, text, "cv");
  return app;
}

test("the ready desk opens each paper's own hints in one press", async ({
  page,
}) => {
  const app = await make(page, unique("Both papers"), {
    ready: true,
    texts: { cv: "Alex Morgan, data engineer.", letter: ODD_LETTER },
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("link", { name: "Check your CV (1 hint)" }).click();
  await expect(hints(page)).toContainText("Could not find your email");
  await page.getByRole("link", { name: "Back to your papers" }).first().click();
  await page.getByRole("link", { name: "Check your letter (1 hint)" }).click();
  await expect(hints(page)).toContainText("Could not find your email");
});

test("a missing letter leads to the desk chat and harness connections", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Letter draft"), CLEAN_CV);
  await showAi(page, { claude: program() });
  const cv = hold();
  await page.route(REVISION, async (route) => {
    await cv.held;
    await route.continue();
  });
  const letter = row(page, "Letter");
  const ask = letter.getByRole("button", { name: "Ask in the chat" });
  try {
    await go(page, `applications/${app.id}`);
    // The CV tab appears when the list arrives, before the CV row grows.
    await expect(
      page.getByRole("tab", { name: "CV", exact: true }),
    ).toBeVisible();
    await expect(row(page, "CV")).toContainText("Opening it");
    await expect(ask).toHaveCount(0);
  } finally {
    cv.release();
  }
  await ask.click();
  await expect(
    page.getByRole("textbox", { name: "Write to chai" }),
  ).toBeFocused();
  await page.reload();
  await letter.getByRole("link", { name: "connected harness" }).click();
  await expect(page.getByRole("button", { name: "New key" })).toBeVisible();
});

test("a paper shows only contact hints and keeps its text plain, and the desk still takes the stamp", async ({
  page,
}) => {
  const app = await make(page, unique("Worth a look"), {
    ready: true,
    texts: { cv: CLEAN_CV, letter: ODD_LETTER },
  });
  await go(page, `applications/${app.id}`);
  await expect(
    page.getByRole("link", { name: "Check your letter (1 hint)" }),
  ).toBeVisible();
  // Nothing to fix in the CV: one quiet line.
  await tab(page, "CV");
  await expect(sheet(page, "CV")).toContainText("Nothing to fix");
  await chooseSheet(page, "Letter");
  await sheet(page, "Letter")
    .getByRole("link", { name: "1 thing to look at" })
    .click();
  await expect(page.locator("#content")).toBeFocused();
  const letter = hints(page);
  const lookAt = page.getByRole("tab", { name: /^To look at/ });
  await expect(page.getByRole("tab")).toHaveText([
    ...(isPhone(page) ? ["Letter"] : []),
    "To look at, 1",
    "Job ad",
    "CV",
    "Notes",
    "Chai",
  ]);
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    "To look at, 1",
  );
  if (isPhone(page)) {
    await expect(letter).toContainText("Could not find your email");
    await tab(page, "Letter");
    await page.getByRole("button", { name: "1 thing to look at" }).click();
    await expect(lookAt).toBeFocused();
  }
  await lookAt.press("ArrowRight");
  await expect(sheet(page, "Job ad")).toContainText("Build reliable services");
  await chooseSheet(page, "CV");
  await expect(sheet(page, "CV")).toBeVisible();
  await chooseSheet(page, "Notes");
  await expect(page.getByRole("button", { name: "Add a note" })).toBeVisible();
  await lookAt.click();
  await expect(letter.getByRole("listitem")).toHaveCount(1);
  await expect(letter).toContainText("Could not find your email");
  await expect(letter).not.toContainText("4711");
  await fitsViewport(page);

  if (!isPhone(page)) {
    await page.setViewportSize({ width: 1000, height: 800 });
    await expect(letter).toBeVisible();
    await fitsViewport(page);
  }
  await tab(page, "Letter");
  await sheet(page, "Letter")
    .getByRole("button", { name: "As software reads it" })
    .click();
  const text = page.getByRole("group", {
    name: "As software reads it: Letter",
  });
  await expect(text).toContainText("<img src=x onerror=alert7391>");
  await expect(text.locator("img")).toHaveCount(0);
  await seeHints(page);
  // What is left stays left, and can be looked at again.
  await letter.getByRole("button", { name: "Leave it" }).first().click();
  await expect(lookAt).toHaveText("To look at");
  await page.reload();
  await expect(lookAt).toHaveText("To look at");
  await seeHints(page);
  await expect(letter).toContainText("Nothing left to look at");

  await page.getByRole("link", { name: "Back to your papers" }).first().click();
  await expect(
    page.getByRole("link", { name: /Check your letter/ }),
  ).toHaveCount(0);
  await look(page);
  await visible(page, STAMP).click();
  await expect(slip(page)).toContainText("Applied to Example Labs.");
  expect((await read(page, app.id)).stage).toBe("applied");
});

/** More space between letters and words as well as a larger font. */
async function largeType(page: Page) {
  await page.evaluate(() => {
    const style = new CSSStyleSheet();
    style.replaceSync(
      "* {font-size:20px!important;line-height:1.5!important;letter-spacing:0.12em!important;word-spacing:0.16em!important}",
    );
    document.adoptedStyleSheets = [style];
  });
}

test("the way to the hints stays above the dock on a small phone", async ({
  page,
}) => {
  test.skip(!isPhone(page), "The button belongs to the phone.");
  const app = await make(page, unique("Small"), {
    ready: true,
    texts: { cv: CLEAN_CV, letter: ODD_LETTER },
  });
  await page.setViewportSize({ width: 320, height: 640 });
  await check(page, app.id, "letter");
  const button = page.getByRole("button", { name: "1 thing to look at" });
  await expect(button).toBeVisible();
  const dock = page.getByRole("navigation", { name: "Places" });
  for (const [width, height] of [
    [375, 667],
    [320, 640],
  ]) {
    await page.setViewportSize({ width, height });
    await page.getByRole("tab", { name: "Letter" }).focus();
    for (const control of [
      "Remove it",
      "PDF",
      "Text",
      "As software reads it",
    ]) {
      await page.keyboard.press("Tab");
      const at = sheet(page, "Letter").getByRole("button", {
        name: control,
        exact: true,
      });
      await expect(at).toBeFocused();
      const box = (await at.boundingBox())!;
      expect
        .soft(box.y + box.height, control + " at " + width)
        .toBeLessThanOrEqual((await button.locator("..").boundingBox())!.y);
      expect.soft(box.y).toBeGreaterThanOrEqual(0);
    }
    await page.evaluate(() => window.scrollTo(0, 0));
  }
  for (const large of [false, true]) {
    if (large) await largeType(page);
    await settled(page);
    const box = (await button.boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(
      (await dock.boundingBox())!.y,
    );
    await fitsViewport(page);
  }
  await button.click();
  await expect(hints(page)).toBeVisible();
  await fitsViewport(page);
});

test("a paper of an application that is not finished has its findings, or one quiet line", async ({
  page,
}) => {
  const odd = await makeCv(page, unique("Odd CV"), "Alex Morgan 4711");
  await go(page, `applications/${odd.id}`);
  await expect(row(page, "CV")).toContainText("1 thing to look at");
  await page.getByRole("link", { name: "Look at your CV" }).click();
  await seeHints(page);
  await expect(hints(page).getByRole("listitem")).toHaveText([
    /^Could not find your email address in the text\. Check that it is there: alex@example\.testLeave it$/,
  ]);
  await hints(page).getByRole("button", { name: "Leave it" }).click();
  await expect(hints(page).getByRole("listitem")).toHaveCount(0);
  await expect(hints(page)).toContainText("Nothing left to look at");
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    "To look at",
  );
  await hints(page).getByRole("button", { name: "Show what I left" }).click();
  await expect(hints(page).getByRole("listitem")).toHaveCount(1);

  const clean = await makeCv(page, unique("Clean CV"), CLEAN_CV);
  await go(page, `applications/${clean.id}`);
  await expect(row(page, "CV")).toContainText("Checked, nothing to fix");
  await page.getByRole("link", { name: "Look at your CV" }).click();
  await seeHints(page);
  await expect(hints(page)).toContainText(
    "Read it once more yourself. A check cannot know if it sounds like you.",
  );
  await expect(hints(page).getByRole("listitem")).toHaveCount(0);
});

const LIST = /\/api\/v1\/documents\?/;
const REVISION = /\/api\/v1\/documents\/[^/?]+$/;
/** Answer these reads with 404 until they are routed no more. */
const refuse = (page: Page, url: RegExp) =>
  page.route(url, (route) =>
    route.request().method() === "GET"
      ? route.fulfill({
          status: 404,
          json: {
            error: { code: "not_found", status: 404, message: "Not found." },
          },
        })
      : route.continue(),
  );

test("a replaced CV whose list cannot be read again shows no old findings", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Replaced"), "Alex Morgan");
  await check(page, app.id, "cv");
  await seeHints(page);
  await expect(hints(page)).toContainText("Could not find your email");
  await refuse(page, LIST);
  await addFile(page, "CV", pdfFile("cv.pdf", `${CLEAN_CV} 8234`));
  await expect(slip(page)).toContainText("Added the CV.");
  await expect(hints(page)).toContainText("Chai could not read it just now");
  await expect(hints(page)).not.toContainText("Could not find your email");
  await page.unroute(LIST);
  await page.reload();
  await seeHints(page);
  await expect(hints(page)).toContainText("Nothing left to look at");
  await expect(hints(page)).not.toContainText("could not read it");
});

test("documents that cannot be read are never called missing or clear", async ({
  page,
}) => {
  const app = await make(page, unique("Unread"), {
    ready: true,
    texts: { cv: CLEAN_CV, letter: ODD_LETTER },
  });
  await refuse(page, REVISION);
  await go(page, `applications/${app.id}`);
  const trouble = page
    .getByRole("alert")
    .filter({ hasText: "Chai could not read your papers just now" });
  await expect(trouble).toBeVisible();
  await expect(visible(page, STAMP)).toBeEnabled();
  await tab(page, "CV");
  await expect(sheet(page, "CV")).toContainText("Chai could not open the CV.");
  await expect(
    page.getByText(/^Nothing to fix|There is no CV on this desk/),
  ).toHaveCount(0);
  // No paper that is there is asked for.
  const cv = await makeCv(page, unique("Unread CV"), CLEAN_CV);
  await go(page, `applications/${cv.id}`);
  await expect(row(page, "CV")).toContainText(
    "Chai could not open it just now",
  );
  await expect(row(page, "CV")).not.toContainText(/Not here yet|Add a PDF/);
  await expect(row(page, "Letter")).toContainText("Not here yet");

  await page.unroute(REVISION);
  await row(page, "CV").getByRole("button", { name: "Try again" }).click();
  await expect(row(page, "CV")).toContainText("Version 1");
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "Letter");
  await expect(sheet(page, "Letter")).toContainText("1 thing to look at");
  await expect(trouble).toHaveCount(0);
});

test("a PDF just attached is not called missing when it cannot be read back", async ({
  page,
}) => {
  const app = await make(page, unique("Attached"), { letter: true });
  await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await go(page, `applications/${app.id}`);
  const cv = row(page, "CV");
  await expect(cv).toContainText("Its PDF is not here yet");
  await refuse(page, REVISION);
  await addFile(page, "CV", pdfFile("cv.pdf", CLEAN_CV));
  await expect(slip(page)).toContainText("Added the CV.");
  await expect(cv).toContainText("Chai could not open it just now");
  await expect(cv).not.toContainText(/not here yet|Add a PDF/);
  await page.unroute(REVISION);
  await cv.getByRole("button", { name: "Try again" }).click();
  await expect(cv).toContainText("Version 1");
});

test("Try again leaves a version removed meanwhile behind", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Removed"), CLEAN_CV);
  const [first] = (await call(page, `/documents?application_id=${app.id}`))
    .items;
  const second = await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
    previous_id: first.id,
  });
  await attachSource(page, second.id, CLEAN_CV, "cv");
  // Removed for good after the page read the list, before it reads the version.
  let removed = false;
  await page.route(`**/api/v1/documents/${second.id}`, async (route) => {
    if (!removed) {
      removed = true;
      const { version } = await call(page, `/documents/${second.id}`);
      await call(
        page,
        `/documents/${second.id}?expected_version=${version}`,
        "DELETE",
      );
    }
    await route.continue();
  });
  await go(page, `applications/${app.id}`);
  const cv = row(page, "CV");
  await expect(cv).toContainText("Chai could not open it just now");
  await cv.getByRole("button", { name: "Try again" }).click();
  await expect(cv).toContainText("Version 1");
  await expect(cv.getByRole("link", { name: "Look at your CV" })).toBeVisible();
});

test("a profile saved a moment ago counts in the findings", async ({
  page,
}) => {
  const app = await make(page, unique("Corrected"), {
    ready: true,
    texts: { cv: "Alex Morgan, alex.new@example.test", letter: CLEAN_CV },
  });
  await check(page, app.id, "cv");
  await seeHints(page);
  await expect(hints(page)).toContainText("alex@example.test");
  await go(page, "profile");
  await page.getByRole("button", { name: "Edit about me" }).click();
  const header = page.getByRole("dialog", { name: "Edit about me" });
  await header.getByLabel("Email").fill("alex.new@example.test");
  await header.getByRole("button", { name: "Keep it" }).click();
  await expect(header).toHaveCount(0);
  await go(page, `applications/${app.id}`);
  await expect(visible(page, STAMP)).toBeVisible();
  await tab(page, "CV");
  await expect(sheet(page, "CV")).toContainText("Nothing to fix", {
    timeout: 3000,
  });
});

/** The characters of an element as they are drawn, line by line from the left. */
const drawn = (locator: Locator) =>
  locator.evaluate((element) => {
    const found: { char: string; x: number; y: number }[] = [];
    const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    while (walker.nextNode()) {
      const text = walker.currentNode.textContent!;
      for (let at = 0; at < text.length; at++) {
        range.setStart(walker.currentNode, at);
        range.setEnd(walker.currentNode, at + 1);
        const box = range.getBoundingClientRect();
        if (box.width) found.push({ char: text[at], x: box.x, y: box.y });
      }
    }
    found.sort((a, b) => (Math.abs(a.y - b.y) > 8 ? a.y - b.y : a.x - b.x));
    return found.map(({ char }) => char).join("");
  });

test("a document cannot turn its words or contact hints around", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Reversed"), CLEAN_CV);
  await page.route(REVISION, async (route) => {
    const response = await route.fetch();
    const json = {
      ...(await response.json()),
      text: "Alex \u20671234",
      pdf_text: { text: "Alex \u202e1234", cut: false },
      checks: [
        {
          code: "email_missing",
          message: "Email: \u202e1234",
          line: null,
        },
      ],
    };
    await route.fulfill({ response, json });
  });
  await check(page, app.id, "cv");
  await seeHints(page);
  const items = hints(page).getByRole("listitem");
  await expect(items).toHaveCount(1);
  expect(await drawn(items.locator("strong"))).toBe("Email: \ufffd1234");
  for (const [id, address] of [
    [app.id, "?look=cv"],
    [
      (
        await make(page, unique("Reversed and ready"), {
          ready: true,
          texts: { cv: CLEAN_CV, letter: CLEAN_CV },
        })
      ).id,
      "",
    ],
  ]) {
    await go(page, `applications/${id}${address}`);
    await tab(page, "CV");
    for (const view of ["Text", "As software reads it"]) {
      await sheet(page, "CV")
        .getByRole("button", { name: view, exact: true })
        .click();
      expect(await drawn(page.getByRole("group", { name: /: CV$/ }))).toBe(
        "Alex \ufffd1234",
      );
    }
  }
});

test("a CV without its PDF has no findings", async ({ page }) => {
  const app = await make(page, unique("No PDF"));
  await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await go(page, `applications/${app.id}`);
  await expect(page.getByText(/Its PDF is not here yet/)).toBeVisible();
  await expect(page.getByText(/to look at|nothing to fix/i)).toHaveCount(0);
});

test("a document with a source also shows what software reads in its PDF", async ({
  page,
}) => {
  const app = await makeCv(
    page,
    unique("Third view"),
    `${CLEAN_CV} ${"plain words ".repeat(2000)}`,
  );
  await check(page, app.id, "cv");
  const views = page.getByRole("group", { name: "Show the CV as" });
  await expect(views.getByRole("button")).toHaveText([
    "PDF",
    "Text",
    "As software reads it",
  ]);
  await views.getByRole("button", { name: "As software reads it" }).focus();
  await page.keyboard.press("Enter");
  const text = page.getByRole("group", { name: "As software reads it: CV" });
  await expect(text).toContainText("Only the first part is shown.");
  await expect(text).toContainText("alex@example.test");
  await fitsViewport(page);

  // Without a source, Text is already the PDF's own text.
  const plain = await make(page, unique("Two views"), { letter: true });
  await go(page, `applications/${plain.id}`);
  await addFile(page, "CV", pdfFile("cv.pdf", CLEAN_CV));
  await page.getByRole("link", { name: "Look at your CV" }).click();
  await expect(views.getByRole("button")).toHaveText(["PDF", "Text"]);
});

async function openReady(page: Page, title: string, options: Options = {}) {
  const app = await make(page, unique(title), {
    ready: true,
    texts: { cv: CLEAN_CV, letter: CLEAN_CV },
    ...options,
  });
  await go(page, `applications/${app.id}`);
  return app;
}
const undo = (page: Page) =>
  slip(page).getByRole("button", { name: "Undo" }).click();

test("all six desk tabs fit in one row on a phone", async ({ page }) => {
  test.skip(!isPhone(page), "A wide desk has separate steps.");
  const app = await make(page, "Backend engineer", { ready: true });
  await go(page, `applications/${app.id}`);
  const tabs = page
    .getByRole("tablist", { name: "On this desk" })
    .getByRole("tab");
  await expect(tabs).toHaveCount(6);
  for (const width of [390, 360]) {
    await page.setViewportSize({ width, height: 844 });
    await settled(page);
    const boxes = await tabs.evaluateAll((items) =>
      items.map((item) => item.getBoundingClientRect().toJSON()),
    );
    expect(new Set(boxes.map((box) => box.y)).size).toBe(1);
    expect(boxes.every((box) => box.width >= 44 && box.height >= 44)).toBe(
      true,
    );
    await fitsViewport(page);
  }
});

test("a phone shows the papers summary and keeps the stamps one press away", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A wide desk keeps the stamps in sight.");
  const app = await make(page, "Senior backend engineer, grid data", {
    ready: true,
    deadline: localDay(12),
    url: "https://careers.example.org/jobs",
    texts: { cv: CLEAN_CV, letter: CLEAN_CV },
  });
  await go(page, `applications/${app.id}`);
  const card = sheet(page, "This application");
  const papers = card.getByText("Everything is here.");
  for (const [width, height] of [
    [390, 844],
    [360, 640],
  ]) {
    await page.setViewportSize({ width, height });
    await settled(page);
    await expect(papers).toBeVisible();
    await expect(card.getByRole("group", { name: "Stamp it" })).toHaveCount(0);
    const above =
      width === 390
        ? page.getByRole("heading", { name: "1. Take your papers" })
        : papers;
    const box = (await above.boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual(
      (await page.locator(".thumb").boundingBox())!.y,
    );
  }
  await card.getByText("Priority, ad and stamps").press("Enter");
  await expect(card.getByRole("group", { name: "Stamp it" })).toBeVisible();
  await expect(papers).toBeVisible();
});

test("the ready desk keeps both actions in sight and the papers beside the steps", async ({
  page,
}) => {
  const phone = isPhone(page);
  const app = await openReady(page, "In sight", {
    url: "https://careers.example.org/jobs",
    requirements: [{ kind: "other", text: "Bring a sample" }],
  });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    salary: "EUR 85,000 a year",
    questions: [{ id: "shift", label: "Preferred shift" }],
  });
  await page.reload();
  const tabs = page.getByRole("tab");
  const steps = sheet(page, "Send it in three steps");
  const site = page.getByRole("link", { name: "Open their site" });
  const stamp = page.getByRole("button", { name: STAMP, exact: true });
  await expect(tabs).toHaveText([
    ...(phone ? ["Steps"] : []),
    "Job ad",
    "CV",
    "Letter",
    "Notes",
    "Chai",
  ]);
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    phone ? "Steps" : "CV",
  );
  await expect(
    steps.getByText("EUR 85,000 a year", { exact: true }).first(),
  ).toBeVisible();
  await expect(site).toHaveAttribute(
    "href",
    "https://careers.example.org/jobs",
  );
  await expect(site).toHaveAttribute("target", "_blank");
  if (phone) {
    await expect(site).toHaveAccessibleDescription("2. Apply on their site");
    await expect(stamp).toHaveAccessibleDescription(
      "3. Come back and stamp it",
    );
  }
  for (const height of phone ? [844] : [900, 700]) {
    await page.setViewportSize({ width: phone ? 390 : 1440, height });
    await settled(page);
    for (const action of [site, stamp]) {
      await expect(action).toBeInViewport({ ratio: 1 });
      if (phone)
        await expect(page.locator(".thumb")).toContainText(
          await action.innerText(),
        );
    }
  }
  const last = phone ? site : steps.getByRole("button", { name: /^Write it/ });
  const sizes = phone
    ? [
        [390, 844],
        [320, 640],
      ]
    : [
        [700, 640],
        [768, 1024],
      ];
  for (const [width, height] of sizes) {
    await page.setViewportSize({ width, height });
    if (width === 320) await largeType(page);
    await page.evaluate(() => window.scrollTo(0, 0));
    await settled(page);
    if (phone) await page.getByRole("tab", { name: "Steps" }).focus();
    else await page.getByRole("main").focus();
    const bar = await page.locator(phone ? ".thumb" : ".ch-dock").boundingBox();
    for (let i = 0; i < 32; i++) {
      await page.keyboard.press("Tab");
      const done = await last.evaluate((el) => el === document.activeElement);
      if (done && phone) break;
      const focus = page.locator(":focus");
      const at = (await focus.boundingBox())!;
      expect(at.y).toBeGreaterThanOrEqual(0);
      expect(
        at.y + at.height,
        width + " " + (await focus.innerText()),
      ).toBeLessThanOrEqual(bar!.y);
      if (done) break;
    }
    await expect(last).toBeFocused();
  }
  await chooseSheet(page, "Job ad");
  await expect(sheet(page, "Job ad")).toContainText("Build reliable services");
  if (phone) await expect(stamp).toBeHidden();
  await chooseSheet(page, "Notes");
  await expect(page.getByRole("button", { name: "Add a note" })).toBeVisible();
  expect((await read(page, app.id)).stage).toBe("shortlisted");
});

test("a ready desk keeps the requirement and paper view across tabs, resize and poll", async ({
  page,
}) => {
  const app = await make(page, unique("Keep this"), {
    ready: true,
    requirements: [{ kind: "other", text: "A sample" }],
  });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  const box = page.getByRole("checkbox", { name: "A sample" });
  await box.click();
  await expect(box).toBeChecked();
  await expect
    .poll(async () => (await read(page, app.id)).requirements[0].resolved)
    .toBe(true);
  await page.getByRole("button", { name: "Add a requirement" }).click();
  const field = page.getByLabel("What else do they ask for?");
  await field.fill("Two references");
  await chooseSheet(page, "CV");
  await sheet(page, "CV")
    .getByRole("button", { name: "Text", exact: true })
    .click();
  await chooseSheet(page, "Letter");
  await page.setViewportSize({
    width: isPhone(page) ? 1440 : 390,
    height: 844,
  });
  await comeBack(page);
  await settled(page);
  await chooseSheet(page, "CV");
  await expect(page.getByRole("group", { name: "Text: CV" })).toBeVisible();
  await tab(page, "Steps");
  await expect(box).toBeChecked();
  await expect(field).toHaveValue("Two references");
  await field.press("Escape");
  await expect(
    page.getByRole("heading", { name: "What they ask for" }),
  ).toBeFocused();
});

test("retrying a ready paper returns to the tab and retrying the steps to the page", async ({
  page,
}) => {
  const app = await make(page, unique("Retry papers"), { ready: true });
  for (const beside of [true, false]) {
    await refuse(page, REVISION);
    await page.goto("about:blank");
    await go(page, `applications/${app.id}`);
    if (beside) await tab(page, "CV");
    const retry = sheet(
      page,
      beside ? "CV" : "Send it in three steps",
    ).getByRole("button", { name: "Try again" });
    await expect(retry).toBeVisible();
    await page.unroute(REVISION);
    await retry.click();
    await expect(retry).toHaveCount(0);
    await settled(page);
    await expect(
      beside
        ? page.getByRole("tab", { selected: true })
        : page.getByRole("main"),
    ).toBeFocused();
    await expect(
      beside
        ? sheet(page, "CV").getByRole("button", { name: "Text", exact: true })
        : page.getByRole("button", { name: "CV PDF" }),
    ).toBeEnabled();
  }
});

test("the ready desk returns focus to the selected tab when the letter goes away", async ({
  page,
}) => {
  const app = await make(page, unique("Letter replaced"), { ready: true });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "Letter");
  const letter = page.getByRole("tab", { name: "Letter" });
  await expect(letter).toBeFocused();
  const { items } = await call(page, `/documents?application_id=${app.id}`);
  await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "letter",
    previous_id: items.find((item: { kind: string }) => item.kind === "letter")
      .id,
    pdf: { name: "letter.pdf", size: 1 },
  });
  await comeBack(page);
  await expect(letter).toHaveCount(0);
  await expect(page.getByRole("tab", { selected: true })).toBeFocused();
});

test("a ready desk keeps focus when the CV being read is replaced", async ({
  page,
}) => {
  const app = await make(page, unique("New CV"));
  const first = await addCvVersion(page, app.id, syntheticPdf(CLEAN_CV));
  await goTimed(page, `applications/${app.id}`);
  await chooseSheet(page, "CV");
  const cv = sheet(page, "CV");
  await cv.getByRole("button", { name: "Text", exact: true }).press("Enter");
  await addCvVersion(page, app.id, syntheticPdf("Second CV"), first);
  await comeBack(page);
  await expect(cv).toContainText("version 2");
  await expect(page.getByRole("tab", { selected: true })).toBeFocused();
});

test("a ready desk keeps an open note when closed elsewhere", async ({
  page,
}) => {
  const app = await make(page, unique("Closing"), { ready: true });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "Notes");
  await page.getByRole("button", { name: "Add a note" }).click();
  const note = dialog(page).getByLabel("Your note");
  await note.fill("Still writing.");
  await elsewhere(page, app.id, { stage: "closed", outcome: "not_pursued" });
  await polled(page);
  await settled(page);
  await expect(note).toBeFocused();
  await expect(note).toHaveValue("Still writing.");
  await page.keyboard.press("Escape");
  await expect(page.locator(".sillrow strong")).toHaveText("Closed");
  await expect(page.getByRole("main")).toBeFocused();
});

test("a ready desk returns focus to the page when deleted elsewhere", async ({
  page,
}) => {
  const app = await make(page, unique("Deleted"), { ready: true });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "Notes");
  await page.getByRole("button", { name: "Add a note" }).focus();
  await page.route(`**/api/v1/applications/${app.id}`, (route) =>
    route.fulfill({ status: 404, json: {} }),
  );
  await polled(page);
  await expect(heading(page)).toHaveText("This application no longer exists");
  await expect(page.getByRole("main")).toBeFocused();
});

test("a ready desk keeps focus when the actions move", async ({ page }) => {
  await openReady(page, "Moving", { url: "https://careers.example.org/jobs" });
  const stamp = visible(page, STAMP);
  const site = page.getByRole("link", { name: "Open their site" });
  for (const action of [stamp, site]) {
    await action.focus();
    await page.setViewportSize({
      width: isPhone(page) ? 1440 : 390,
      height: 844,
    });
    await settled(page);
    await expect(action).toBeFocused();
  }
});

test("a ready desk stays put when the stamp from another desk arrives late", async ({
  page,
}) => {
  await emptyQueue(page);
  const first = await make(page, unique("Late"), {
    ready: true,
    deadline: "2000-01-01",
  });
  await make(page, unique("Next"), { ready: true, deadline: "2000-01-02" });
  const third = await make(page, unique("Chosen"), {
    ready: true,
    deadline: "2000-01-03",
    url: "https://careers.example.org/jobs",
  });
  await go(page, `applications/${first.id}`);
  await expect(page.getByText("1 of 3 ready to send")).toBeVisible();
  const wait = hold();
  await page.route(`**/api/v1/applications/${first.id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    const response = await route.fetch();
    await wait.held;
    await route.fulfill({ response });
  });
  await look(page);
  await page.keyboard.press("Shift+Enter");
  await expect
    .poll(async () => (await read(page, first.id)).stage)
    .toBe("applied");
  await go(page, `applications/${third.id}`);
  const site = page.getByRole("link", { name: "Open their site" });
  // Exercise both key presses without visiting the external address.
  await site.evaluate((a) =>
    a.addEventListener("click", (event) => event.preventDefault()),
  );
  await site.press("Enter");
  await site.press("Enter");
  wait.release();
  await expect(slip(page)).toContainText("Applied to");
  await settled(page);
  await expect(page).toHaveURL(new RegExp(`#applications/${third.id}$`));
  await expect(site).toBeFocused();
  expect(
    await page.evaluate(
      () => JSON.parse(localStorage.getItem("chai-opened-site") ?? "null")?.id,
    ),
  ).toBe(third.id);
  expect((await read(page, third.id)).stage).toBe("shortlisted");
});

test("a ready desk keeps a paper in reach offline and after a new PDF arrives", async ({
  page,
}) => {
  const app = await make(page, unique("Connected"));
  const first = await addCvVersion(page, app.id, syntheticPdf(CLEAN_CV));
  await goTimed(page, `applications/${app.id}`);
  const cv = page.getByRole("button", { name: "CV PDF" });
  await cv.focus();
  await stopAnswering(page);
  await expect(oldLine(page)).toBeVisible();
  await expect(cv).toBeFocused();
  await answersAgain(page);
  await expect(cv).toBeFocused();
  const latest = await addCvVersion(
    page,
    app.id,
    syntheticPdf("Second CV"),
    first,
  );
  const loaded = page.waitForResponse(`**/api/v1/documents/${latest}`);
  await comeBack(page);
  await loaded;
  await settled(page);
  await expect(cv).toBeEnabled();
  await expect(cv).toBeFocused();
});

test("a double click stamps one desk, not the next one too", async ({
  page,
}) => {
  await emptyQueue(page);
  const first = await openReady(page, "Pressed twice", {
    deadline: "2000-01-01",
  });
  const second = await makeCv(page, unique("Not yet"), CLEAN_CV, false);
  await page.reload();
  await expect(page.getByText("1 of 2 ready to send")).toBeVisible();
  await look(page);
  // The second press comes as soon as the next desk is drawn.
  await page.evaluate((words) => {
    const from = location.hash;
    const press = () => {
      const stamp = [...document.querySelectorAll("button")].find(
        (button) => button.textContent === words,
      );
      if (location.hash === from || !stamp)
        return void requestAnimationFrame(press);
      stamp.click();
      document.body.dataset.pressed = "twice";
    };
    press();
  }, STAMP);
  await visible(page, STAMP).click();
  await expect(page).toHaveURL(new RegExp(`#applications/${second.id}$`));
  await expect(page.locator("[data-pressed=twice]")).toBeAttached();
  await settled(page);
  expect((await read(page, first.id)).stage).toBe("applied");
  expect((await read(page, second.id)).stage).toBe("shortlisted");
  await expect(page.getByRole("tab", { name: "Letter" })).toHaveCount(0);
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    isPhone(page) ? "Steps" : "CV",
  );
  await expect(page.getByRole("main")).toBeFocused();
});

test("it was sent another day: a past day only, with Enter, and Undo", async ({
  page,
}) => {
  const app = await openReady(page, "Another day");
  await page.getByRole("button", { name: "I sent it another day" }).click();
  const asked = page.getByRole("dialog", { name: "Stamp: Applied" });
  const day = asked.getByRole("textbox", { name: "Sent on" });
  await day.fill(localDay(1));
  await day.blur();
  await expect(asked).toContainText("This day is still to come.");
  await expect(asked.getByRole("button", { name: "Stamp it" })).toBeDisabled();
  await day.fill("no day");
  await day.press("Enter");
  await expect(asked).toContainText("Chai cannot read this day.");
  expect((await read(page, app.id)).stage).toBe("shortlisted");
  await day.fill(localDay(-3));
  await day.press("Enter");
  await expect(asked).toHaveCount(0);
  await expect(slip(page)).toContainText("Applied to Example Labs.");
  const sent = await read(page, app.id);
  expect([sent.stage, sent.applied_at.slice(0, 10)]).toEqual([
    "applied",
    localDay(-3),
  ]);
  await undo(page);
  await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
  await expect(visible(page, STAMP)).toBeVisible();
  expect((await read(page, app.id)).applied_at).toBeNull();
});

test("the stamp Closed asks how it ended, and Undo opens it again", async ({
  page,
}) => {
  const app = await openReady(page, "Stopped");
  await showControls(page);
  const stamps = page.getByRole("group", { name: "Stamp it" });
  await expect(stamps.getByRole("button")).toHaveText([
    "Applied",
    "Interview",
    "Offer",
    "Closed",
  ]);
  await expect(stamps.getByRole("button", { name: "Offer" })).toBeDisabled();
  await stamps.getByRole("button", { name: "Closed" }).click();
  const asked = page.getByRole("dialog", { name: "Stamp: Closed" });
  // An answer can only come to something that was sent.
  await expect(asked.getByRole("radio", { name: /^No reply/ })).toBeDisabled();
  await expect(asked.getByRole("radio", { name: /^I stopped/ })).toBeChecked();
  await asked.getByLabel("Your reason").fill("Too far away.");
  await asked.getByRole("button", { name: "Close it" }).click();
  await expect(slip(page)).toContainText("Closed Example Labs.");
  const closed = await read(page, app.id);
  expect([closed.stage, closed.outcome]).toEqual(["closed", "not_pursued"]);
  await undo(page);
  await expect(visible(page, STAMP)).toBeVisible();
  const open = await read(page, app.id);
  expect([open.stage, open.outcome ?? null]).toEqual(["shortlisted", null]);
});

test("the building says how important it is, until the application is closed", async ({
  page,
}) => {
  const card = page.getByRole("region", { name: "This application" });
  const app = await make(page, unique("Important"));
  await go(page, `applications/${app.id}`);
  if (isPhone(page)) {
    await expect(
      page.getByRole("button", { name: "Set it: priority" }),
    ).toHaveCount(0);
    await showControls(page);
    await expect(card.getByRole("group", { name: "Stamp it" })).toBeVisible();
  }
  await expect(card.getByText("Priority: Not decided")).toBeVisible();
  await card.getByRole("button", { name: "Set it: priority" }).click();
  const plan = page.getByRole("dialog", { name: "Deadline and priority" });
  await plan.getByRole("combobox").selectOption("First");
  await plan.getByRole("button", { name: "Keep it" }).click();
  await expect(card.getByText("Priority: First")).toBeVisible();
  // The same line on every desk that is open.
  await showWriting(page, app.id, run(app.id));
  await go(page, `applications/${app.id}?look=writing`);
  if (isPhone(page)) {
    await expect(card.getByText("Priority: First")).toBeHidden();
    await page.getByRole("link", { name: "Back to your papers" }).click();
    await showControls(page);
  }
  await expect(card.getByText("Priority: First")).toBeVisible();
  await card.getByRole("button", { name: "Change: priority" }).click();
  await expect(plan.getByRole("combobox")).toHaveValue("1");
  await page.keyboard.press("Escape");
  const ready = await make(page, unique("Ready"), { ready: true });
  const sent = await make(page, unique("Sent"), { stage: "applied" });
  for (const address of [ready.id, `${ready.id}?look=cv`, sent.id]) {
    await go(page, `applications/${address}`);
    if (isPhone(page) && address.includes("look=cv"))
      await page
        .getByRole("link", { name: "Back to your papers" })
        .first()
        .click();
    await showControls(page);
    await card.getByRole("button", { name: "Set it: priority" }).click();
    await expect(plan).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(plan).toHaveCount(0);
  }
  const closed = (await call(page, "/applications?stage=closed&limit=1"))
    .items[0];
  await go(page, `applications/${closed.id}`);
  await showControls(page);
  await expect(card.getByText("Stamp it")).toBeVisible();
  await expect(card.getByText("Priority:")).toHaveCount(0);
});

test("deadline, priority, papers and status are put right on the desk", async ({
  page,
}) => {
  const app = await openReady(page, "Put right", { deadline: localDay(20) });
  await more(page, "Deadline and priority");
  const plan = page.getByRole("dialog", { name: "Deadline and priority" });
  await plan.getByRole("combobox").selectOption("High");
  await plan.getByRole("button", { name: "No deadline" }).click();
  await plan.getByRole("button", { name: "Keep it" }).click();
  await expect(page.getByText("The ad names no last day")).toBeVisible();
  let now = await read(page, app.id);
  expect([now.deadline, now.priority]).toEqual([null, 2]);
  await undo(page);
  await expect
    .poll(async () => (await read(page, app.id)).deadline)
    .toBe(localDay(20));

  await more(page, "Which papers they want");
  const papers = page.getByRole("dialog", { name: /^Which papers/ });
  await papers.getByRole("checkbox", { name: "A letter" }).check();
  await papers.getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept the papers for Example Labs.");
  now = await read(page, app.id);
  expect(now.required_documents).toEqual(["cv", "letter"]);

  await more(page, "Fix the status");
  const status = page.getByRole("dialog", { name: "Fix the status" });
  await status.getByRole("radio", { name: /^Interview/ }).check();
  await status.getByRole("button", { name: "Change it" }).click();
  await expect(slip(page)).toContainText("Example Labs is now Interview.");
  await expect(page.getByText("They want to talk.")).toBeVisible();
  await undo(page);
  await expect(visible(page, STAMP)).toBeVisible();
  expect((await read(page, app.id)).stage).toBe("shortlisted");
});

test("a ready application is deleted for good; the job stays", async ({
  page,
}) => {
  const app = await openReady(page, "Delete the ready one");
  await more(page, "Delete for good");
  const asked = page.getByRole("dialog", { name: "Delete for good" });
  await expect(asked).toContainText("2 versions of its papers");
  await expect(asked).toContainText("The ad, in Jobs");
  await asked.getByRole("button", { name: "Delete for good" }).click();
  await expect(slip(page)).toContainText("Deleted Example Labs.");
  await expect(page).toHaveURL(/#applications$/);
  expect((await call(page, `/jobs/${app.job.id}`)).id).toBe(app.job.id);

  await page.goto(`/#applications/${app.id}`);
  await page.reload();
  await expect(heading(page)).toHaveText("This application no longer exists");
  await expect(page.getByRole("link", { name: "Go to Street" })).toBeVisible();
});

/** What they ask for: the words, whether it must be done, whether it is. */
const asksOf = async (page: Page, id: string) =>
  (await read(page, id)).requirements.map(
    (item: { text: string; blocking: boolean; resolved: boolean }) => [
      item.text,
      item.blocking,
      item.resolved,
    ],
  );

test("an open request comes before the sending steps and does not block the stamp", async ({
  page,
}) => {
  await openReady(page, "Start date", {
    requirements: [{ kind: "other", text: "Your earliest start date" }],
    deadline: localDay(1),
  });
  const card = sheet(page, "This application");
  await expect(card).toContainText(/due tomorrow/i);
  await card.getByRole("button", { name: "Check what they ask for" }).click();
  const request = page.getByRole("checkbox", {
    name: "Your earliest start date",
  });
  await expect(request).toBeInViewport();
  const first = page.getByRole("heading", { name: "1. Take your papers" });
  expect((await request.boundingBox())!.y).toBeLessThan(
    (await first.boundingBox())!.y,
  );
  await expect(page.getByRole("button", { name: STAMP })).toBeEnabled();
  await request.click();
  await expect(request).toBeChecked();
  await expect(card).toContainText("Next: send it today");
});

test("what they ask for and the answers to their form lie at the steps", async ({
  page,
}) => {
  const app = await openReady(page, "Asked for", {
    requirements: [{ kind: "other", text: "Two references" }],
  });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    questions: [
      { id: "constructor", label: "Preferred shift", required: true },
      { id: "years", label: "Years of experience", type: "number" },
      { id: "weekends", label: "Weekend availability", type: "boolean" },
    ],
    answers: { years: 0, weekends: false },
  });
  await page.reload();
  const rows = page
    .getByRole("region", { name: "Questions on their form" })
    .getByRole("listitem");
  await expect(rows.nth(0)).toContainText("No answer yet, and they need one");
  await expect(rows.nth(0).getByRole("button", { name: /^Copy/ })).toHaveCount(
    0,
  );
  await expect(rows.nth(1)).toContainText("0");
  await expect(rows.nth(2)).toContainText("No");
  await expect(
    rows.nth(2).getByRole("button", {
      name: "Copy the answer to Weekend availability",
    }),
  ).toBeVisible();

  const asked = page.getByRole("region", { name: "What they ask for" });
  await expect(
    page.getByText("1 of the things they ask for is still open."),
  ).toBeVisible();
  await asked.getByRole("button", { name: "Add a requirement" }).click();
  await asked.getByLabel("What else do they ask for?").fill("A work sample");
  await page.keyboard.press("Enter");
  await expect(asked.getByRole("checkbox")).toHaveCount(2);
  await asked.getByRole("checkbox", { name: /A work sample/ }).click();
  await asked.getByRole("button", { name: "Take out: Two references" }).click();
  await expect(slip(page)).toContainText("Took out Two references.");
  expect(await asksOf(page, app.id)).toEqual([["A work sample", false, true]]);
  // The list goes with its last one, and the focus does not go with it.
  await asked.getByRole("button", { name: "Take out: A work sample" }).click();
  await expect(asked).toHaveCount(0);
  await expect(page.locator("#content")).toBeFocused();
  await fitsViewport(page);
});

/** Add a finished CV as if it came from another window. */
async function addCvVersion(
  page: Page,
  applicationId: string,
  data: Buffer,
  previous_id?: string,
) {
  const document = await call(page, "/documents", "POST", {
    application_id: applicationId,
    kind: "cv",
    pdf: { name: "cv.pdf", size: data.length },
    previous_id,
  });
  await upload(page, "document", document.id, "cv.pdf", data);
  return document.id;
}

test("a wide iPad opens the whole CV in its own viewer", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.addInitScript(() => {
    Object.defineProperties(navigator, {
      platform: { value: "MacIntel" },
      maxTouchPoints: { value: 5 },
      pdfViewerEnabled: { value: true },
    });
  });
  const app = await make(page, unique("Whole CV"));
  const id = await addCvVersion(
    page,
    app.id,
    syntheticPdf("Alex Example", "Training"),
  );
  const { files } = await call(page, `/documents/${id}`);
  await page.goto("/");
  await go(page, `applications/${app.id}`);
  const cv = sheet(page, "CV");
  const name = "Show it large: CV, version 1";
  const link = cv.getByRole("link", { name });
  await expect(link).toBeVisible();
  await expect(link).toHaveAttribute("href", files[0].url);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(
    cv.getByRole("button", { name, includeHidden: true }),
  ).toHaveCount(0);
  await expect(
    cv.getByRole("button", { name: /Show page|Next page|Page before/ }),
  ).toHaveCount(0);
  await expect(cv.getByText(/^Page \d+ of/)).toHaveCount(0);
});

test("the small CV preview turns pages and starts each version on page one", async ({
  page,
}) => {
  const app = await make(page, unique("Turn the page"));
  const first = await addCvVersion(
    page,
    app.id,
    syntheticPdf("Alex Example", "Training"),
  );
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await tab(page, "CV");
  const cv = sheet(page, "CV");
  const count = cv.getByRole("status");
  const turn = cv.getByRole("button", { name: /Show page/ });
  await expect(count).toHaveText("Page 1 of 2");
  await expect(turn).toHaveText("Show page 2");
  await turn.press("Enter");
  await expect(count).toHaveText("Page 2 of 2");
  await expect(turn).toHaveText("Show page 1");
  await expect(cv.locator("object")).toHaveAttribute("data", /&page=2$/);
  await comeBack(page);
  await settled(page);
  await expect(turn).toBeFocused();
  await expect(count).toHaveText("Page 2 of 2");
  await turn.click();
  await expect(cv.locator("object")).toHaveAttribute("data", /&page=1$/);
  await turn.click();
  await addCvVersion(
    page,
    app.id,
    syntheticPdf("Alex Example", "Training", "Languages"),
    first,
  );
  await comeBack(page);
  await expect(count).toHaveText("Page 1 of 3");
  const before = cv.getByRole("button", { name: "Page before" });
  const next = cv.getByRole("button", { name: "Next page" });
  await expect(before).toBeDisabled();
  await next.click();
  await next.press("Enter");
  await expect(count).toHaveText("Page 3 of 3");
  await expect(next).toBeFocused();
  await expect(next).toBeDisabled();
  await before.click();
  await expect(count).toHaveText("Page 2 of 3");
  await fitsViewport(page);
});

test("the papers of a ready application: text, software text and a large PDF", async ({
  page,
}) => {
  const app = await openReady(page, "Papers", {
    texts: {
      cv: `${CLEAN_CV} ${"plain words ".repeat(2000)}`,
      letter: CLEAN_CV,
    },
  });
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "CV PDF" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^(\w+_)?Example_Labs_CV\.pdf$/);
  await tab(page, "CV");
  const cv = sheet(page, "CV");
  const views = cv.getByRole("group", { name: "Show the CV as" });
  await expect(views.getByRole("button")).toHaveText([
    "PDF",
    "Text",
    "As software reads it",
  ]);
  await views.getByRole("button", { name: "As software reads it" }).click();
  const text = cv.getByRole("group", { name: "As software reads it: CV" });
  await expect(text).toContainText("Only the first part is shown.");
  await expect(text).toContainText("alex@example.test");
  await fitsViewport(page);
  await views.getByRole("button", { name: "PDF" }).click();
  await expect(cv.getByText(/^Page \d+ of/)).toHaveCount(0);
  const words = "Show it large: CV, version 1";
  if (isPhone(page)) {
    // A page of its own, where the phone's own zoom works.
    const link = cv.getByRole("link", { name: words });
    await expect(link).toHaveAttribute("target", "_blank");
    await expect(link).toHaveAttribute("href", /\/api\/v1\/files\//);
    return;
  }
  // By keyboard, and with a press anywhere on the page of the paper.
  const large = page.getByRole("dialog", { name: "CV, version 1" });
  await cv.getByRole("button", { name: words }).press("Enter");
  await expect(large).toBeVisible();
  // The page keeps its shape: no edge beside or below it.
  const box = (await large.locator(".desk-page").boundingBox())!;
  expect(box.height / box.width).toBeCloseTo(297 / 210, 2);
  await page.keyboard.press("Escape");
  await expect(cv.getByRole("button", { name: words })).toBeFocused();
  // The press area of the button lies over the page and takes the press.
  await cv
    .locator(".desk-page")
    .click({ position: { x: 40, y: 60 }, force: true });
  await expect(large).toBeVisible();
  await page.keyboard.press("Escape");
});

test("the keys and the menu go from desk to desk, also after a PDF is drawn", async ({
  page,
}) => {
  await emptyQueue(page);
  const first = await openReady(page, "First desk", { deadline: "2000-01-01" });
  const second = await make(page, unique("Second desk"), { ready: true });
  await page.reload();
  await expect(page.getByText("1 of 2 ready to send")).toBeVisible();
  // The viewer of a PDF takes the focus once it has drawn; the keys stay here.
  await settled(page);
  await look(page);
  await page.keyboard.press("]");
  await expect(page).toHaveURL(new RegExp(`#applications/${second.id}$`));
  await settled(page);
  await look(page);
  await page.keyboard.press("[");
  await expect(page).toHaveURL(new RegExp(`#applications/${first.id}$`));
  await page.getByRole("button", { name: "Change application" }).click();
  await page.getByRole("menuitem", { name: "See the whole list" }).click();
  await expect(page).toHaveURL(/#applications/);
});

test("a stamp without an answer from chai says that it is not certain", async ({
  page,
}) => {
  const app = await openReady(page, "Offline");
  await page.route(/\/api\/v1\/applications\/[^/?]+$/, (route) =>
    route.request().method() === "PATCH" ? route.abort() : route.continue(),
  );
  await look(page);
  await visible(page, STAMP).click();
  await expect(page.getByRole("alert")).toContainText("Chai did not answer");
  await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
  await expect(visible(page, STAMP)).toBeEnabled();
});

/** When the person followed the link, without visiting an external site. */
const siteOpened = (page: Page, id: string, minutes: number) =>
  page.evaluate(
    ({ id, minutes }) =>
      localStorage.setItem(
        "chai-opened-site",
        JSON.stringify({ id, at: Date.now() - minutes * 60_000 }),
      ),
    { id, minutes },
  );

/** Return after enough time for the desk to ask about sending. */
async function backToQuestion(page: Page, id: string) {
  await siteOpened(page, id, 12);
  await go(page, `applications/${id}`);
  await expect(dialog(page)).toContainText("Did you send it?");
}

/** Return to the tab when the read is stale but the poll is not due yet. */
async function returnToDesk(page: Page, id: string) {
  await page.clock.fastForward(11000);
  const read = page.waitForResponse(`**/api/v1/applications/${id}`);
  await page.evaluate(() =>
    document.dispatchEvent(new Event("visibilitychange", { bubbles: true })),
  );
  await read;
  await settled(page);
}

for (const when of [
  "after a poll",
  "on return",
  "before a poll",
  "already applied",
]) {
  test(`the return question leaves a remote decision alone ${when}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Decided"), { ready: true });
    await page.clock.install();
    await backToQuestion(page, app.id);
    const decision =
      when === "already applied"
        ? {
            stage: "applied",
            applied_at: new Date(Date.now() - 86400000).toISOString(),
          }
        : {
            stage: "closed",
            outcome: "not_pursued",
            closing_note: "Too far away.",
          };
    const saved = await elsewhere(page, app.id, decision);
    const writes: number[] = [];
    await page.route(`**/api/v1/applications/${app.id}`, (route) => {
      const request = route.request();
      if (request.method() === "PATCH")
        writes.push(request.postDataJSON().expected_version);
      return route.continue();
    });
    if (when === "before a poll") {
      await dialog(page)
        .getByRole("button", { name: "Yes, today" })
        .press("Enter");
      await expect(slip(page)).toContainText("changed somewhere else");
    } else if (when === "on return") await returnToDesk(page, app.id);
    else await polled(page);
    await expect(dialog(page)).toHaveCount(0);
    await expect(visible(page, STAMP)).toHaveCount(0);
    expect(writes).toEqual(when === "before a poll" ? [app.version] : []);
    expect(await read(page, app.id)).toMatchObject({
      stage: saved.stage,
      outcome: saved.outcome,
      closing_note: saved.closing_note,
      applied_at: saved.applied_at,
      version: saved.version,
    });
  });
}

for (const when of ["after a poll", "on return"]) {
  test(`an open note cannot bring back the return question after a close ${when}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Decided"), { ready: true });
    await goTimed(page, `applications/${app.id}`);
    await chooseSheet(page, "Notes");
    await page.getByRole("button", { name: "Add a note" }).click();
    const note = dialog(page).getByLabel("Your note");
    await note.fill("Still writing.");
    const saved = await elsewhere(page, app.id, {
      stage: "closed",
      outcome: "not_pursued",
      closing_note: "Too far.",
    });
    if (when === "after a poll") await polled(page);
    await siteOpened(page, app.id, 12);
    await returnToDesk(page, app.id);
    await expect(page.getByText("Did you send it?")).toHaveCount(0);
    await expect(note).toBeFocused();
    await expect(note).toHaveValue("Still writing.");
    await expect(dialog(page)).toContainText("changed somewhere else");
    if (!isPhone(page))
      await expect(page.locator("#desk-applied")).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(page.locator(".sillrow strong")).toHaveText("Closed");
    expect(await read(page, app.id)).toMatchObject({
      version: saved.version,
      stage: "closed",
      closing_note: "Too far.",
    });
  });
}

for (const how of ["question", "button", "key"]) {
  test(`a stamp by ${how} uses the version seen before another change`, async ({
    page,
  }) => {
    const app = await make(page, unique("Changed"), { ready: true });
    await page.clock.install();
    if (how === "question") await backToQuestion(page, app.id);
    else await go(page, `applications/${app.id}`);
    await elsewhere(page, app.id, { priority: 1 });
    await polled(page);
    await settled(page);
    if (how === "question")
      await dialog(page).getByRole("button", { name: "Yes, today" }).click();
    else if (how === "button") await visible(page, STAMP).click();
    else await page.keyboard.press("Shift+Enter");
    await expect(page.getByRole("alert")).toContainText(
      "changed somewhere else",
    );
    expect((await read(page, app.id)).stage).toBe("shortlisted");
    await visible(page, STAMP).click();
    await expect(slip(page)).toContainText("Applied to");
  });
}

test("a stamp cannot use the version of a close it could not read", async ({
  page,
}) => {
  const app = await openReady(page, "Unseen close");
  await look(page);
  const saved = await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  const url = `**/api/v1/applications/${app.id}`;
  await page.route(url, (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ status: 403, json: {} })
      : route.continue(),
  );
  await visible(page, STAMP).click();
  await expect(slip(page)).toContainText("changed somewhere else");
  await page.unroute(url);
  await page.keyboard.press("Shift+Enter");
  await expect(slip(page)).toContainText("so it was not stamped");
  await expect(slip(page)).not.toContainText("Close this sheet");
  await expect(page.getByText("Too far away.").first()).toBeVisible();
  expect((await read(page, app.id)).version).toBe(saved.version);
});

for (const form of ["dated stamp", "closing note", "status"]) {
  test(`a ready ${form} survives a remote close without replacing it on retry`, async ({
    page,
  }) => {
    const app = await make(page, unique("A past day"), { ready: true });
    await goTimed(page, `applications/${app.id}`);
    const editor = dialog(page);
    const day = editor.getByRole("textbox", { name: "Sent on" });
    const reason = editor.getByLabel("Your reason");
    const interview = editor.getByRole("radio", { name: /^Interview/ });
    if (form === "dated stamp") {
      await page.getByRole("button", { name: "I sent it another day" }).click();
      await day.fill(localDay(-3));
      await day.blur();
    } else if (form === "closing note") {
      await showControls(page);
      await page
        .getByRole("group", { name: "Stamp it" })
        .getByRole("button", { name: "Closed" })
        .click();
      await reason.fill("Another job.");
    } else {
      await more(page, "Fix the status");
      await interview.check();
    }
    const typed = form === "dated stamp" ? await day.inputValue() : "";
    const closed = await elsewhere(page, app.id, {
      stage: "closed",
      outcome: "not_pursued",
      closing_note: "Too far away.",
    });
    await polled(page);
    await settled(page);
    const submit = editor.getByRole("button", {
      name: /^(Stamp it|Close it|Change it)$/,
    });
    await submit.click();
    await expect(submit).toBeDisabled();
    await expect(editor.getByRole("button", { name: "Back" })).toBeFocused();
    await editor.locator("form").dispatchEvent("submit");
    await settled(page);
    expect((await read(page, app.id)).version).toBe(closed.version);
    await expect(editor.getByRole("alert")).toContainText(
      "changed somewhere else",
    );
    if (form === "dated stamp") await expect(day).toHaveValue(typed);
    if (form === "closing note") {
      await expect(reason).toHaveValue("Another job.");
      await expect(editor.getByRole("alert")).toContainText(
        "Copy what you need",
      );
    }
    if (form === "status") await expect(interview).toBeChecked();
  });
}

/** Keep a priority or an answer, but let no read of the application succeed after it. */
async function keepUnread(page: Page, id: string, what: "priority" | "answer") {
  const url = `**/api/v1/applications/${id}`;
  let saving = false;
  await page.route(url, (route) => {
    if (route.request().method() === "PATCH") saving = true;
    else if (saving) return route.fulfill({ status: 403, json: {} });
    return route.continue();
  });
  if (what === "answer") {
    await page.getByRole("button", { name: "Write it" }).click();
    await dialog(page).getByLabel("Preferred shift").fill("Mornings");
  } else {
    await showControls(page);
    await page.getByRole("button", { name: "Set it: priority" }).click();
    await dialog(page).getByRole("combobox").selectOption("High");
  }
  await dialog(page)
    .getByRole("button", { name: "Keep it", exact: true })
    .click();
  await expect(slip(page)).toContainText(
    what === "answer" ? "Kept your answer" : "Kept the priority",
  );
  return () => page.unroute(url);
}

for (const [how, what] of [
  ["key", "priority"],
  ["key", "answer"],
  ["dated stamp", "priority"],
  ["question", "priority"],
] as const) {
  test(`a stamp by ${how} and its Undo keep the ${what} saved before a refresh that failed`, async ({
    page,
  }) => {
    const app = await make(page, unique("Refresh"), { ready: true });
    await elsewhere(page, app.id, {
      questions: [{ id: "shift", label: "Preferred shift" }],
    });
    await go(page, `applications/${app.id}`);
    const readAgain = await keepUnread(page, app.id, what);
    await readAgain();
    const kept =
      what === "answer" ? { answers: { shift: "Mornings" } } : { priority: 2 };
    const methods: string[] = [];
    await page.route(`**/api/v1/applications/${app.id}`, (route) => {
      methods.push(route.request().method());
      return route.continue();
    });
    await look(page);
    if (how === "dated stamp") {
      await page.getByRole("button", { name: "I sent it another day" }).click();
      await dialog(page).getByRole("button", { name: "Stamp it" }).click();
    } else if (how === "question") {
      await siteOpened(page, app.id, 12);
      await page.evaluate(() =>
        document.dispatchEvent(new Event("visibilitychange")),
      );
      await dialog(page).getByRole("button", { name: "Yes, today" }).click();
    } else await page.keyboard.press("Shift+Enter");
    await expect(slip(page)).toContainText("Applied to");
    expect(methods.slice(0, 2)).toEqual(["GET", "PATCH"]);
    expect(await read(page, app.id)).toMatchObject({
      stage: "applied",
      ...kept,
    });
    await undo(page);
    // The next ready application has the same stamp while Undo is still saving.
    await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
    await expect(visible(page, STAMP)).toBeVisible();
    expect(await read(page, app.id)).toMatchObject({
      stage: "shortlisted",
      applied_at: null,
      ...kept,
    });
  });
}

test("a second stamp on unfinished papers cannot reopen a closed application", async ({
  page,
}) => {
  const app = await make(page, unique("Closed elsewhere"));
  await go(page, `applications/${app.id}?look=papers`);
  await showControls(page);
  await page
    .getByRole("group", { name: "Stamp it" })
    .getByRole("button", { name: "Applied" })
    .click();
  const stamp = dialog(page).getByRole("button", { name: "Stamp it" });
  await expect(stamp).toBeVisible();
  const closed = await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  await stamp.click();
  await expect(stamp).toBeDisabled();
  await dialog(page).locator("form").dispatchEvent("submit");
  await settled(page);
  expect(await read(page, app.id)).toMatchObject({
    version: closed.version,
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
});

for (const desk of ["papers", "cv"]) {
  test(`Undo of a stamp beside the ${desk} keeps the priority saved before a refresh that failed`, async ({
    page,
  }) => {
    test.skip(
      isPhone(page) && desk === "cv",
      "A phone has no stamps beside a paper.",
    );
    const app = await make(page, unique("Refresh"), { ready: desk === "cv" });
    await goTimed(page, `applications/${app.id}?look=${desk}`);
    const readAgain = await keepUnread(page, app.id, "priority");
    const applied = page
      .getByRole("group", { name: "Stamp it" })
      .getByRole("button", { name: "Applied" });
    await applied.click();
    const stamp = dialog(page).getByRole("button", { name: "Stamp it" });
    await stamp.click();
    await expect(dialog(page).getByRole("alert")).toContainText(
      "changed somewhere else",
    );
    await expect(stamp).toBeDisabled();
    await readAgain();
    await dialog(page).getByRole("button", { name: "Back" }).click();
    await polled(page);
    await expect(
      page.getByRole("button", { name: "Change: priority" }).first(),
    ).toBeVisible();
    await applied.click();
    await stamp.click();
    await expect(slip(page)).toContainText("Applied to");
    await undo(page);
    await expect
      .poll(async () => (await read(page, app.id)).stage)
      .toBe("shortlisted");
    expect((await read(page, app.id)).priority).toBe(2);
  });
}

for (const form of ["Closed", "Fix the status"]) {
  test(`${form} on a ready desk knows the priority saved before a refresh that failed`, async ({
    page,
  }) => {
    const app = await openReady(page, "Refresh");
    const readAgain = await keepUnread(page, app.id, "priority");
    await readAgain();
    if (form === "Closed")
      await page
        .getByRole("group", { name: "Stamp it" })
        .getByRole("button", { name: "Closed" })
        .click();
    else {
      await more(page, form);
      await dialog(page)
        .getByRole("radio", { name: /^Interview/ })
        .check();
    }
    await dialog(page)
      .getByRole("button", { name: /^(Close it|Change it)$/ })
      .click();
    await expect(dialog(page)).toHaveCount(0);
    await undo(page);
    await expect(visible(page, STAMP)).toBeVisible();
    expect(await read(page, app.id)).toMatchObject({
      stage: "shortlisted",
      priority: 2,
    });
  });
}

test("a close elsewhere after a refresh that failed is shown behind the sheet", async ({
  page,
}) => {
  const app = await openReady(page, "Refresh");
  const readAgain = await keepUnread(page, app.id, "priority");
  await readAgain();
  const closed = await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  await page
    .getByRole("group", { name: "Stamp it" })
    .getByRole("button", { name: "Closed" })
    .click();
  await dialog(page).getByRole("button", { name: "Close it" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Close this sheet to see what changed.",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByText("Too far away.").first()).toBeVisible();
  expect((await read(page, app.id)).version).toBe(closed.version);
});

test("a stamp follows a priority saved here without a false conflict", async ({
  page,
}) => {
  await openReady(page, "Own edit");
  await more(page, "Deadline and priority");
  await dialog(page).getByRole("combobox").selectOption("High");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept the priority");
  await look(page);
  await visible(page, STAMP).click();
  await expect(slip(page)).toContainText("Applied to");
});

test("back from their site the desk asks once whether it was sent", async ({
  page,
}) => {
  const app = await openReady(page, "Asked once");
  // Who is back at once has only looked.
  await siteOpened(page, app.id, 0);
  await page.reload();
  await settled(page);
  await expect(page.getByText("Did you send it?")).toHaveCount(0);
  await siteOpened(page, app.id, 12);
  await page.reload();
  await expect(dialog(page)).toContainText(
    "You opened their site 12 minutes ago. Chai cannot see what happened there.",
  );
  await expect(
    dialog(page).getByRole("button", { name: "Yes, today" }),
  ).toBeFocused();
  await dialog(page).getByRole("button", { name: "Not yet" }).click();
  expect((await read(page, app.id)).stage).toBe("shortlisted");
  await page.reload();
  await settled(page);
  await expect(page.getByText("Did you send it?")).toHaveCount(0);
  await siteOpened(page, app.id, 12);
  await page.reload();
  // A stamp that does not arrive is said, and the question stays.
  await page.route(/\/api\/v1\/applications\/[^/?]+$/, (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({ status: 503, json: {} })
      : route.fallback(),
  );
  await dialog(page).getByRole("button", { name: "Yes, today" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Chai did not answer.",
  );
  await page.unroute(/\/api\/v1\/applications\/[^/?]+$/);
  await dialog(page).getByRole("button", { name: "Try again" }).click();
  await expect
    .poll(async () => (await read(page, app.id)).stage)
    .toBe("applied");
});

test("the link to the ad leads to that question only from a desk that is ready", async ({
  page,
}) => {
  const url = `https://good.example.test/sent/${Date.now()}`;
  const app = await make(page, unique("Sent there"), { ready: true, url });
  const unfinished = await make(page, unique("Only read there"), {
    url: `${url}/2`,
  });
  const ad = page.getByRole("link", {
    name: "Open the ad on good.example.test",
  });
  const opened = () =>
    page.evaluate(() => localStorage.getItem("chai-opened-site"));
  /** Follow the link without leaving for the site. */
  const follow = async () => {
    await showControls(page);
    await ad.evaluate((link) => {
      link.addEventListener("click", (event) => event.preventDefault());
      (link as HTMLElement).click();
    });
  };
  await go(page, `applications/${unfinished.id}`);
  await follow();
  expect(await opened()).toBeNull();
  // Also while they look at a paper once more, or make a new one.
  for (const look of ["?look=cv", "?look=writing", ""]) {
    await go(page, `applications/${app.id}${look}`);
    if (isPhone(page) && look)
      await page
        .getByRole("link", { name: "Back to your papers" })
        .first()
        .click();
    await page.evaluate(() => localStorage.removeItem("chai-opened-site"));
    await follow();
    expect(await opened()).toContain(app.id);
  }
  await page.evaluate(
    (kept) =>
      localStorage.setItem(
        "chai-opened-site",
        JSON.stringify({ ...kept, at: kept.at - 12 * 60_000 }),
      ),
    JSON.parse((await opened())!),
  );
  await page.reload();
  await expect(dialog(page)).toContainText("Did you send it?");
  // It is a question: nothing is stamped before the answer.
  expect((await read(page, app.id)).stage).toBe("shortlisted");

  // Stamped beside a paper, there is nothing left to ask.
  await go(page, `applications/${app.id}?look=cv`);
  await expect(dialog(page)).toHaveCount(0);
  if (isPhone(page))
    await page
      .getByRole("link", { name: "Back to your papers" })
      .first()
      .click();
  await follow();
  expect(await opened()).toContain(app.id);
  if (isPhone(page)) {
    await look(page);
    await visible(page, STAMP).click();
  } else {
    await visible(page, "Applied").click();
    await dialog(page).getByRole("button", { name: "Stamp it" }).click();
  }
  await expect
    .poll(async () => (await read(page, app.id)).stage)
    .toBe("applied");
  await expect.poll(opened).toBeNull();
});

test("a double click accepts the offer once and Enter can open it again", async ({
  page,
}) => {
  const app = await make(page, unique("One decision"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await go(page, `applications/${app.id}`);
  let writes = 0;
  page.on("request", (request) => {
    if (
      request.method() === "PATCH" &&
      request.url().endsWith(`/applications/${app.id}`)
    )
      writes++;
  });
  await page.getByRole("button", { name: "I accept it" }).dblclick();
  const reopen = page.getByRole("button", { name: "Open it again" });
  await expect(reopen).toBeVisible();
  expect(writes).toBe(1);
  await reopen.press("Enter");
  await expect(slip(page)).toContainText("open again");
});

test("a second press at the same spot cannot take back an acceptance", async ({
  page,
}) => {
  const app = await make(page, unique("One press"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await goTimed(page, `applications/${app.id}`);
  await polled(page);
  // The write may take longer than a double click. Press again as the button appears.
  await page.route(
    `**/applications/${app.id}`,
    async (route) => {
      if (route.request().method() === "PATCH")
        await page.clock.fastForward(800);
      await route.continue();
    },
    { times: 1 },
  );
  await page.getByRole("button", { name: "I accept it" }).evaluate((accept) => {
    const { x, y } = accept.getBoundingClientRect();
    const click = (button: Element) =>
      button.dispatchEvent(
        new MouseEvent("click", {
          bubbles: true,
          cancelable: true,
          clientX: x + 8,
          clientY: y + 8,
          detail: 1,
        }),
      );
    const observer = new MutationObserver(() => {
      const reopen = [...document.querySelectorAll("button")].find(
        (button) => button.textContent === "Open it again",
      );
      if (!reopen) return;
      observer.disconnect();
      click(reopen);
      click(reopen);
    });
    observer.observe(document.body, { childList: true, subtree: true });
    click(accept);
  });
  const reopen = page.getByRole("button", { name: "Open it again" });
  await expect(reopen).toBeVisible();
  await settled(page);
  await expect(slip(page)).toContainText("You took the job");
  expect((await read(page, app.id)).outcome).toBe("accepted");
  await polled(page);
  await reopen.click();
  await expect(slip(page)).toContainText("open again");
});

for (const change of [
  "sent",
  "closed",
  "another CV",
  "CV during selection",
  "a poll",
]) {
  test(`copying a CV stops when the destination changed: ${change}`, async ({
    page,
  }) => {
    const app = await makeCv(page, unique("Old job"), CLEAN_CV);
    const other = await make(page, unique("Chosen"));
    await elsewhere(page, app.id, { stage: "closed", outcome: "not_pursued" });
    await goTimed(page, `applications/${app.id}`);
    await polled(page);
    await page
      .getByRole("button", { name: "Use this CV for another job" })
      .click();
    if (change === "CV during selection") {
      await page.route(
        `**/documents?*application_id=${other.id}*`,
        async (route) => {
          await addCvVersion(
            page,
            other.id,
            syntheticPdf("New while choosing"),
          );
          await route.continue();
        },
        { times: 1 },
      );
    }
    await dialog(page)
      .getByRole("radio", { name: new RegExp(other.job.title) })
      .check();
    const copy = dialog(page).getByRole("button", { name: "Put it there" });
    await expect(copy).toBeEnabled();
    if (change === "a poll") {
      await elsewhere(page, other.id, { priority: 1 });
      await polled(page);
      await expect(copy).toBeDisabled();
      await expect(dialog(page)).toContainText("changed somewhere else");
      return;
    }
    if (change === "another CV")
      await addCvVersion(page, other.id, syntheticPdf("A different paper"));
    else if (change !== "CV during selection")
      await elsewhere(
        page,
        other.id,
        change === "sent"
          ? { stage: "applied" }
          : { stage: "closed", outcome: "not_pursued" },
      );
    const writes: string[] = [];
    page.on("request", (request) => {
      if (request.method() === "POST" && request.url().endsWith("/documents"))
        writes.push(request.url());
    });
    await copy.click();
    await expect(dialog(page).getByRole("alert")).toContainText(
      /changed|no longer/,
    );
    expect(writes).toEqual([]);
    expect(
      (await call(page, `/documents?application_id=${other.id}`)).items,
    ).toHaveLength(change.includes("CV") ? 1 : 0);
  });
}

test("copying into an empty revision checks the destination after reserving the upload", async ({
  page,
}) => {
  const app = await makeCv(page, unique("To copy"), CLEAN_CV);
  await elsewhere(page, app.id, { stage: "closed", outcome: "not_pursued" });
  const other = await make(page, unique("Waiting"));
  const empty = await call(page, "/documents", "POST", {
    application_id: other.id,
    kind: "cv",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await goTimed(page, `applications/${app.id}`);
  await page
    .getByRole("button", { name: "Use this CV for another job" })
    .click();
  await dialog(page)
    .getByRole("radio", { name: new RegExp(other.job.title) })
    .check();
  await page.route(
    "**/api/v1/files/uploads",
    async (route) => {
      const response = await route.fetch();
      await elsewhere(page, other.id, { stage: "applied" });
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await dialog(page).getByRole("button", { name: "Put it there" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  expect((await read(page, other.id)).stage).toBe("applied");
  expect((await call(page, `/documents/${empty.id}`)).complete).toBe(false);
});

test("the sent CV stays on its tab and download when a later paper arrives", async ({
  page,
}) => {
  const app = await make(page, unique("At sending"));
  const first = await addCvVersion(page, app.id, syntheticPdf("First paper"));
  await elsewhere(page, app.id, { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  await addCvVersion(page, app.id, syntheticPdf("Later paper"), first);
  await comeBack(page);
  await expectSentCV(page);
});

test("a PDF that arrived after sending does not replace the sent CV", async ({
  page,
}) => {
  const app = await make(page, unique("On the way"));
  const first = await addCvVersion(page, app.id, syntheticPdf("First paper"));
  const bytes = syntheticPdf("Later paper");
  const second = await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    previous_id: first,
    pdf: { name: "cv.pdf", size: bytes.length },
  });
  await elsewhere(page, app.id, { stage: "applied" });
  await upload(page, "document", second.id, "cv.pdf", bytes);
  await goTimed(page, `applications/${app.id}`);
  await expectSentCV(page);
});

/** The first PDF was there when the application was sent. The second came later. */
async function expectSentCV(page: Page) {
  const other = page.getByRole("button", { name: "Other versions of the CV" });
  await expect(other).toBeVisible();
  await chooseSheet(page, "CV");
  const cv = sheet(page, "CV");
  await expect(cv).toContainText("version 1");
  await cv.getByRole("button", { name: "Text", exact: true }).click();
  await expect(cv).toContainText("First paper");
  await tab(page, "Now");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download the CV" }).click(),
  ]);
  const chunks = [];
  for await (const chunk of await download.createReadStream())
    chunks.push(chunk);
  expect(Buffer.concat(chunks).equals(syntheticPdf("First paper"))).toBe(true);
  await other.click();
  await expect(dialog(page)).toContainText("added after you sent it");
  await dialog(page).getByRole("button", { name: "Look at version 2" }).click();
  await expect(dialog(page)).toContainText("added after you sent it");
}

test("a CV first added after sending says so on the paper too", async ({
  page,
}) => {
  const app = await make(page, unique("After sending"), {
    stage: "applied",
    appliedDaysAgo: 2,
  });
  await addCvVersion(page, app.id, syntheticPdf("Late paper"));
  await goTimed(page, `applications/${app.id}`);
  await polled(page);
  await expect(sheet(page, "What you sent")).toContainText(
    "added after you sent it",
  );
  await chooseSheet(page, "CV");
  await expect(sheet(page, "CV")).toContainText("added after you sent it");
});

test("a closed desk keeps the text of a paper whose PDF never came", async ({
  page,
}) => {
  const app = await make(page, unique("Only the source"));
  await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    source: syntheticTex("Read my words").toString(),
    pdf: { name: "cv.pdf", size: 1 },
  });
  await elsewhere(page, app.id, { stage: "closed", outcome: "not_pursued" });
  await goTimed(page, `applications/${app.id}`);
  await polled(page);
  await expect(page.getByText("Its PDF is not here")).toBeVisible();
  await expect(page.getByRole("tab", { name: "CV" })).toBeVisible();
  await chooseSheet(page, "CV");
  await expect(sheet(page, "CV")).toContainText("Read my words");
  await expect(
    sheet(page, "CV").getByRole("button", { name: /Remove|Use version/ }),
  ).toHaveCount(0);
});

test("printing the brief opened from Notes prints that one alone, even after the interview", async ({
  page,
}) => {
  const app = await make(page, unique("Two briefs"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "interview" } });
  for (const title of ["First meeting", "Second meeting"])
    await call(page, `/jobs/${app.job_id}/notes`, "POST", {
      application_id: app.id,
      body: `Interview brief: ${title}\n\nTheir plans`,
    });
  await goTimed(page, `applications/${app.id}`);
  for (const closed of [false, true]) {
    if (closed)
      await elsewhere(page, app.id, {
        stage: "closed",
        outcome: "not_pursued",
      });
    await polled(page);
    if (closed)
      await expect(page.locator(".sillrow strong")).toHaveText("Closed");
    else
      await expect(sheet(page, "Interview brief")).toContainText(
        "Second meeting",
      );
    await chooseSheet(page, "Notes");
    await sheet(page, "Notes and history")
      .getByRole("button", { name: "Read the brief" })
      .last()
      .click();
    await expect(dialog(page)).toContainText("First meeting");
    await page.emulateMedia({ media: "print" });
    await expect(page.locator(".desk-brief:visible")).toHaveCount(1);
    await expect(page.locator(".desk-brief:visible")).toContainText(
      "First meeting",
    );
    await expect(page.locator("main:visible, button:visible")).toHaveCount(0);
    await page.emulateMedia({ media: "screen" });
    await page.keyboard.press("Escape");
  }
});

test("closing the others asks again with fresh rows after a refusal", async ({
  page,
}) => {
  const app = await make(page, unique("Taken"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await elsewhere(page, app.id, { stage: "closed", outcome: "accepted" });
  const other = await make(page, unique("Changed"), { stage: "applied" });
  const kept = await make(page, unique("Kept"), { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Close the others" }).click();
  const tick = (title: string) =>
    dialog(page).getByRole("checkbox", { name: new RegExp(title) });
  await tick(kept.job.title).uncheck();
  await elsewhere(page, other.id, { priority: 1 });
  await polled(page);
  await dialog(page)
    .getByRole("button", { name: /^Close \d+ applications/ })
    .click();
  await expect(slip(page)).toContainText("could not be changed");
  await slip(page).getByRole("button", { name: "Try again" }).click();
  await expect(dialog(page)).toContainText("priority: First");
  await expect(tick(other.job.title)).not.toBeChecked();
  await expect(tick(other.job.title)).toBeVisible();
  await expect(tick(kept.job.title)).not.toBeChecked();
  expect((await read(page, other.id)).stage).toBe("applied");
  await tick(other.job.title).check();
  await dialog(page)
    .getByRole("button", { name: "Close 1 application", exact: true })
    .click();
  await expect(slip(page)).toContainText("Closed 1 application");
  expect((await read(page, kept.id)).stage).toBe("applied");
});

test("the sent and closed desks keep the ad and papers beside what needs attention", async ({
  page,
}) => {
  const app = await make(page, unique("News"), {
    ready: true,
    stage: "applied",
    appliedDaysAgo: 60,
  });
  await goTimed(page, `applications/${app.id}`);
  const work = page.getByRole("group", { name: "Now", exact: true });
  const first = work.locator(":scope > .stack > :first-child");
  const tabs = page.getByRole("tab");
  const names = [
    ...(isPhone(page) ? ["Now"] : []),
    "Job ad",
    "CV",
    "Letter",
    "Notes",
  ];
  await expect(tabs).toHaveText(names);
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    isPhone(page) ? "Now" : "Notes",
  );
  await expect(first).toContainText("No word for 60 days");
  for (const stage of ["applied", "interview", "offer", "closed"]) {
    if (stage !== "applied") {
      await elsewhere(page, app.id, {
        reply: {
          kind: stage === "closed" ? "rejection" : stage,
          ...(stage === "closed" ? { note: "The post was filled." } : {}),
        },
      });
      await polled(page);
      await settled(page);
    }
    await tab(page, "Now");
    if (stage === "closed") {
      await expect(first).toContainText("The post was filled.");
      await expect(page.getByText(/They said no/)).toHaveCount(1);
      await expect(page.getByText(/Shutters down|Still alive/)).toHaveCount(0);
    } else {
      await expect(first).toHaveClass(/ch-note/);
      if (stage === "interview")
        await expect(first).toContainText("No time yet");
      if (stage === "offer")
        await expect(first).toContainText("They made an offer");
    }
    await expect(
      sheet(page, "What you sent").getByRole("button", { name: /^Look/ }),
    ).toHaveCount(0);
    await chooseSheet(page, "Job ad");
    await expect(sheet(page, "Job ad")).toContainText(
      "Build reliable services",
    );
    await chooseSheet(page, "CV");
    await expect(
      sheet(page, "CV").getByRole("button", { name: "Text", exact: true }),
    ).toBeVisible();
    await expect(
      sheet(page, "CV").getByRole("link", { name: /look at|wording/i }),
    ).toHaveCount(0);
    await chooseSheet(page, "Notes");
    await expect(sheet(page, "Notes and history")).toBeVisible();
    if (stage === "closed")
      await expect(
        page.getByText("The post was filled.", { exact: true }),
      ).toHaveCount(1);
  }
  expect((await read(page, app.id)).outcome).toBe("rejected");
});

test("the paper on a sent desk can be opened again after a failed load and older versions stay read-only", async ({
  page,
}) => {
  const app = await make(page, unique("Sent versions"));
  const first = await addCvVersion(page, app.id, syntheticPdf(CLEAN_CV));
  await addCvVersion(page, app.id, syntheticPdf("Second CV"), first);
  await elsewhere(page, app.id, {
    stage: "applied",
    applied_at: new Date().toISOString(),
  });
  await go(page, `applications/${app.id}`);
  const chunk = "**/assets/PaperSheet-*.js";
  await page.route(chunk, (route) => route.abort());
  await page.route("**/health", (route) => route.abort());
  await chooseSheet(page, "CV");
  const retry = sheet(page, "CV").getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  await page.unroute(chunk);
  await page.unroute("**/health");
  await retry.press("Enter");
  await expect(
    sheet(page, "CV").getByRole("button", { name: "Text", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("tab", { name: "CV" })).toBeFocused();
  await tab(page, "Now");
  const older = page.getByRole("button", { name: "Older versions of the CV" });
  await older.click();
  await dialog(page).getByRole("button", { name: "Look at version 1" }).click();
  await expect(
    dialog(page).getByRole("button", { name: "Download version 1" }),
  ).toBeVisible();
  await expect(
    dialog(page).getByRole("button", { name: /Use version|Remove it/ }),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(older).toBeFocused();
});

test("an offer being written cannot reopen a closed application on a second press", async ({
  page,
}) => {
  const app = await make(page, unique("Elsewhere"), { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  await showControls(page);
  await page
    .getByRole("group", { name: "Stamp it" })
    .getByRole("button", { name: "Offer" })
    .click();
  const offer = dialog(page).getByLabel("What they offer");
  await offer.fill("Four days a week.");
  const end = {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far.",
  };
  await elsewhere(page, app.id, end);
  await polled(page);
  await expect(dialog(page).getByRole("status")).toContainText("Closed");
  const stamp = dialog(page).getByRole("button", { name: "Stamp it" });
  await stamp.click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  await expect(stamp).toBeDisabled();
  await dialog(page).locator("form").dispatchEvent("submit");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Close this sheet",
  );
  await expect(offer).toHaveValue("Four days a week.");
  await page.keyboard.press("Escape");
  await expect(page.locator(".sillrow strong")).toHaveText("Closed");
  expect(await read(page, app.id)).toMatchObject(end);
});

test("a note stays open during a remote close and the next application has its own desk", async ({
  page,
}) => {
  const app = await make(page, unique("Still writing"), {
    stage: "applied",
    ready: true,
  });
  const next = await make(page, unique("Next"), { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  await chooseSheet(page, "Notes");
  await sheet(page, "Notes and history")
    .getByRole("button", { name: "Add a note" })
    .click();
  const note = dialog(page).getByLabel("Your note");
  await note.fill("Ask about the team.");
  await page.keyboard.press("Escape");
  await chooseSheet(page, "Job ad");
  await page.setViewportSize({
    width: isPhone(page) ? 1440 : 390,
    height: 844,
  });
  await chooseSheet(page, "Notes");
  await sheet(page, "Notes and history")
    .getByRole("button", { name: "Add a note" })
    .click();
  await expect(note).toHaveValue("Ask about the team.");
  await elsewhere(page, app.id, { stage: "closed", outcome: "not_pursued" });
  await polled(page);
  await settled(page);
  await expect(dialog(page).getByRole("status")).toContainText("Closed");
  await expect(note).toBeFocused();
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(page.locator(".sillrow strong")).toHaveText("Closed");
  await chooseSheet(page, "Notes");
  await expect(sheet(page, "Notes and history")).toContainText(
    "Ask about the team.",
  );
  await go(page, `applications/${next.id}`);
  await expect(page.getByRole("tab", { selected: true })).toHaveText(
    isPhone(page) ? "Now" : "Notes",
  );
  await expect(page.getByRole("tab", { name: "CV" })).toHaveCount(0);
  await chooseSheet(page, "Notes");
  await expect(sheet(page, "Notes and history")).not.toContainText(
    "Ask about the team.",
  );
});

test("a late read of the quiet desk cannot put an older answer over the offer", async ({
  page,
}) => {
  const app = await make(page, unique("A later offer"), {
    stage: "applied",
    appliedDaysAgo: 60,
  });
  await goTimed(page, `applications/${app.id}`);
  const answer = hold();
  const waiting = hold();
  const done = hold();
  const url = `**/api/v1/applications/${app.id}`;
  await page.route(
    url,
    async (route) => {
      const response = await route.fetch();
      waiting.release();
      await answer.held;
      await route.fulfill({ response });
      done.release();
    },
    { times: 1 },
  );
  await poll(page);
  await waiting.held;
  // Open by key while the deliberately held read is still in flight.
  if (isPhone(page))
    await page.getByText("Priority, ad and stamps").press("Enter");
  await page
    .getByRole("group", { name: "Stamp it" })
    .getByRole("button", { name: "Offer" })
    .click();
  await dialog(page).getByLabel("What they offer").fill("A new offer.");
  await dialog(page).getByRole("button", { name: "Stamp it" }).click();
  await expect(page.locator(".ch-note")).toContainText("A new offer.");
  answer.release();
  await done.held;
  await settled(page);
  await expect(page.locator(".ch-note")).toContainText("A new offer.");
  expect((await read(page, app.id)).stage).toBe("offer");
});

test("a sent desk keeps the keyboard when an action goes away or a paper opens on retry", async ({
  page,
}) => {
  const app = await make(page, unique("In focus"), {
    ready: true,
    stage: "applied",
    appliedDaysAgo: 60,
  });
  await refuse(page, REVISION);
  await goTimed(page, `applications/${app.id}`);
  const retry = sheet(page, "What you sent").getByRole("button", {
    name: "Try again",
  });
  await expect(retry).toBeVisible();
  await page.unroute(REVISION);
  await retry.press("Enter");
  await expect(
    sheet(page, "What you sent").getByRole("button", {
      name: "Download the CV",
    }),
  ).toBeVisible();
  await expect(page.getByRole("main")).toBeFocused();
  await page.getByRole("button", { name: "Wait 14 more days" }).focus();
  await elsewhere(page, app.id, { reply: { kind: "interview" } });
  await polled(page);
  await expect(page.locator(".ch-note")).toContainText("No time yet");
  await expect(page.getByRole("main")).toBeFocused();
  await page.getByRole("button", { name: "Put the time in" }).focus();
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await polled(page);
  await expect(page.locator(".ch-note")).toContainText("They made an offer");
  await expect(page.getByRole("main")).toBeFocused();
});

test("the interview note keeps its words while an offer takes the place of the meeting", async ({
  page,
}) => {
  const app = await make(page, unique("Talk"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "interview" } });
  await goTimed(page, `applications/${app.id}`);
  await page
    .locator(".ch-note")
    .getByRole("button", { name: "Add a note" })
    .click();
  const text = dialog(page).getByLabel("Your note");
  await text.fill("Mornings suit me.");
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await polled(page);
  await expect(page.locator(".ch-note")).toContainText("They made an offer");
  await expect(text).toBeFocused();
  await expect(text).toHaveValue("Mornings suit me.");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("main")).toBeFocused();
  await chooseSheet(page, "Notes");
  await sheet(page, "Notes and history")
    .getByRole("button", { name: "Add a note" })
    .click();
  await expect(text).toHaveValue("Mornings suit me.");
});

test("the interview day and offer stay drafts across tabs, width and polling", async ({
  page,
}) => {
  const app = await make(page, unique("Remember"), { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  for (const stamp of ["Interview", "Offer"]) {
    await showControls(page);
    const button = page
      .getByRole("group", { name: "Stamp it" })
      .getByRole("button", { name: stamp });
    await button.click();
    const day = dialog(page).getByLabel("Day of the interview");
    const offer = dialog(page).getByLabel("What they offer");
    const field = stamp === "Interview" ? day : offer;
    await field.fill(stamp === "Interview" ? localDay(5) : "Four days a week.");
    await field.blur();
    const words = await field.inputValue();
    await page.keyboard.press("Escape");
    await chooseSheet(page, "Job ad");
    await page.setViewportSize({
      width: isPhone(page) ? 1440 : 390,
      height: 844,
    });
    await polled(page);
    await tab(page, "Now");
    await showControls(page);
    await button.click();
    await expect(field).toHaveValue(words);
    await page.keyboard.press("Escape");
  }
  expect((await read(page, app.id)).stage).toBe("applied");
});

for (const [desk, stages] of [
  ["while waiting for a reply", [["quiet", "No word for 60 days"]]],
  [
    "after an interview and an offer",
    [
      ["interview", "No time yet"],
      ["offer", "They made an offer"],
    ],
  ],
  [
    "after accepting an offer and after a rejection",
    [
      ["accepted", "You took this job"],
      ["rejected", /They said no.*after an interview/],
    ],
  ],
] as const)
  test(`large letters and the dock leave the actions in reach ${desk}`, async ({
    page,
  }) => {
    test.skip(!isPhone(page), "The dock belongs to narrow windows.");
    const app = await make(page, unique("Larger text"), {
      ready: true,
      stage: "applied",
      appliedDaysAgo: 60,
    });
    if (stages[0][0] === "accepted") {
      await elsewhere(page, app.id, { reply: { kind: "interview" } });
      await elsewhere(page, app.id, { reply: { kind: "offer" } });
    }
    await goTimed(page, `applications/${app.id}`);
    await largeType(page);
    for (const [stage, words] of stages) {
      if (stage !== "quiet") {
        await elsewhere(
          page,
          app.id,
          stage === "accepted" || stage === "rejected"
            ? { stage: "closed", outcome: stage }
            : { reply: { kind: stage } },
        );
        await polled(page);
      }
      await expect(
        page.getByText(words).filter({ visible: true }).first(),
      ).toBeVisible();
      for (const width of [320, 700, 1100, 1680]) {
        await page.setViewportSize({ width, height: 640 });
        await settled(page);
        await fitsViewport(page);
        if (width >= 800) continue;
        await page.evaluate(() => window.scrollTo(0, 0));
        await page.getByRole("main").focus();
        const last = sheet(page, "What you sent").getByRole("button", {
          name: "Download the CV",
        });
        const dock = (await page.locator(".ch-dock").boundingBox())!;
        const goal = await last.elementHandle();
        for (let i = 0; i < 60; i++) {
          await page.keyboard.press("Tab");
          // One question for each press: there are some 300 of them.
          const { bottom, done } = await page.evaluate((goal) => {
            const at = document.activeElement!;
            const { bottom } = at.getBoundingClientRect();
            return { bottom, done: at === goal };
          }, goal);
          expect(bottom, stage + " " + width).toBeLessThanOrEqual(dock.y);
          if (done) break;
        }
        await expect(last).toBeFocused();
      }
    }
  });

test("the meeting comes before the brief and only the brief prints", async ({
  page,
}) => {
  const app = await make(page, unique("Brief"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "interview", interview: { day: localDay(1) } },
  });
  await call(page, `/jobs/${app.job_id}/notes`, "POST", {
    application_id: app.id,
    body: "Interview brief: Example Labs, a talk with two engineers\n\nWhat they need\n- Reliable services",
    pinned: true,
  });
  await go(page, `applications/${app.id}`);
  const work = page.getByRole("group", { name: "Now", exact: true });
  await expect(work.locator(".ch-note").first()).toContainText(
    "It is tomorrow",
  );
  const brief = sheet(page, "Interview brief");
  await expect(brief).toContainText("What they need");
  expect((await brief.boundingBox())!.y).toBeGreaterThan(
    (await work.locator(".ch-note").boundingBox())!.y,
  );
  if (!isPhone(page)) await expect(brief).toBeInViewport();
  await chooseSheet(page, "Job ad");
  await page.emulateMedia({ media: "print" });
  await expect(brief).toBeVisible();
  await expect(page.locator(".ch-sheet:visible")).toHaveCount(1);
  await expect(
    page.locator(
      ".ch-note:visible, .bcard:visible, button:visible, [role=tab]:visible",
    ),
  ).toHaveCount(0);
});

test("an interview gets its day, another time, and a note", async ({
  page,
}) => {
  const app = await make(page, unique("Meeting"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "interview" },
  });
  await go(page, `applications/${app.id}`);
  await expect(
    page.getByRole("heading", { name: "No time yet" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Put the time in" }).click();
  const time = page.getByRole("dialog", { name: "Change the time" });
  await time.getByLabel("Day of the interview").fill(localDay(1));
  await time.getByLabel("Time", { exact: true }).fill("25:00");
  await expect(time).toContainText("Chai cannot read this time.");
  await expect(time.getByRole("button", { name: "Keep it" })).toBeDisabled();
  await time.getByLabel("Time", { exact: true }).fill("14:30");
  await time.getByRole("button", { name: "Keep it" }).click();
  await expect(
    page.getByRole("heading", { name: "It is tomorrow" }),
  ).toBeVisible();
  const { next_interview } = await read(page, app.id);
  expect([next_interview.day, next_interview.time]).toEqual([
    localDay(1),
    "14:30",
  ]);

  await page.getByRole("button", { name: "Add a note" }).first().click();
  await dialog(page).getByLabel("Your note").fill("Ask about on-call.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept the note.");
  await expect(
    page.locator(".ch-note").getByRole("button", { name: "Change the note" }),
  ).toBeFocused();
  await tab(page, "Notes");
  const past = page.getByRole("region", { name: "Notes and history" });
  await expect(past).toContainText("Ask about on-call.");
  await past.getByRole("button", { name: "Change the note" }).click();
  await dialog(page).getByLabel("Your note").fill("Ask about the team.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(past).toContainText("Ask about the team.");
  await expect(past).not.toContainText("on-call");
  // What chai wrote down by itself is there when it is asked for.
  await past.getByRole("button", { name: "Show every change" }).click();
  await expect(past.getByRole("button", { name: "Show less" })).toBeVisible();
});

/** The notes of an application, the newest first. */
const notesOf = async (page: Page, id: string) =>
  (await call(page, `/applications/${id}/timeline?limit=200`)).items
    .filter((item: { type: string }) => item.type === "note")
    .map((item: { id: string; note: { body: string; version: number } }) => ({
      id: item.id,
      ...item.note,
    }));

test("before the history is read, the interview offers no empty note", async ({
  page,
}) => {
  const app = await make(page, unique("Unread"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "interview" },
  });
  await call(page, `/jobs/${app.job_id}/notes`, "POST", {
    application_id: app.id,
    body: "Ask about on-call.",
  });
  const answer = hold();
  let answers = false;
  await page.route(/\/timeline\?/, async (route) => {
    if (answers) return route.continue();
    await answer.held;
    return route.fulfill({ status: 403, json: {} });
  });
  await go(page, `applications/${app.id}`);
  const next = page.locator(".ch-note");
  await expect(
    next.getByRole("heading", { name: "No time yet" }),
  ).toBeVisible();
  await expect(next.getByRole("button")).toHaveText(["Put the time in"]);
  answer.release();
  // The sheet of the history says that it could not be read.
  await tab(page, "Notes");
  const trouble = page
    .getByRole("alert")
    .filter({ hasText: "Chai could not read the history" });
  await expect(trouble).toBeVisible();
  await tab(page, "Now");
  await expect(next.getByRole("button")).toHaveText(["Put the time in"]);
  await tab(page, "Notes");
  answers = true;
  await trouble.getByRole("button", { name: "Try again" }).click();
  await expect(trouble).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Notes" })).toBeFocused();
  await tab(page, "Now");
  await expect(next).toContainText("Ask about on-call.");
  await expect(
    next.getByRole("button", { name: "Change the note" }),
  ).toBeVisible();
});

test("when chai stops, the desk says from when it is", async ({ page }) => {
  const app = await make(page, unique("Stopped"), { stage: "applied" });
  await goTimed(page, `applications/${app.id}`);
  await tab(page, "Notes");
  const past = page.getByRole("region", { name: "Notes and history" });
  await expect(past).toContainText("You applied");
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  await expect(oldLine(page)).toHaveCount(1);
  await expect(past).toContainText("You applied");
  await answersAgain(page);

  // Only the history could not be read again.
  await page.route(/\/timeline\?/, (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await comeBack(page);
  await expect(oldLine(page)).toContainText(
    "This page could not be read again.",
  );
  await page.unroute(/\/timeline\?/);
  await answersAgain(page);

  // Deleted meanwhile, it is gone and not old.
  await page.route(`**/api/v1/applications/${app.id}`, (route) =>
    route.fulfill({ status: 404, json: {} }),
  );
  await poll(page);
  await expect(heading(page)).toHaveText("This application no longer exists");
  await expect(oldLine(page)).toHaveCount(0);
});

test("a desk that was never read has no line that says from when it is", async ({
  page,
}) => {
  const app = await make(page, unique("Unopened"), { stage: "applied" });
  await goTimed(page, "today");
  await stopAnswering(page);
  await expect(oldLine(page)).toHaveCount(1);
  await page.evaluate((id) => {
    location.hash = `#applications/${id}`;
  }, app.id);
  await expect(page.getByRole("main")).toContainText(
    "Chai could not open this application",
  );
  await expect(oldLine(page)).toHaveCount(0);
});

test("a note never replaces one that somebody else wrote meanwhile", async ({
  page,
}) => {
  const app = await make(page, unique("Two notes"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: { kind: "interview", interview: { day: localDay(1) } },
  });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Add a note" }).first().click();
  await expect(dialog(page)).toContainText(
    /Connected agents and scripts with access can read this note.*A harness may send it to its AI provider.*Keep it/,
  );
  const typed = dialog(page).getByLabel("Your note");
  await typed.fill("Ask about on-call.");
  await call(page, `/jobs/${app.job_id}/notes`, "POST", {
    application_id: app.id,
    body: "Bring the papers.",
    pinned: true,
  });
  await poll(page);
  await expect(page.locator(".ch-note")).toContainText("Bring the papers.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Kept the note.");
  const bodies = async () =>
    (await notesOf(page, app.id)).map(({ body }: { body: string }) => body);
  expect((await bodies()).sort()).toEqual([
    "Ask about on-call.",
    "Bring the papers.",
  ]);

  // The same note changed twice: both are shown, and the person chooses.
  const change = page
    .locator(".ch-note")
    .getByRole("button", { name: "Change the note" });
  await change.click();
  await typed.fill("Bring everything.");
  const pinned = (await notesOf(page, app.id)).find(
    ({ body }: { body: string }) => body === "Bring the papers.",
  );
  await call(page, `/notes/${pinned.id}`, "PATCH", {
    expected_version: pinned.version,
    body: "Bring the diploma.",
  });
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Bring everything.");
  await expect(both).toContainText("Bring the diploma.");
  await both.getByRole("button", { name: "Keep mine" }).click();
  await expect(slip(page)).toContainText("Kept the note.");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  expect(await bodies()).toContain("Bring everything.");
  expect(await bodies()).toHaveLength(2);
});

test("a note on a desk is kept once, also when the answer of chai is lost", async ({
  page,
}) => {
  const app = await make(page, unique("One note"), { stage: "applied" });
  await go(page, `applications/${app.id}`);
  await tab(page, "Notes");
  const open = () =>
    page.getByRole("button", { name: "Add a note" }).first().click();
  const typed = dialog(page).getByLabel("Your note");
  const keep = dialog(page).getByRole("button", { name: "Keep it" });
  const alert = dialog(page).getByRole("alert");
  await open();
  await typed.fill("Ask about the team.");
  await loseAnswerOf(page, "**/api/v1/jobs/*/notes");
  await keep.click();
  await expect(alert).toContainText("Chai did not answer.");
  // Other words since then: the first ones are not added again unseen.
  await typed.fill("Ask about the team and the tools.");
  await keep.click();
  await expect(alert).toContainText("What you sent before is kept already.");
  expect(await notesOf(page, app.id)).toHaveLength(1);
  await keep.click();
  await expect(slip(page)).toContainText("Kept the note.");

  await page.reload();
  await tab(page, "Notes");
  await page.getByText("Notes and history").click();
  await page.getByRole("button", { name: "Add a note" }).last().click();
  await typed.fill("Bring the laptop.");
  await loseAnswerOf(page, "**/api/v1/jobs/*/notes");
  await keep.click();
  await expect(alert).toContainText("Chai did not answer.");
  await keep.click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  expect(
    (await notesOf(page, app.id)).map(({ body }: { body: string }) => body),
  ).toHaveLength(3);
});

test("what is typed on a desk stays a draft until it is kept or thrown away", async ({
  page,
}) => {
  const app = await make(page, unique("Drafts"));
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    questions: [{ id: "shift", label: "Preferred shift" }],
  });
  await go(page, `applications/${app.id}`);
  const write = page.getByRole("button", { name: /^Write it/ });
  const typed = dialog(page).getByLabel("Preferred shift");
  await write.click();
  await typed.fill("Mornings, from six.");
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await page.reload();
  await write.click();
  await expect(typed).toHaveValue("Mornings, from six.");
  await dialog(page).getByRole("button", { name: "Cancel" }).click();
  await expect(slip(page)).toContainText("Threw away what you typed.");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(typed).toHaveValue("Mornings, from six.");
  await dialog(page)
    .getByRole("button", { name: "Keep it", exact: true })
    .click();
  await expect(slip(page)).toContainText("Kept your answer");
  expect(await page.evaluate(() => Object.keys(localStorage))).not.toContain(
    `chai-draft:answer-${app.id}-shift`,
  );

  await page.getByRole("tab", { name: "Notes" }).click();
  await page.getByRole("button", { name: "Add a note" }).click();
  const note = dialog(page).getByLabel("Your note");
  await note.fill("Ask about parking.");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Add a note" }).click();
  await expect(note).toHaveValue("Ask about parking.");
});

test("notes load when opened and keep the chosen history when the person comes back", async ({
  page,
}) => {
  let reads = 0;
  page.on("request", (request) => {
    if (request.url().includes("/timeline?")) reads++;
  });
  const app = await make(page, unique("Notes"));
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    priority: 2,
  });
  await go(page, `applications/${app.id}`);
  const notes = page.getByRole("tab", { name: "Notes" });
  await expect(notes).toBeVisible();
  const add = page.getByRole("button", {
    name: "Add a note",
    includeHidden: true,
  });
  await expect(add).toHaveCount(0);
  expect(reads).toBe(0);
  await notes.click();
  await page.getByRole("button", { name: "Show every change" }).click();
  expect(reads).toBeGreaterThan(0);
  await page.getByRole("tab", { name: "Job ad" }).click();
  await expect(add).toBeHidden();
  await notes.click();
  await expect(add).toBeVisible();
  await expect(page.getByRole("button", { name: "Show less" })).toBeVisible();
});

test("an answer changed elsewhere is shown beside the typed one", async ({
  page,
}) => {
  const app = await make(page, unique("Two answers"));
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    questions: [
      { id: "shift", label: "Preferred shift" },
      { id: "start", label: "Earliest start" },
    ],
    answers: { shift: "Any" },
  });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  const change = page.getByRole("button", { name: "Change: Preferred shift" });
  const typed = dialog(page).getByLabel("Preferred shift");
  await change.click();
  await typed.fill("Mornings");
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: (await read(page, app.id)).version,
    answers: { shift: "Evenings", start: "In May" },
  });
  await poll(page);
  await expect(page.getByText("In May")).toBeVisible();
  await dialog(page)
    .getByRole("button", { name: "Keep it", exact: true })
    .click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Mornings");
  await expect(both).toContainText("Evenings");
  expect((await read(page, app.id)).answers.shift).toBe("Evenings");
  await both.getByRole("button", { name: "Take the other one" }).click();
  await expect(typed).toHaveValue("Evenings");
  await typed.fill("Evenings or nights");
  await dialog(page)
    .getByRole("button", { name: "Keep it", exact: true })
    .click();
  await expect(slip(page)).toContainText("Kept your answer");
  expect((await read(page, app.id)).answers).toEqual({
    shift: "Evenings or nights",
    start: "In May",
  });
});

/** Change an application as another window or a program does. */
const elsewhere = async (page: Page, id: string, patch: object) =>
  call(page, `/applications/${id}`, "PATCH", {
    expected_version: (await read(page, id)).version,
    ...patch,
  });
/**
 * The next write to an address waits, and then its answer is lost. It is
 * `stored`, or never reaches chai.
 */
async function slowly(page: Page, url: string, stored: boolean) {
  const { promise, resolve } = Promise.withResolvers<void>();
  let held = false;
  await page.route(url, async (route) => {
    if (route.request().method() === "GET" || held) return route.fallback();
    held = true;
    if (stored) await route.fetch();
    await promise;
    return route.abort();
  });
  return { lose: resolve };
}
/** Let the open page read again what changed. */
async function polled(page: Page) {
  const read = page.waitForResponse(/\/applications\/[^/?]+$/);
  await poll(page);
  await read;
}

test("the terms of an offer are never written over unseen", async ({
  page,
}) => {
  const app = await make(page, unique("Two offers"), { stage: "applied" });
  const { replies } = await elsewhere(page, app.id, {
    reply: { kind: "offer", note: "60 000 a year", answer_by: localDay(5) },
  });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await more(page, "Change the offer");
  const terms = page.getByRole("dialog", { name: "Change the offer" });
  await terms.getByLabel("What they offer").fill("60 000 a year, from May");
  // Another window writes another note and another day, and this page sees it.
  await elsewhere(page, app.id, {
    reply: { id: replies[0].id, note: "65 000 a year", answer_by: localDay(9) },
  });
  await polled(page);
  await expect(page.locator(".ch-note")).toContainText("65 000 a year");
  await terms.getByRole("button", { name: "Keep it" }).click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("60 000 a year, from May");
  await expect(both).toContainText("65 000 a year");
  expect((await read(page, app.id)).replies[0].note).toBe("65 000 a year");
  await both.getByRole("button", { name: "Keep mine" }).click();
  await expect(slip(page)).toContainText("Changed the offer from Example Labs");
  // Only what was typed here is changed, and only that is taken back.
  expect((await read(page, app.id)).replies[0]).toMatchObject({
    note: "60 000 a year, from May",
    answer_by: localDay(9),
  });
  await undo(page);
  await expect
    .poll(async () => (await read(page, app.id)).replies[0])
    .toMatchObject({ note: "65 000 a year", answer_by: localDay(9) });
});

test("a saved reason is recognized after only the answer was lost", async ({
  page,
}) => {
  const app = await make(page, unique("Lost answer"), { stage: "applied" });
  await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far.",
  });
  await go(page, `applications/${app.id}`);
  await more(page, "Change how it ended");
  await dialog(page).getByLabel("Your reason").fill("I moved.");
  let writes = 0;
  await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    writes += 1;
    if (writes > 1) return route.continue();
    await route.fetch();
    await route.abort();
  });
  const keep = dialog(page).getByRole("button", { name: "Keep it" });
  await keep.click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Chai did not answer",
  );
  expect((await read(page, app.id)).closing_note).toBe("I moved.");
  await keep.click();
  await settled(page);
  expect(writes).toBe(1);
  await expect(dialog(page)).toHaveCount(0);
  await expect(page.getByText("I moved.").first()).toBeVisible();
});

test("another time and another end are never written over unseen", async ({
  page,
}) => {
  const app = await make(page, unique("Two windows"), { stage: "applied" });
  const { replies } = await elsewhere(page, app.id, {
    reply: { kind: "interview", interview: { day: localDay(3) } },
  });
  const [{ id }] = replies;
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Change the time" }).click();
  await dialog(page).getByLabel("Day of the interview").fill(localDay(4));
  await elsewhere(page, app.id, {
    reply: { id, interview: { day: localDay(8) } },
  });
  await polled(page);
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("The interview was changed");
  await both.getByRole("button", { name: "Take the other one" }).click();
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  expect((await read(page, app.id)).replies[0].interview.day).toBe(localDay(8));

  await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far.",
  });
  await polled(page);
  await expect(page.getByText("You stopped on")).toBeVisible();
  await more(page, "Change how it ended");
  const reason = dialog(page).getByLabel("Your reason");
  await expect(reason).toHaveValue("Too far.");
  await reason.fill("Too far away.");
  await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "They pay less.",
  });
  await polled(page);
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  await expect(reason).toHaveValue("Too far away.");
  await dialog(page).getByRole("button", { name: "Back" }).click();
  await more(page, "Change how it ended");
  await expect(reason).toHaveValue("Too far away.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(both).toContainText("They pay less.");
  expect((await read(page, app.id)).closing_note).toBe("They pay less.");
  await both.getByRole("button", { name: "Keep mine" }).click();
  await expect(slip(page)).toContainText("Changed how Example Labs ended.");
  expect((await read(page, app.id)).closing_note).toBe("Too far away.");
});

for (const action of [
  "Offer",
  "Fix the status",
  "Change how it ended",
  "Interview",
])
  test(`a refused ${action} on the desk keeps the newer reason`, async ({
    page,
  }) => {
    const app = await make(page, unique("Decision"), { stage: "applied" });
    const closed = {
      stage: "closed",
      outcome: "no_response",
      closing_note: "I waited a month.",
    };
    if (action !== "Interview") await elsewhere(page, app.id, closed);
    await go(page, `applications/${app.id}`);
    const ask = dialog(page);
    if (action === "Offer" || action === "Interview") {
      await showControls(page);
      await page
        .getByRole("group", { name: "Stamp it" })
        .getByRole("button", { name: action })
        .click();
      await ask.getByRole("textbox").last().fill("On Monday.");
    } else {
      await more(page, action);
      await ask
        .getByRole("radio", {
          name: action === "Fix the status" ? "Interview" : "I stopped",
        })
        .check();
    }
    const change = { ...closed, closing_note: "I waited two months." };
    const saved = await elsewhere(page, app.id, change);
    const submit = ask.getByRole("button", {
      name: /^(Change it|Keep it|Stamp it)$/,
    });
    await submit.click();
    await expect(ask.getByRole("alert")).toContainText(
      "changed somewhere else",
    );
    await ask.locator("form").dispatchEvent("submit");
    await settled(page);
    expect(await read(page, app.id)).toMatchObject({
      ...change,
      version: saved.version,
    });
    await expect(submit).toBeDisabled();
    await expect(ask.getByRole("button", { name: "Back" })).toBeFocused();
    if (action === "Offer" || action === "Interview") {
      await expect(ask.getByRole("textbox").last()).toHaveValue("On Monday.");
      await ask.getByRole("button", { name: "Back" }).click();
      await expect(page.getByText(change.closing_note).first()).toBeVisible();
    }
  });

test("a stamp is asked for again when something came meanwhile", async ({
  page,
}) => {
  const app = await make(page, unique("Meanwhile"), { stage: "applied" });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  const card = page.getByRole("region", { name: "This application" });
  await showControls(page);
  await card.getByRole("button", { name: "Closed" }).click();
  await dialog(page).getByRole("radio", { name: "I stopped" }).check();
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await polled(page);
  await expect(card).toContainText("You have an offer.");
  await dialog(page).getByRole("button", { name: "Close it" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  expect((await read(page, app.id)).stage).toBe("offer");
  await expect(
    dialog(page).getByRole("button", { name: "Close it" }),
  ).toBeDisabled();
  await dialog(page).getByRole("button", { name: "Back" }).click();
  await card.getByRole("button", { name: "Closed" }).click();
  await expect(
    dialog(page).getByRole("radio", { name: "I stopped" }),
  ).toBeChecked();
  await dialog(page).getByRole("button", { name: "Close it" }).click();
  await expect(slip(page)).toContainText("Closed Example Labs");
  expect((await read(page, app.id)).outcome).toBe("not_pursued");
});

for (const { button, label, answer } of [
  { answer: "", button: "Interview", label: "Note" },
  { answer: "", button: "Offer", label: "What they offer" },
  { answer: "", button: "Closed", label: "What they wrote" },
  { answer: "Something else", button: "", label: "In a few words" },
])
  test(`what is typed about an answer stays a draft: ${answer || button}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Typed"), { stage: "applied" });
    const other = await make(page, unique("Beside"), { stage: "applied" });
    await go(page, `applications/${app.id}`);
    /** Open the slip in which it is typed. */
    async function open() {
      const card = page.getByRole("region", { name: "This application" });
      if (button) {
        await showControls(page);
        return card.getByRole("button", { name: button, exact: true }).click();
      }
      await expect(card).toBeVisible();
      await page.locator("body").press("r");
      await dialog(page).getByRole("button", { name: answer }).click();
    }
    const typed = dialog(page).getByLabel(label, { exact: true });
    await open();
    await typed.fill("Sam will write again.");
    await page.keyboard.press("Escape");
    await expect(slip(page)).toHaveText(
      /^Not kept yet. Your draft stays in this browser./,
    );
    await page.reload();
    await open();
    await expect(typed).toHaveValue("Sam will write again.");
    await dialog(page).getByRole("button", { name: "Cancel" }).click();
    await expect(slip(page)).toContainText("Threw away what you typed.");
    await undo(page);
    await expect(typed).toHaveValue("Sam will write again.");
    await dialog(page).getByRole("button", { name: "Close" }).first().click();

    // It belongs to this application, not to another one.
    await go(page, `applications/${other.id}`);
    await open();
    await expect(typed).toHaveValue("");
    await page.keyboard.press("Escape");
    await expect(page.locator("dialog[open]")).toHaveCount(0);

    await go(page, `applications/${app.id}`);
    await open();
    await dialog(page)
      .getByRole("button", { name: /^(Stamp it|Close it|Keep it)$/ })
      .click();
    await expect(page.locator("dialog[open]")).toHaveCount(0);
    await expect
      .poll(async () => (await read(page, app.id)).replies.at(-1)?.note)
      .toBe("Sam will write again.");
    expect(
      await page.evaluate(() =>
        Object.keys(localStorage).filter((key) =>
          key.startsWith("chai-draft:"),
        ),
      ),
    ).toEqual([]);
  });

test("a day still being typed stays with the draft, and a browser without room says so", async ({
  page,
}) => {
  const app = await make(page, unique("Half a day"), { stage: "applied" });
  await go(page, "settings");
  await go(page, `applications/${app.id}`);
  const open = async () => {
    await showControls(page);
    await sheet(page, "This application")
      .getByRole("button", { name: "Interview", exact: true })
      .click();
  };
  const day = dialog(page).getByLabel("Day of the interview");
  await open();
  await day.fill("7 January 2031");
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await open();
  await expect(day).toHaveValue(/7 January 2031/);
  // Going back takes it too.
  await day.fill("9 January 2031");
  await page.goBack();
  await expect(page).toHaveURL(/#settings/);
  await page.goForward();
  await open();
  await expect(day).toHaveValue(/9 January 2031/);
  await dialog(page).getByRole("button", { name: "Cancel" }).click();

  await page.evaluate(() => {
    Storage.prototype.setItem = () => {
      throw new DOMException("Full", "QuotaExceededError");
    };
  });
  await open();
  await dialog(page).getByLabel("Note", { exact: true }).fill("Ask for Sam.");
  await page.keyboard.press("Escape");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "This browser has no room for your draft.",
  );
  await dialog(page).getByRole("button", { name: "Close" }).first().click();
  await expect(dialog(page).getByLabel("Note", { exact: true })).toHaveValue(
    "Ask for Sam.",
  );
  await dialog(page).getByRole("button", { name: "Throw it away" }).click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await expect(slip(page)).toContainText("Threw away what you typed.");
});

test("the wish stays a draft until the CV is made", async ({ page }) => {
  const app = await make(page, unique("A wish"));
  await showWriting(page, app.id);
  await showAi(page, { claude: program(), codex: program("signed_out") });
  await go(page, `applications/${app.id}`);
  const ask = page.getByRole("button", { name: "Let chai put it together" });
  const wish = dialog(page).getByLabel(/bring forward/);
  await ask.click();
  await dialog(page)
    .getByRole("button", { name: "English", exact: true })
    .click();
  await dialog(page).getByText("A wish for this CV").click();
  await wish.fill("My work with customers.");
  await dialog(page).getByRole("button", { name: "Not now" }).click();
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await page.reload();
  await ask.click();
  await dialog(page)
    .getByRole("button", { name: "English", exact: true })
    .click();
  await expect(wish).toHaveValue("My work with customers.");
  await expect(wish).toBeVisible();
  // Nothing is typed into it any more while it is on its way.
  const answers = await slowly(
    page,
    `**/api/v1/applications/${app.id}/cv`,
    false,
  );
  await dialog(page).getByRole("button", { name: "Allow and make it" }).click();
  await expect(dialog(page).getByText("Starting")).toBeVisible();
  const held = dialog(page).locator("[inert]");
  await expect(held.getByLabel(/bring forward/)).toHaveCount(1);
  answers.lose();
  await expect(held).toHaveCount(0);
  await dialog(page).getByRole("button", { name: "Allow and make it" }).click();
  await expect(page).toHaveURL(/look=writing$/);
  expect(await page.evaluate(() => Object.keys(localStorage))).not.toContain(
    `chai-draft:cv-${app.id}`,
  );
});

test("two requirements can be taken out in quick succession", async ({
  page,
}) => {
  const app = await make(page, unique("Two items"), {
    requirements: [
      { kind: "other", text: "A work sample" },
      { kind: "other", text: "Two references" },
    ],
  });
  await go(page, `applications/${app.id}`);
  const takeOut = page.getByRole("button", { name: /^Take out:/ });
  await takeOut.first().click();
  await expect(takeOut).toHaveCount(1);
  await takeOut.click();
  await expect(takeOut).toHaveCount(0);
  expect(await asksOf(page, app.id)).toEqual([]);
});

test("a requirement that was taken out comes back as it was", async ({
  page,
}) => {
  const app = await make(page, unique("Asked"), {
    requirements: [
      { kind: "other", text: "A work permit", blocking: true },
      { kind: "other", text: "Two references" },
    ],
  });
  await go(page, `applications/${app.id}`);
  const asked = page.getByRole("region", { name: "What they ask for" });
  await asked.getByRole("button", { name: "Take out: A work permit" }).click();
  await expect(slip(page)).toContainText("Took out A work permit.");
  await expect(
    asked.getByRole("heading", { name: "What they ask for" }),
  ).toBeFocused();
  // Something else changes before it comes back.
  await asked.getByRole("checkbox", { name: /Two references/ }).click();
  await expect
    .poll(() => asksOf(page, app.id))
    .toEqual([["Two references", false, true]]);
  await undo(page);
  await expect(asked.getByRole("checkbox")).toHaveCount(2);
  await expect(asked).toContainText("Must be done before sending");
  expect(await asksOf(page, app.id)).toEqual([
    ["A work permit", true, false],
    ["Two references", false, true],
  ]);
});

test("a requirement is typed once, also when the answer of chai is lost", async ({
  page,
}) => {
  const app = await make(page, unique("Once"));
  await go(page, `applications/${app.id}`);
  const asked = page.getByRole("region", { name: "What they ask for" });
  const text = asked.getByLabel("What else do they ask for?");
  await more(page, "Add a requirement");
  await text.fill("A work sample");
  await asked.getByRole("checkbox", { name: /must be done/ }).check();
  await page.reload();
  await expect(text).toHaveValue("A work sample");
  let lost = 0;
  await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
    if (route.request().method() !== "PATCH" || lost++) return route.continue();
    await route.fetch();
    return route.abort();
  });
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(asked.getByRole("alert")).toContainText("Chai did not answer.");
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(text).toHaveCount(0);
  expect(await asksOf(page, app.id)).toEqual([["A work sample", true, false]]);
});

test("nothing is typed into a requirement while it is on its way", async ({
  page,
}) => {
  const app = await make(page, unique("On its way"));
  await go(page, `applications/${app.id}`);
  const asked = page.getByRole("region", { name: "What they ask for" });
  const text = asked.getByLabel("What else do they ask for?");
  await more(page, "Add a requirement");
  await text.fill("First requirement");
  const answers = await slowly(page, `**/api/v1/applications/${app.id}`, true);
  await text.press("Enter");
  await expect(asked.getByText("Saving")).toBeVisible();
  await page.keyboard.type(" plus extra");
  await expect(text).toHaveValue("First requirement");
  answers.lose();
  // It goes on where it was.
  await expect(asked.getByRole("alert")).toContainText("Chai did not answer.");
  await expect(text).toBeFocused();
  await page.keyboard.type(" plus extra");
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(asked.getByRole("alert")).toContainText("is in the list");
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(text).toHaveCount(0);
  expect(await asksOf(page, app.id)).toEqual([
    ["First requirement", false, false],
    ["First requirement plus extra", false, false],
  ]);
});

test("a requirement that somebody changed is never replaced", async ({
  page,
}) => {
  const app = await make(page, unique("Theirs"), {
    requirements: [{ kind: "other", text: "A work permit" }],
  });
  const [permit] = app.requirements;
  await go(page, `applications/${app.id}`);
  const asked = page.getByRole("region", { name: "What they ask for" });
  const takeOut = asked.getByRole("button", {
    name: "Take out: A work permit",
    exact: true,
  });

  // Back already as it was: Undo has nothing to do.
  await takeOut.click();
  await expect(slip(page)).toContainText("Took out A work permit.");
  const same = await elsewhere(page, app.id, { requirements: [permit] });
  await undo(page);
  await expect(takeOut).toBeVisible();
  expect((await read(page, app.id)).version).toBe(same.version);

  // Back with other words: they stay.
  await takeOut.click();
  await expect(slip(page)).toContainText("Took out A work permit.");
  const theirs = {
    ...permit,
    text: "A work permit for the EU",
    resolved: true,
    note: "Sent on Monday.",
  };
  await elsewhere(page, app.id, { requirements: [theirs] });
  await undo(page);
  await expect(slip(page)).toContainText(
    "This is in the list again, but not as it was. Chai left it as it is.",
  );
  expect((await read(page, app.id)).requirements).toEqual([theirs]);
  await expect(asked).toContainText("Sent on Monday.");

  // Added, but the answer was lost, and somebody has ticked it since then.
  await asked.getByRole("button", { name: "Add a requirement" }).click();
  await asked.getByLabel("What else do they ask for?").fill("A work sample");
  const answers = await slowly(page, `**/api/v1/applications/${app.id}`, true);
  answers.lose();
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(asked.getByRole("alert")).toContainText("Chai did not answer.");
  const [, sample] = (await read(page, app.id)).requirements;
  const ticked = { ...sample, resolved: true, note: "They have it." };
  await elsewhere(page, app.id, { requirements: [theirs, ticked] });
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(asked.getByLabel("What else do they ask for?")).toHaveCount(0);
  expect((await read(page, app.id)).requirements).toEqual([theirs, ticked]);
  await expect(asked).toContainText("They have it.");
});

test("a requirement can be added until it is marked as applied", async ({
  page,
}) => {
  await drawLate(page);
  const app = await openReady(page, "Asked late");
  const asked = page.getByRole("region", { name: "What they ask for" });
  await expect(asked).toHaveCount(0);
  if (isPhone(page)) await tab(page, "Job ad");
  await more(page, "Add a requirement");
  const text = asked.getByLabel("What else do they ask for?");
  await text.fill("Two references");
  await page.reload();
  await expect(text).toHaveValue("Two references");
  await asked.getByRole("button", { name: "Add it" }).click();
  await expect(asked.getByRole("checkbox")).toHaveCount(1);
  await expect(
    asked.getByRole("button", { name: "Add a requirement" }),
  ).toBeVisible();
  await expect(asked.getByRole("heading")).toBeFocused();
  expect(await asksOf(page, app.id)).toEqual([
    ["Two references", false, false],
  ]);
});

test("a desk claims nothing about others until it knows them", async ({
  page,
}) => {
  const app = await make(page, unique("Not read"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await elsewhere(page, app.id, { stage: "closed", outcome: "accepted" });
  await make(page, unique("Waits"), { stage: "applied" });
  const open = await make(page, unique("Open"));
  let answer: () => void;
  const wait = new Promise<void>((done) => (answer = done));
  await page.route(/\/api\/v1\/applications\?/, async (route) => {
    await wait;
    return route.continue();
  });
  await go(page, `applications/${open.id}`);
  await page.reload();
  const sill = page.locator(".sillrow");
  await expect(sill).toBeVisible();
  await expect(sill).not.toContainText("Closed");
  await expect(sill).not.toContainText(/Desk \d/);
  await go(page, `applications/${app.id}`);
  const card = page.getByRole("region", { name: "This application" });
  await expect(card).toContainText("You took this job.");
  await expect(card).not.toContainText("Next:");
  await expect(sill).not.toContainText("Closed");
  answer!();
  await expect(card).toContainText("Next: tell the others who are waiting");
  await expect(sill).toContainText(/Application \d+ of \d+/);
});

test("the way to other desks reaches every open application", async ({
  page,
}) => {
  test.slow();
  const app = await make(page, unique("First of many"));
  // More than one page of the list, most of it closed.
  const [row] = (await call(page, "/applications?limit=200")).items.filter(
    ({ id }: { id: string }) => id === app.id,
  );
  await page.route(/\/api\/v1\/applications\?/, (route) => {
    const query = new URL(route.request().url()).searchParams;
    const from = Number(query.get("offset") ?? 0);
    const size = Number(query.get("limit") ?? 50);
    const all = Array.from({ length: 450 }, (_, index) => ({
      ...row,
      id: index ? `many-${index}` : app.id,
      job: { ...row.job, company: `Company ${index}` },
      ...(index && index < 230 ? { stage: "closed", outcome: "rejected" } : {}),
    }));
    return route.fulfill({
      json: {
        items: all.slice(from, from + size),
        total: all.length,
        stage_counts: {},
      },
    });
  });
  await go(page, `applications/${app.id}`);
  await page.reload();
  await expect(page.locator(".sillrow")).toContainText(
    /Application \d+ of 221/,
  );
  await page.getByRole("button", { name: "Change application" }).click();
  await expect(
    page.getByRole("menuitemradio", { name: /^Company 449/ }),
  ).toHaveCount(1);
});

test("the last one that was sent opens from the clear desk", async ({
  page,
}) => {
  await emptyQueue(page);
  await openReady(page, "Last one");
  await look(page);
  await visible(page, STAMP).click();
  await expect(heading(page)).toHaveText("All sent");
  await page.getByRole("link", { name: "Open the last one" }).click();
  await expect(
    page.getByRole("region", { name: "This application" }),
  ).toContainText("You sent it on");
  // What was sent is told as far as chai knows it.
  const papers = page.getByRole("region", { name: "What you sent" });
  await expect(papers).toContainText("the one here when you marked it as sent");
  await expect(papers).not.toContainText("exactly");
});

test.describe("far from the interview", () => {
  test.use({ timezoneId: "Pacific/Kiritimati" });

  test("an interview is over at its moment and named where it takes place", async ({
    page,
  }) => {
    const app = await make(page, unique("Pago Pago"), { stage: "applied" });
    /** The day and the time it is in Pago Pago in so many minutes. */
    const there = (minutes: number) => {
      const [day, time] = new Date(Date.now() + minutes * 60_000)
        .toLocaleString("sv-SE", { timeZone: "Pacific/Pago_Pago" })
        .split(" ");
      return { day, time: time.slice(0, 5), timezone: "Pacific/Pago_Pago" };
    };
    const talk = there(3 * 24 * 60);
    const { replies } = await elsewhere(page, app.id, {
      reply: { kind: "interview", interview: talk },
    });
    await go(page, `applications/${app.id}`);
    const note = page.locator(".ch-note");
    await expect(note.getByRole("heading")).toHaveText(
      /^Before \w+ in Pago Pago$/,
    );
    await expect(note).toContainText(`${talk.time} in Pago Pago`);
    await page.getByRole("button", { name: "Change the time" }).click();
    await expect(dialog(page)).toContainText(
      "The day and the time are those in Pago Pago.",
    );
    await page.keyboard.press("Escape");

    // Soon: both the desk and the street name its day as it is there.
    const soon = there(90);
    await elsewhere(page, app.id, {
      reply: { id: replies[0].id, interview: soon },
    });
    await page.reload();
    await expect(note.getByRole("heading")).toHaveText(
      /^It is (today|tomorrow) in Pago Pago$/,
    );
    await go(page, "today");
    await page.reload();
    await expect(
      page
        .getByText(new RegExp(`(Today|Tomorrow), ${soon.time} in Pago Pago`))
        .first(),
    ).toBeVisible();
    await go(page, `applications/${app.id}`);

    // An hour ago is over, whatever day it is there.
    await elsewhere(page, app.id, {
      reply: { id: replies[0].id, interview: there(-60) },
    });
    await page.reload();
    await expect(note.getByRole("heading")).toHaveText("How did it go?");
    await expect(note).toContainText("The interview was on");
  });
});

test.describe("with an interview in another place", () => {
  test.use({ timezoneId: "Europe/Berlin" });

  test("another place of the interview is never written over unseen", async ({
    page,
  }) => {
    const app = await make(page, unique("Two places"), { stage: "applied" });
    const at = (timezone: string) => ({
      day: localDay(6),
      time: "09:00",
      timezone,
    });
    const { replies } = await elsewhere(page, app.id, {
      reply: { kind: "interview", interview: at("Europe/Berlin") },
    });
    const [{ id }] = replies;
    await go(page, `applications/${app.id}`);
    await page.getByRole("button", { name: "Change the time" }).click();
    const time = dialog(page).getByLabel("Time", { exact: true });
    const keep = page.getByRole("button", { name: "Keep it" });
    await time.fill("10:15");
    await elsewhere(page, app.id, {
      reply: { id, interview: at("America/New_York") },
    });
    await keep.click();
    const both = page.getByRole("dialog", { name: "Changed somewhere else" });
    await expect(both).toContainText("10:15 in Berlin");
    await expect(both).toContainText("09:00 in New York");
    expect((await read(page, app.id)).replies[0].interview.timezone).toBe(
      "America/New_York",
    );

    // The other one is taken with its place, and changed in it.
    await both.getByRole("button", { name: "Take the other one" }).click();
    await expect(time).toHaveValue("09:00");
    await expect(dialog(page)).toContainText(
      "The day and the time are those in New York.",
    );
    await time.fill("11:30");
    await keep.click();
    await expect(page.locator("dialog[open]")).toHaveCount(0);
    expect((await read(page, app.id)).replies[0].interview).toMatchObject({
      time: "11:30",
      timezone: "America/New_York",
      offset: expect.stringMatching(/^-0[45]:00$/),
    });

    // The own one is kept with the place it was typed for.
    await page.getByRole("button", { name: "Change the time" }).click();
    await time.fill("12:00");
    await elsewhere(page, app.id, {
      reply: { id, interview: at("Europe/Berlin") },
    });
    await keep.click();
    await expect(both).toContainText("12:00 in New York");
    await expect(both).toContainText("09:00 in Berlin");
    await both.getByRole("button", { name: "Keep mine" }).click();
    await expect(page.locator("dialog[open]")).toHaveCount(0);
    expect((await read(page, app.id)).replies[0].interview).toMatchObject({
      time: "12:00",
      timezone: "America/New_York",
    });
  });
});

test("the time that is changed is the one that is shown", async ({ page }) => {
  const app = await make(page, unique("Two talks"), { stage: "applied" });
  await elsewhere(page, app.id, {
    reply: { kind: "interview", interview: { day: localDay(9) } },
  });
  // The one that was agreed last comes first.
  const { replies } = await elsewhere(page, app.id, {
    reply: {
      kind: "interview",
      date: localDay(-1),
      interview: { day: localDay(20) },
    },
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Change the time" }).click();
  const day = dialog(page).getByLabel("Day of the interview");
  await day.fill(localDay(10));
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("Changed the interview time");
  const now = await read(page, app.id);
  expect(replies).toHaveLength(2);
  expect(
    now.replies
      .map(({ interview }: { interview: { day: string } }) => interview.day)
      .sort(),
  ).toEqual([localDay(10), localDay(20)]);
});

test("an offer is accepted with one press, and the others are closed together", async ({
  page,
}) => {
  const app = await make(page, unique("Offer"), { stage: "applied" });
  const other = await make(page, unique("Still waiting"), { stage: "applied" });
  const kept = await make(page, unique("Not closed"), { stage: "applied" });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    reply: {
      kind: "offer",
      note: "A synthetic offer.",
      answer_by: localDay(5),
    },
  });
  await go(page, `applications/${app.id}`);
  await expect(page.getByText("A synthetic offer.").first()).toBeVisible();
  await page.getByRole("button", { name: "I accept it" }).click();
  await expect(slip(page)).toContainText("You took the job at Example Labs.");
  expect((await read(page, app.id)).outcome).toBe("accepted");
  await expect(
    page
      .getByRole("group", { name: "Now", exact: true })
      .locator(":scope > .stack > :first-child"),
  ).toContainText("You took this job");
  await undo(page);
  await expect(page.getByRole("button", { name: "I accept it" })).toBeVisible();
  expect((await read(page, app.id)).stage).toBe("offer");
  await page.getByRole("button", { name: "I accept it" }).click();

  // Nothing closes by itself: all that is ticked, and only after a yes.
  await page.getByRole("button", { name: "Close the others" }).click();
  const others = page.getByRole("dialog", { name: "Close the others" });
  await expect(others).toContainText("Chai only records it.");
  await others
    .getByRole("checkbox", { name: new RegExp(kept.job.title) })
    .uncheck();
  await others
    .getByRole("button", { name: /^Close \d+ applications$/ })
    .click();
  await expect(slip(page)).toContainText(/^Closed \d+ applications/);
  expect((await read(page, other.id)).outcome).toBe("not_pursued");
  expect((await read(page, kept.id)).stage).toBe("applied");
  await undo(page);
  await expect
    .poll(async () => (await read(page, other.id)).stage)
    .toBe("applied");
  expect((await read(page, app.id)).outcome).toBe("accepted");
});

test("closing hundreds says what is known when chai stops answering", async ({
  page,
}) => {
  test.slow();
  const app = await make(page, unique("Taken"), { stage: "applied" });
  await elsewhere(page, app.id, { reply: { kind: "offer" } });
  await elsewhere(page, app.id, { stage: "closed", outcome: "accepted" });
  // 447 others are open. chai closes 200 of them, then nothing comes back.
  const [row] = (await call(page, "/applications?limit=200")).items;
  const many = Array.from({ length: 447 }, (_, index) => ({
    ...row,
    id: `many-${index}`,
    stage: "shortlisted",
    outcome: null,
    job: { ...row.job, company: `Company ${index}` },
  }));
  await page.route(/\/api\/v1\/applications\?/, (route) => {
    const query = new URL(route.request().url()).searchParams;
    const from = Number(query.get("offset") ?? 0);
    const size = Number(query.get("limit") ?? 50);
    return route.fulfill({
      json: {
        items: many.slice(from, from + size),
        total: many.length,
        stage_counts: {},
      },
    });
  });
  const asked: string[][] = [];
  await page.route("**/api/v1/applications/bulk", (route) => {
    const { items } = route.request().postDataJSON();
    asked.push(items.map(({ id }: { id: string }) => id));
    if (asked.length > 1) return route.abort();
    return route.fulfill({
      json: {
        total: items.length,
        succeeded: items.length - 1,
        failed: 1,
        // The first one changed meanwhile.
        items: items.map(({ id }: { id: string }, index: number) => ({
          index,
          id,
          ok: index > 0,
          result: index ? { id, version: 7 } : null,
        })),
      },
    });
  });
  const back: unknown[] = [];
  let offline = true;
  await page.route("**/api/v1/applications/many-*", (route) => {
    if (offline) return route.abort();
    back.push(route.request().postDataJSON());
    return route.fulfill({ json: { version: 8 } });
  });
  await go(page, `applications/${app.id}`);
  await page.reload();
  await page.getByRole("button", { name: "Close the others" }).click();
  await dialog(page)
    .getByRole("button", { name: "Close 447 applications" })
    .click();
  await expect(slip(page)).toContainText(
    "Closed 199 applications. Company 0 could not be changed. " +
      "Chai did not answer for 200 applications, so look before you try again. " +
      "Not tried: 47 applications.",
  );
  expect(asked.map(({ length }) => length)).toEqual([200, 200]);
  await fitsViewport(page);

  // Undo is for those that were closed, and is not lost with the connection.
  await undo(page);
  await expect(slip(page)).toContainText("Could not take back Company 1,");
  offline = false;
  await slip(page).getByRole("button", { name: "Try again" }).click();
  await expect(slip(page)).toContainText("All are as they were.");
  expect(back).toHaveLength(199);
  expect(back[0]).toEqual({ stage: "shortlisted", expected_version: 7 });
});

test("a closed one is opened again, and its CV goes on another desk", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Ended"), CLEAN_CV);
  const other = await make(page, unique("Next one"), { letter: true });
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: (await read(page, app.id)).version,
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  await go(page, `applications/${app.id}`);
  // Both were made a moment ago by somebody else: read all of them again.
  await page.reload();
  await expect(page.getByText("Too far away.").first()).toBeVisible();
  await page
    .getByRole("button", { name: "Use this CV for another job" })
    .click();
  const jobs = page.getByRole("dialog", {
    name: "Use this CV for another job",
  });
  await jobs.getByRole("radio", { name: new RegExp(other.job.title) }).check();
  await jobs.getByRole("button", { name: "Put it there" }).click();
  await expect(page).toHaveURL(new RegExp(`#applications/${other.id}$`));
  await expect(row(page, "CV")).toContainText("Version 1");

  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Open it again" }).click();
  await expect(slip(page)).toContainText("Example Labs is open again.");
  expect((await read(page, app.id)).stage).toBe("shortlisted");
});

test("a file that is no paper is refused with the way out; a dropped PDF is taken", async ({
  page,
}) => {
  const app = await make(page, unique("Dropped"), { letter: true });
  await go(page, `applications/${app.id}`);
  const cv = row(page, "CV");
  // The buttons beside a missing paper leave its name room to be read.
  await expect(cv).toContainText("Not here yet");
  const name = await cv.locator(".grow").boundingBox();
  expect(name?.width).toBeGreaterThan(200);
  await addFile(page, "CV", {
    name: "cv.docx",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("synthetic"),
  });
  await expect(cv).toContainText(
    "cv.docx could not be added. It is not a PDF. In Word, choose File, Save as, PDF",
  );
  expect((await read(page, app.id)).documents_count).toBe(0);

  const files = await page.evaluateHandle(
    (bytes) => {
      const data = new DataTransfer();
      const file = new File([new Uint8Array(bytes)], "cv.pdf", {
        type: "application/pdf",
      });
      data.items.add(file);
      return data;
    },
    [...syntheticPdf(CLEAN_CV)],
  );
  await cv.dispatchEvent("dragover", { dataTransfer: files });
  await expect(cv).toContainText("CV: let go to add this file");
  await cv.dispatchEvent("drop", { dataTransfer: files });
  await expect(slip(page)).toContainText("Added the CV.");
  await expect(cv).toContainText("Version 1");
  await expect(cv).not.toContainText("could not be added");

  // One they do not want is no gap, and can be wanted again.
  await pick(
    page,
    row(page, "CV").getByRole("button", { name: /^More/ }),
    "They do not want one",
  );
  await expect(slip(page)).toContainText("does not want a CV.");
  expect((await read(page, app.id)).required_documents).toEqual(["letter"]);

  // A letter nobody asked for does not stand in the way.
  await row(page, "Letter")
    .getByRole("button", { name: "They do not want one" })
    .click();
  await expect(slip(page)).toContainText("does not want a letter.");
  await expect(visible(page, STAMP)).toBeVisible();
  expect(await read(page, app.id)).toMatchObject({
    ready: true,
    required_documents: [],
  });
});

test("a PDF that is refused leaves the CV that was there in use", async ({
  page,
}) => {
  const app = await make(page, unique("Refused PDF"), { ready: true });
  await go(page, `applications/${app.id}?look=cv`);
  await seeHints(page);
  const broken = {
    name: "new.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("no PDF at all"),
  };
  await addFile(page, "CV", broken);
  await expect(page.getByText("new.pdf was not added.")).toBeVisible();
  const cvs = async () =>
    (await call(page, `/documents?application_id=${app.id}`)).items.filter(
      (item: { kind: string }) => item.kind === "cv",
    ).length;
  expect(await cvs()).toBe(1);
  expect((await read(page, app.id)).ready).toBe(true);

  // Its version cannot be removed either: it is said, also after a reload.
  await page.route("**/api/v1/documents/*", (route) =>
    route.request().method() === "DELETE" ? route.abort() : route.fallback(),
  );
  await addFile(page, "CV", broken);
  const left = page
    .getByRole("alert")
    .filter({ hasText: "Version 2 of your CV is here without its PDF." });
  await expect(left).toContainText("Version 1 is no longer in use.");
  expect((await read(page, app.id)).ready).toBe(false);
  await go(page, `applications/${app.id}`);
  await page.reload();
  await expect(row(page, "CV")).toContainText("Version 2");
  await expect(left).toBeVisible();
  await page.unroute("**/api/v1/documents/*");
  await left.getByRole("button", { name: "Remove version 2" }).click();
  await expect(slip(page)).toContainText("Version 1 is in use again.");
  await expect(visible(page, STAMP)).toBeVisible();
  expect((await read(page, app.id)).ready).toBe(true);
});

test("a PDF whose answer is lost is there, and is not added twice", async ({
  page,
}) => {
  const app = await make(page, unique("Lost answer"), { letter: true });
  await go(page, `applications/${app.id}`);
  await page.route(
    "**/api/v1/transfers*",
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await addFile(page, "CV", pdfFile("cv.pdf", CLEAN_CV));
  await expect(slip(page)).toContainText("Added the CV.");
  await expect(row(page, "CV")).toContainText("Version 1");
  expect((await read(page, app.id)).documents_count).toBe(1);
});

test("an ad without its text says so, and takes it", async ({ page }) => {
  const job = await call(page, "/jobs", "POST", {
    title: unique("No text"),
    company: "Example Labs",
    url: "https://example.org/jobs/no-text",
    location: "Zurich",
  });
  const started = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: job.id }],
  });
  await go(page, `applications/${started.items[0].result.id}`);
  await tab(page, "Job ad");
  await expect(page.getByText("Chai has no text for this ad.")).toBeVisible();
  const paste = page.getByRole("button", { name: "Paste the ad" });
  await paste.click();
  await dialog(page)
    .getByLabel("The text of the ad")
    .fill("Build reliable services with a small team.");
  // Left by mistake, the text is still there.
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Continue pasting" }).click();
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(page.getByRole("region", { name: "Job ad" })).toContainText(
    "Build reliable services",
  );
});

test("Desk opens the last desk, else the most urgent one, else says where to go", async ({
  page,
}) => {
  const app = await make(page, unique("Last desk"));
  await go(page, `applications/${app.id}`);
  await settled(page);
  await go(page, "desk");
  await expect(page).toHaveURL(new RegExp(`#applications/${app.id}$`));
  await page.evaluate(() => localStorage.removeItem("chai-desk"));
  const urgent = await call(page, "/applications?sort=needs&limit=1");
  await go(page, "desk");
  await expect(page).toHaveURL(
    new RegExp(`#applications/${urgent.items[0].id}$`),
  );
  await page.evaluate(() => localStorage.removeItem("chai-desk"));
  await page.route(/\/api\/v1\/applications\?/, (route) =>
    route.fulfill({ json: { items: [], total: 0 } }),
  );
  await go(page, "today");
  await page.reload();
  await go(page, "desk");
  await expect(heading(page)).toHaveText("Your desk is empty");
  await expect(
    page.getByRole("link", { name: "Go to Jobs" }).last(),
  ).toBeVisible();
});

// No test asks an AI: every answer about putting a CV together is invented.
test("chai asks before it sends anything, names the account, and starts", async ({
  page,
}) => {
  const app = await make(page, unique("Written"));
  const shown = await showWriting(page, app.id);
  await showAi(page, { claude: program(), codex: program("signed_out") });
  await go(page, `applications/${app.id}`);
  const previews: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/cv/preview"))
      previews.push(request.postDataJSON().language);
  });
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const may = dialog(page);
  const english = may.getByRole("button", { name: "English", exact: true });
  const german = may.getByRole("button", { name: "German", exact: true });
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await expect(english).toHaveAttribute("aria-pressed", "false");
  await expect(german).toHaveAttribute("aria-pressed", "false");
  await expect(may).toContainText("Choose a language to continue.");
  await expect(allow).toBeDisabled();
  expect(previews).toEqual([]);
  await english.click();
  await expect(may).toContainText("May chai send this to Anthropic?");
  await expect(may).toContainText("signed in as reader@example.org");
  await expect(may).toContainText("1 fact is marked “Ask first”:");
  await may.getByRole("checkbox").check();
  await may.getByText("A wish for this CV").click();
  await may.getByLabel(/bring forward/).fill("My work with customers.");
  await may.getByText("Show the text chai sends").click();
  await expect(
    may.getByRole("group", { name: "The text chai sends" }),
  ).toContainText("Wish: My work with customers.");
  await german.click();
  await expect(german).toHaveAttribute("aria-pressed", "true");
  await expect(may.getByRole("checkbox")).toBeChecked();
  await expect(may.getByLabel(/bring forward/)).toHaveValue(
    "My work with customers.",
  );
  expect(shown.started).toBeNull();
  await allow.click();
  await expect(page).toHaveURL(/look=writing$/);
  await expect(page.locator("[aria-current=step]")).toHaveText(
    "Writing the CV",
  );
  expect(shown.started).not.toHaveProperty("opening");
  expect(shown.started).toMatchObject({
    provider: "claude",
    language: "German",
    account: "reader@example.org",
    ask_ids: ["ask-1"],
    wish: "My work with customers.",
    allow_once: true,
  });
});

test("what stands under In short is read once before it goes to an AI", async ({
  page,
}) => {
  const app = await make(page, unique("In short"));
  const shown = await showWriting(page, app.id);
  await showAi(page, { claude: program() });
  const story = (digest: string, title: string, agreed: boolean) => ({
    digest: digest.repeat(64),
    title,
    organization: "Rollfeld Logistik",
    text: `The story of the ${title}.`,
    agreed,
  });
  const asked: unknown[] = [];
  await page.route(`**/applications/${app.id}/cv/preview*`, (route) => {
    const { language, in_short: said } = route.request().postDataJSON();
    asked.push(said);
    return route.fulfill({
      json: {
        ...PREVIEW,
        language,
        in_short: [
          story("a", "Platform engineer", false),
          story("b", "Tutor", false),
          story("c", "Night porter", true),
        ].map((one) => ({ ...one, goes: said[one.digest] ?? one.agreed })),
      },
    });
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const may = dialog(page);
  await may.getByRole("button", { name: "English", exact: true }).click();
  const tick = (name: RegExp) => may.getByRole("checkbox", { name });
  await expect(
    tick(/“The story of the Platform engineer\.”/),
  ).not.toBeChecked();
  await expect(tick(/Tutor/)).not.toBeChecked();
  // One that was agreed to is not asked about again, and can be taken back.
  await expect(tick(/Night porter/)).toBeHidden();
  await may
    .getByText("What you wrote under “In short”", { exact: true })
    .click();
  await expect(tick(/Night porter/)).toBeChecked();
  await tick(/Night porter/).uncheck();
  await expect(may.locator(".ch-goes")).not.toContainText("In short");
  await tick(/Platform engineer.*“The story/).check();
  await expect(may.locator(".ch-goes")).toContainText("In short");
  await may.getByRole("button", { name: "German", exact: true }).click();
  await expect(tick(/Platform engineer.*“The story/)).toBeChecked();
  const said = { ["a".repeat(64)]: true, ["c".repeat(64)]: false };
  await expect.poll(() => asked.at(-1)).toEqual(said);
  await may.getByRole("button", { name: "Allow and make it" }).click();
  await expect(page).toHaveURL(/look=writing$/);
  expect(shown.started).toMatchObject({ language: "German", in_short: said });
});

test("the CV goes to the AI that checks jobs, and to no other one unasked", async ({
  page,
}) => {
  const app = await make(page, unique("Chosen AI"));
  await showWriting(page, app.id);
  const shown = await showAi(page, {
    claude: program(),
    codex: program("signed_in", { account: "work@example.org" }),
  });
  await showChecks(page, "judging", { harness: "codex" });
  await page.reload();
  await go(page, `applications/${app.id}`);
  const ask = page.getByRole("button", { name: "Let chai put it together" });
  await ask.click();
  const may = dialog(page);
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(may).toContainText("May chai send this to OpenAI?");
  for (const name of [
    /^Claude Code.* Signed in as reader@example\.org/,
    /^Codex.* Signed in as work@example\.org/,
  ])
    await expect(may.getByRole("radio", { name })).toBeVisible();

  shown.codex = program("signed_out");
  await page.reload();
  await ask.click();
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(may).toContainText("Which AI may chai ask?");
  await expect(may).toContainText("Codex is signed out.");
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await expect(allow).toHaveCount(0);
  await expect(
    may.getByRole("radio", { name: "Codex, by OpenAI Found, but signed out" }),
  ).toBeChecked();
  const claude = may.getByRole("radio", {
    name: "Claude Code, by Anthropic Signed in as reader@example.org, Example plan",
  });
  await claude.click();
  await expect(may).toContainText("May chai send this to Anthropic?");
  await expect(claude).toBeFocused();
  await expect(allow).toBeVisible();
});

for (const way of MEANWHILE)
  test(`only what was read is allowed for a CV when ${way.what}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Meanwhile"));
    const shown = await showWriting(page, app.id);
    await allowMeanwhile(
      page,
      way,
      async () => {
        await go(page, `applications/${app.id}`);
        await page
          .getByRole("button", { name: "Let chai put it together" })
          .click();
        await dialog(page)
          .getByRole("button", { name: "English", exact: true })
          .click();
        return dialog(page);
      },
      "Allow and make it",
      () => (shown.started ? [shown.started] : []),
    );
  });

test("a model chosen after the question for a CV was read has to be allowed anew", async ({
  page,
}) => {
  const app = await make(page, unique("Other model"));
  await showWriting(page, app.id);
  await showAi(page, { claude: program() });
  const asked: unknown[] = [];
  await page.route(`**/api/v1/applications/${app.id}/cv`, (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    asked.push(route.request().postDataJSON());
    return route.fulfill({
      status: 409,
      json: { error: { code: "choice_changed", message: "" } },
    });
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const may = dialog(page);
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(may).toContainText("It uses Opus with medium effort");
  await call(page, "/preparation", "PATCH", {
    provider: "claude",
    model: "haiku",
  });
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await allow.click();
  await expect(may).toContainText(
    "Your choice for Claude Code has changed. It uses Haiku with medium effort now.",
  );
  await expect(allow).toHaveCount(0);
  await may.getByRole("button", { name: "Look again" }).click();
  await expect(may).toContainText("It uses Haiku with medium effort. Change");
  await allow.click();
  await expect
    .poll(() => asked)
    .toMatchObject([
      { model: "opus", effort: "medium" },
      { model: "haiku", effort: "medium" },
    ]);
  // Refused again although nothing is another now, it still says why.
  await expect(may).toContainText("The model or the effort has changed");
});

test("a refusal names the AI that was asked, also after another one is picked", async ({
  page,
}) => {
  const app = await make(page, unique("Refused"));
  await showWriting(page, app.id);
  await showAi(page);
  await page.route(`**/api/v1/applications/${app.id}/cv`, (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          status: 409,
          json: { error: { code: "signed_out", message: "" } },
        })
      : route.fallback(),
  );
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const may = dialog(page);
  await may.getByRole("button", { name: "English", exact: true }).click();
  await may.getByRole("radio", { name: /^Claude Code/ }).click();
  await may.getByRole("button", { name: "Allow and make it" }).click();
  await expect(may).toContainText("Claude Code is signed out.");
  await may.getByRole("radio", { name: /^Codex/ }).click();
  await expect(may).toContainText("May chai send this to OpenAI?");
  await expect(may).toContainText("Claude Code is signed out.");
  await expect(may).not.toContainText("Codex is signed out.");
});

test("a program that names no account can still be allowed, and says so", async ({
  page,
}) => {
  const app = await make(page, unique("No account"));
  const shown = await showWriting(page, app.id);
  await showAi(page, {
    codex: program("signed_in", { account: null, plan: null }),
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const may = dialog(page);
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(may).toContainText("May chai send this to OpenAI?");
  await expect(may).toContainText("It uses Sol with medium effort.");
  await expect(may).toContainText(
    "Codex does not show which account is signed in.",
  );
  await expect(may).not.toContainText("signed out");
  await may.getByRole("button", { name: "Allow and make it" }).click();
  await expect(page).toHaveURL(/look=writing$/);
  expect(shown.started).toMatchObject({ provider: "codex", account: null });
});

test("a ready desk has the way to another CV by chai, and says how far it is", async ({
  page,
}) => {
  const app = await make(page, unique("Another"), {
    ready: true,
    texts: { cv: `${CLEAN_CV} Kubernetes`, letter: CLEAN_CV },
  });
  const { items } = await call(page, `/documents?application_id=${app.id}`);
  const { id } = items.find(({ kind }: { kind: string }) => kind === "cv");
  const paper = await call(page, `/documents/${id}`);
  await page.route(`**/api/v1/documents/${id}`, (route) =>
    route.fulfill({
      json: {
        ...paper,
        written_by: "claude",
        checks: [
          {
            code: "email_missing",
            message: "Could not find your email address.",
            line: "",
          },
        ],
      },
    }),
  );
  const shown = await showWriting(page, app.id);
  await showAi(page, { claude: program() });
  await followRun(page, app.id, shown);
  const may = dialog(page);

  // Where the check says to let chai put a new one together, a button does it.
  await check(page, app.id, "cv");
  await seeHints(page);
  await expect(page.getByText(/^To change your contact details/)).toBeVisible();
  await page
    .getByRole("button", { name: "Let chai put a new one together" })
    .click();
  await may.getByRole("button", { name: "Not now" }).click();
  await expect(may).toHaveCount(0);

  await go(page, `applications/${app.id}`);
  const steps = sheet(page, "Send it in three steps");
  await expect(steps).toBeVisible();
  await more(page, "Let chai put a CV together");
  await may.getByRole("button", { name: "English", exact: true }).click();
  await may.getByRole("button", { name: "Allow and make it" }).click();
  await expect(page).toHaveURL(/look=writing$/);
  await page.getByRole("link", { name: "Back to your papers" }).click();
  await expect(steps).toContainText("Chai is putting one together now.");

  shown.now = run(app.id, {
    state: "failed",
    step: null,
    code: "pending_quota",
  });
  await steps.getByRole("button", { name: "See why" }).click();
  // Their own PDF is added where the desk has the button for it.
  await page.getByRole("link", { name: "Add my own PDF" }).click();
  await seeHints(page);
  await expect(
    page.getByRole("button", { name: "Add another PDF" }),
  ).toBeVisible();

  // A new one that waits is decided on before another is started.
  const waits = await proposal(page, app.id);
  shown.now = run(app.id, waits);
  shown.started = null;
  const decide = page.getByRole("button", { name: "Use this CV" });
  await page.reload();
  await seeHints(page);
  await page
    .getByRole("button", { name: "Let chai put a new one together" })
    .click();
  await expect(page).toHaveURL(/look=writing$/);
  await expect(decide).toBeVisible();
  await page.getByRole("link", { name: "Back to your papers" }).click();
  await more(page, "Let chai put a CV together");
  await expect(page).toHaveURL(/look=writing$/);
  await expect(decide).toBeVisible();

  // It can also arrive while the next one is asked for.
  shown.now = run(app.id);
  await go(page, `applications/${app.id}?look=papers`);
  await page.reload();
  await more(page, "Let chai put a CV together");
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(
    may.getByRole("button", { name: "Allow and make it" }),
  ).toBeVisible();
  shown.now = run(app.id, waits);
  await may
    .getByRole("link", { name: "Look at the new version first" })
    .click();
  await expect(may).toHaveCount(0);
  await expect(decide).toBeVisible();
  expect(shown.started).toBeNull();
});

test("a late start forgets only the wish that was sent, and takes nobody along who went on", async ({
  page,
}) => {
  const app = await make(page, unique("Late start"), {
    ready: true,
    texts: { cv: CLEAN_CV, letter: CLEAN_CV },
  });
  const shown = await showWriting(page, app.id);
  await followRun(page, app.id, shown);
  await showAi(page, { claude: program() });
  const may = dialog(page);
  const wish = may.getByLabel(/bring forward/);
  const kept = () =>
    page.evaluate(
      (key) => JSON.parse(localStorage.getItem(key) ?? "null")?.typed.wish,
      `chai-draft:cv-${app.id}`,
    );
  /** Allow it with a wish, and hold the answer back. */
  async function start(words: string) {
    shown.now = null;
    const answer = hold();
    await page.route(`**/api/v1/applications/${app.id}/cv`, async (route) => {
      if (route.request().method() === "POST") await answer.held;
      await route.fallback();
    });
    await more(page, "Let chai put a CV together");
    await may.getByRole("button", { name: "English", exact: true }).click();
    // With a draft it is open already.
    if (!(await kept())) await may.getByText("A wish for this CV").click();
    await wish.fill(words);
    const sent = page.waitForRequest(
      (request) => request.method() === "POST" && /\/cv$/.test(request.url()),
    );
    await may.getByRole("button", { name: "Allow and make it" }).click();
    await sent;
    return answer.release;
  }
  await go(page, `applications/${app.id}?look=papers`);
  await expect(sheet(page, "Send it in three steps")).toBeVisible();

  let release = await start("My work with customers.");
  await may.getByRole("button", { name: "Not now" }).click();
  await more(page, "Let chai put a CV together");
  const english = may.getByRole("button", { name: "English", exact: true });
  await expect(english).toHaveAttribute("aria-pressed", "false");
  await english.click();
  await wish.fill("My work with data.");
  const read = page.waitForResponse(
    (response) =>
      response.request().method() === "GET" &&
      response.url().endsWith(`/applications/${app.id}/cv`),
  );
  release();
  await read;
  await expect(wish).toHaveValue("My work with data.");
  await expect(page).toHaveURL(/look=papers$/);
  await may.getByRole("button", { name: "Not now" }).click();
  await expect(may).toHaveCount(0);
  expect(await kept()).toBe("My work with data.");

  // The same words are forgotten, also from another page, which stays.
  await go(page, `applications/${app.id}?look=papers`);
  await page.reload();
  release = await start("My work with teams.");
  await page.evaluate(() => (location.hash = "today"));
  await expect(page).toHaveURL(/#today$/);
  release();
  await expect.poll(kept).toBeUndefined();
  await expect(page).toHaveURL(/#today$/);
});

/** Collect what the desk shows from now on, however short: a step between, and PDFs. */
const watchDesk = (page: Page) =>
  page.evaluate(() => {
    const seen = new Set<string>();
    const look = () => {
      const text = document.querySelector(".ch-app")!.textContent;
      for (const words of [
        "There is no new version here",
        "You stopped it",
        "Chai is putting one together now",
      ])
        if (text.includes(words)) seen.add(words);
      if (document.querySelector("[data-waiting]")) seen.add("a wait");
      for (const pdf of document.querySelectorAll("object"))
        seen.add(pdf.data.split("/files/")[1].split("/")[0]);
      document.body.dataset.seen = [...seen].join(", ");
    };
    look();
    new MutationObserver(look).observe(document.querySelector(".ch-app")!, {
      childList: true,
      subtree: true,
      characterData: true,
    });
  });

/** Let the application say what its CV run does. Once `refused`, it cannot be read. */
async function followRun(
  page: Page,
  id: string,
  shown: Awaited<ReturnType<typeof showWriting>>,
) {
  const read = { refused: false };
  await page.route(`**/api/v1/applications/${id}`, async (route) => {
    if (read.refused) return route.fulfill({ status: 403, json: {} });
    const response = await route.fetch();
    const { state: last, waiting } = shown.now ?? {};
    const state = last !== "running" && waiting ? "review" : last;
    const writes = state && ["running", "review", "failed"].includes(state);
    await route.fulfill({
      response,
      json: { ...(await response.json()), cv_writing: writes ? state : null },
    });
  });
  return read;
}

for (const state of ["review", "failed", "stopped"] as const) {
  test(`the three steps follow a CV run that ends in ${state}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Three steps"), { ready: true });
    const shown = await showWriting(page, app.id, run(app.id));
    await followRun(page, app.id, shown);
    await page.clock.install();
    await go(page, `applications/${app.id}?look=papers`);
    const steps = sheet(page, "Send it in three steps");
    await expect(steps).toContainText("Chai is putting one together now.");
    await settled(page);
    shown.now =
      state === "review"
        ? await proposal(page, app.id)
        : run(app.id, { state, step: null });
    await page.clock.fastForward(2100);
    if (state === "stopped")
      await expect(steps).not.toContainText(
        "Chai is putting one together now.",
      );
    else
      await expect(
        steps.getByRole("button", {
          name: state === "review" ? "Look at it" : "See why",
        }),
      ).toBeVisible();
  });
}

test("a CV on its way is stopped, and one that failed says why", async ({
  page,
}) => {
  const app = await make(page, unique("Stopped"));
  const shown = await showWriting(page, app.id, run(app.id));
  const read = await followRun(page, app.id, shown);
  let stopped: unknown;
  await page.route(`**/api/v1/applications/${app.id}/cv/stop`, (route) => {
    stopped = route.request().postDataJSON();
    read.refused = true;
    shown.now = run(app.id, { state: "stopped", step: null });
    return route.fulfill({ json: shown.now });
  });
  await go(page, `applications/${app.id}?look=writing`);
  await expect(page.getByText("You can leave this page.")).toBeVisible();
  if (isPhone(page))
    await expect(page.locator("[aria-current=step]")).toBeInViewport({
      ratio: 1,
    });
  await page.waitForLoadState("networkidle");
  await watchDesk(page);
  await page.getByRole("button", { name: "Stop it" }).click();
  await expect(slip(page)).toContainText("Your papers are as they were.");
  await expect(sheet(page, "Your papers")).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute("data-seen", "");
  expect(stopped).toEqual({ run_id: "run-1" });

  read.refused = false;
  shown.now = run(app.id, {
    state: "failed",
    step: null,
    code: "pending_quota",
  });
  await go(page, `applications/${app.id}?look=writing`);
  await page.reload();
  await expect(
    page.getByText("The limit of your plan is reached."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start again" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Add my own PDF" }),
  ).toBeVisible();
});

test("while another CV is made, no place says that something is asked for or that it is ready", async ({
  page,
}) => {
  const title = unique("Another CV");
  const app = await make(page, title, { ready: true });
  const other = await make(page, unique("Beside it"));
  const shown = await showWriting(page, app.id, run(app.id));
  await followRun(page, app.id, shown);
  await page.route("**/api/v1/applications?*", async (route) => {
    const response = await route.fetch();
    const rows = await response.json();
    for (const row of rows.items)
      if (row.id === app.id) row.cv_writing = shown.now?.state;
    await route.fulfill({ response, json: rows });
  });
  const card = page.getByRole("region", { name: "This application" });
  await go(page, `applications/${app.id}`);
  await expect(card).toContainText("In progress");
  await expect(card).toContainText("Next: wait for the new CV");
  // The CV that is here is not the one to send now.
  await go(page, `applications/${app.id}?look=cv`);
  await expect(sheet(page, "CV, version 1")).toBeVisible();
  await expect(card).toContainText("In progress");
  await expect(page.getByText("Ready to send")).toHaveCount(0);
  // Nor are the older papers, on the desk with the steps.
  await go(page, `applications/${app.id}?look=papers`);
  await expect(sheet(page, "Send it in three steps")).toBeVisible();
  await expect(card).toContainText("Next: wait for the new CV");
  await expect(page.getByText(/ready to send|Everything is here/i)).toHaveCount(
    0,
  );
  /** What the menu of another desk and Search say about it. */
  async function elsewhere(menu: string, found: string) {
    await go(page, `applications/${other.id}`);
    await page.getByRole("button", { name: "Change application" }).click();
    await expect(
      page.getByRole("menuitemradio", { name: `${title}. ${menu}` }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await page.getByRole("combobox").fill(title);
    await expect(
      page.getByRole("option").filter({ hasText: title }).first(),
    ).toContainText(found);
    await page.keyboard.press("Escape");
  }
  await elsewhere("In progress", "In progress");

  // One that failed leaves the older CV, which can be sent.
  shown.now = run(app.id, { state: "failed", step: null, code: "timeout" });
  for (const look of ["?look=writing", "?look=cv", ""]) {
    await go(page, `applications/${app.id}${look}`);
    await page.reload();
    await expect(card).toContainText("Ready to send");
    await expect(card).toContainText("The new CV was not made.");
    await expect(card).toContainText("Next: send it.");
  }
  await elsewhere("Ready to send", "Ready");
  shown.now = run(app.id, { state: "stopped", step: null });
  await go(page, `applications/${app.id}?look=writing`);
  await page.reload();
  await expect(sheet(page, "This was stopped")).toBeVisible();
  await expect(card).toContainText("Ready to send");
  await expect(card).toContainText("Next: send it.");
});

test("a CV that was cut off because chai was closed says so and waits", async ({
  page,
}) => {
  const app = await make(page, unique("Cut off"));
  await showWriting(page, app.id, run(app.id));
  let started = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/cv(\/|$)/.test(request.url()))
      started += 1;
  });
  await go(page, `applications/${app.id}?look=writing`);
  await expect(page.getByText("You can leave this page.")).toBeVisible();

  // chai is gone while the page is open: it is not said to run still.
  await page.route(`**/api/v1/applications/${app.id}/cv`, (route) =>
    route.abort(),
  );
  await expect(page.getByText("Chai does not answer.")).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText("You can leave this page.")).toHaveCount(0);

  // It is back, and tells by itself what became of the CV.
  await showWriting(
    page,
    app.id,
    run(app.id, { state: "stopped", step: null, code: "restarted" }),
  );
  await expect(
    page.getByRole("region", { name: "This was interrupted" }),
  ).toBeVisible({ timeout: 20_000 });
  const desk = page.locator(".ch-desk");
  await expect(desk).toContainText("nothing is running now");
  await expect(desk).not.toContainText(/did not work|could not/);
  await expect(page.getByRole("button", { name: "Start again" })).toBeVisible();

  // The papers say it too, with the way there.
  await go(page, `applications/${app.id}`);
  await expect(
    page.getByText("Chai was closed before the new CV was done."),
  ).toBeVisible();
  await page.getByRole("button", { name: "See what to do" }).click();
  await expect(page).toHaveURL(/look=writing$/);
  expect(started).toBe(0);
});

for (const when of ["before opening", "while open", "on confirmation"]) {
  test(`discarding a CV stops when it was used ${when}`, async ({ page }) => {
    const app = await makeCv(page, unique("Keep the CV"), CLEAN_CV);
    const review = await proposal(page, app.id);
    await showWriting(page, app.id, review);
    await page.clock.install();
    const paper = await call(page, "/documents/new");
    let used = when === "before opening";
    let requests = 0;
    await page.route("**/api/v1/documents/new*", async (route) => {
      if (route.request().method() === "DELETE") {
        requests++;
        expect(
          new URL(route.request().url()).searchParams.get("proposed_only"),
        ).toBe("true");
        return route.fulfill({
          status: 409,
          json: { error: { code: "not_proposed" } },
        });
      }
      return route.fulfill({
        json: used
          ? { ...paper, proposed: false, version: paper.version + 1 }
          : paper,
      });
    });
    await go(page, `applications/${app.id}?look=writing`);
    await page.getByRole("button", { name: "Throw it away" }).click();
    const sure = dialog(page);
    const remove = sure.getByRole("button", { name: "Throw it away" });
    if (when === "while open") {
      await expect(remove).toBeEnabled();
      await remove.focus();
      used = true;
      await comeBack(page);
    } else if (when === "on confirmation") await remove.press("Enter");
    await expect(sure.getByRole("alert")).toContainText(
      "no longer waiting for review",
    );
    await expect(sure).not.toContainText("stays your CV");
    await expect(remove).toBeDisabled();
    await expect(sure.locator(":focus")).toHaveCount(1);
    expect(requests).toBe(when === "on confirmation" ? 1 : 0);
    await sure.getByRole("button", { name: "Back" }).click();
    await expect(sure).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "Throw it away" }),
    ).toBeFocused();
  });
}

test("throwing the new CV away closes the window and shows the papers", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Throw it away"), CLEAN_CV);
  const review = await proposal(page, app.id);
  const shown = await showWriting(page, app.id, review);
  const read = await followRun(page, app.id, shown);
  let requests = 0;
  await page.route("**/api/v1/documents/new?*", (route) => {
    requests++;
    read.refused = true;
    shown.now = { ...review, state: "thrown_away" };
    return route.fulfill({ status: 204 });
  });
  await go(page, `applications/${app.id}`);
  await page.getByRole("button", { name: "Throw it away" }).click();
  await dialog(page).getByRole("button", { name: "Throw it away" }).click();
  await expect(slip(page)).toContainText("Threw the new version away.");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await expect(sheet(page, "Your papers")).toBeVisible();
  await expect(page.getByText("A new version waits for you.")).toHaveCount(0);
  await expect(page.locator("body")).not.toBeFocused();
  expect(requests).toBe(1);
});

for (const late of ["application", "CV"])
  test(`a new CV and the desk after it are drawn in one step, with the ${late} read last`, async ({
    page,
  }) => {
    const app = await makeCv(page, unique("One step"), CLEAN_CV, false);
    const { items } = await call(page, `/documents?application_id=${app.id}`);
    const added = await call(page, "/documents", "POST", {
      application_id: app.id,
      kind: "cv",
      title: "CV",
      previous_id: items[0].id,
      pdf: { name: "cv.pdf", size: 1 },
    });
    await attachSource(page, added.id, CLEAN_CV, "cv");
    const { files } = await call(page, `/documents/${added.id}`);
    const pdf = files.find(({ name }: { name: string }) => name === "cv.pdf");
    // A phone shows the PDF in a tab of its own.
    const only = isPhone(page) ? "" : pdf.id;
    const review = { ...(await proposal(page, app.id)), document_id: added.id };
    const shown = await showWriting(
      page,
      app.id,
      run(app.id, { step: "making_pdf" }),
    );
    let used = false;
    /** The read that comes last after "Use this CV". */
    const wait = (read: string) =>
      new Promise((done) => setTimeout(done, used && read === late ? 600 : 0));
    await page.route(`**/api/v1/applications/${app.id}/cv`, async (route) => {
      await wait("CV");
      await route.fallback();
    });
    await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
      const response = await route.fetch();
      const json = {
        ...(await response.json()),
        cv_writing: used ? null : shown.now?.state,
      };
      await wait("application");
      await route.fulfill({ response, json });
    });
    await page.route(
      new RegExp(`/api/v1/documents(\\?|/${added.id}$)`),
      async (route) => {
        const response = await route.fetch();
        const json = await response.json();
        for (const paper of json.items ?? [json])
          if (paper.id === added.id) paper.proposed = !used;
        await route.fulfill({ response, json });
      },
    );
    await page.route(`**/api/v1/documents/${added.id}/use`, (route) => {
      used = true;
      shown.now = null;
      return route.fulfill({ json: { ...added, proposed: false } });
    });

    await go(page, `applications/${app.id}`);
    await expect(page.locator("[aria-current=step]")).toHaveText(
      "Making the PDF",
    );
    await page.waitForLoadState("networkidle");
    await watchDesk(page);
    shown.now = review;
    await expect(
      page.getByRole("heading", { name: "Questions for you" }),
    ).toBeVisible();
    await expect(page.locator("body")).toHaveAttribute("data-seen", only);
    await page.getByRole("button", { name: "Use this CV" }).click();
    await expect(slip(page)).toContainText("Version 2 is your CV");
    await expect(sheet(page, "Send it in three steps")).toBeVisible();
    await page.waitForLoadState("networkidle");
    // Not the version before either.
    await expect(page.locator("body")).toHaveAttribute("data-seen", only);
  });

test("direction controls in the ad cannot turn words around", async ({
  page,
}) => {
  const app = await make(page, unique("Direction"), {
    ready: true,
    posting: "Rust\u202e ABC and Go\u2067.",
  });
  const review = await proposal(page, app.id);
  await showWriting(page, app.id, review);
  await go(page, `applications/${app.id}?look=writing`);
  await chooseSheet(page, "Job ad");
  const ad = page.locator(".job-text").filter({ visible: true });
  await expect(ad).toContainText("Rust� ABC");
  await expect(ad).toContainText("and Go�.");
  // Its headings come below the name of the job.
  await expect(ad.getByRole("heading", { level: 2 })).toHaveText(app.job.title);
});

for (const order of ["fails", "comes late", "comes first"])
  test(`hints wait for the same ad when the CV read ${order}`, async ({
    page,
  }) => {
    const app = await make(page, unique("Two reads"), {
      ready: true,
      posting: "Python and SQL required. Send a cover letter.",
    });
    const review = await proposal(page, app.id);
    await showWriting(page, app.id, review);
    await page.clock.install();
    await go(page, `applications/${app.id}?look=writing`);
    const letter = page.getByText("Ask me for a letter", { exact: true });
    await expect(letter).toBeVisible();
    await chooseSheet(page, "Job ad");
    const ad = page.locator(".job-text");
    await settled(page);

    const first = order === "comes first";
    const job = await call(page, `/jobs/${app.job_id}`, "PATCH", {
      expected_version: app.job.version,
      posting: first
        ? "Python and SQL required. Send a cover letter and certificates."
        : "No Python and SQL required. No letters.",
    });
    const wait = hold();
    const url = `**/api/v1/applications/${app.id}`;
    if (first)
      await page.route(url, async (route) => {
        await wait.held;
        return route.continue();
      });
    await page.route(`${url}/cv`, async (route) => {
      if (order === "fails") return route.fulfill({ status: 409, json: {} });
      if (!first) await wait.held;
      return route.fulfill({
        json: {
          ...review,
          job_content_version: job.content_version,
          ad_changed: !first,
        },
      });
    });
    await comeBack(page);
    try {
      if (!first) await expect(ad).toContainText("No letters.");
      await expect(letter).toHaveCount(0);
    } finally {
      wait.release();
    }
    if (first) {
      await expect(ad).toContainText("and certificates.");
      await expect(letter).toHaveCount(1);
    } else if (order === "comes late") {
      await expect(
        page.getByText("The ad has changed since you started."),
      ).toHaveCount(1);
      await expect(letter).toHaveCount(0);
    }
  });

test("hints need a version and return after a change outside the ad", async ({
  page,
}) => {
  const app = await make(page, unique("Same ad"), {
    ready: true,
    posting: "Python and SQL required. Send a cover letter.",
  });
  const review = await proposal(page, app.id);
  const shown = await showWriting(page, app.id, review);
  await page.route(
    `**/api/v1/applications/${app.id}/cv`,
    (route) =>
      route.fulfill({ json: { ...review, job_content_version: undefined } }),
    { times: 1 },
  );
  await page.clock.install();
  await go(page, `applications/${app.id}?look=writing`);
  await expect(page.getByText("Questions for you")).toBeVisible();
  const letter = page.getByText("Ask me for a letter", { exact: true });
  await expect(letter).toHaveCount(0);
  await settled(page);
  const job = await call(page, `/jobs/${app.job_id}`, "PATCH", {
    expected_version: app.job.version,
    metadata: { workplace_type: "hybrid" },
  });
  expect(job.content_version).toBeGreaterThan(app.job.content_version);
  shown.now = { ...review, job_content_version: job.content_version };
  await comeBack(page);
  await expect(letter).toBeVisible();
});

test("a changed ad has no hints from the old ad", async ({ page }) => {
  const app = await make(page, unique("Changed ad"), {
    ready: true,
    posting: "No Python and SQL required.",
  });
  await showWriting(page, app.id, {
    ...(await proposal(page, app.id)),
    ad_changed: true,
  });
  await go(page, `applications/${app.id}?look=writing`);
  await expect(
    page.getByText("The ad has changed since you started."),
  ).toBeVisible();
  await expect(page.getByText("They also want you to send or do")).toHaveCount(
    0,
  );
  await chooseSheet(page, "Job ad");
  const ad = page.locator(".job-text").filter({ visible: true });
  await expect(ad).toContainText("No Python and SQL required.");
});

for (const [action, method] of [
  [/^Put on my list: copies/, "GET"],
  [/^Ask me for a letter/, "PATCH"],
] as const)
  test(`using the CV waits for a suggestion's ${method} and shows a refusal`, async ({
    page,
  }) => {
    const app = await makeCv(page, unique("Waiting"), CLEAN_CV, false);
    await showWriting(page, app.id, await proposal(page, app.id));
    await go(page, `applications/${app.id}?look=writing`);
    const use = page.getByRole("button", { name: "Use this CV" });
    await expect(use).toBeEnabled();
    await settled(page);
    const wait = hold();
    await page.route(
      `**/api/v1/applications/${app.id}`,
      async (route) => {
        if (route.request().method() !== method) return route.continue();
        await wait.held;
        return route.abort();
      },
      { times: 1 },
    );
    const save = page.getByRole("button", { name: action });
    await save.click();
    try {
      await expect(save).toHaveAttribute("aria-busy", "true");
      await expect(use).toBeDisabled();
    } finally {
      wait.release();
    }
    const alert = page
      .locator("section.stack", { has: save })
      .getByRole("alert");
    await expect(alert).toContainText("Chai did not answer.");
    await expect(alert).toBeVisible();
    await expect(use).toBeEnabled();
  });

test("a suggestion says when the saved item has different words", async ({
  page,
}) => {
  const app = await makeCv(page, unique("New words"), CLEAN_CV, false);
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  const add = page.getByRole("button", { name: /^Put on my list: copies/ });
  await add.click();
  await expect(page.getByText("On your list", { exact: true })).toBeVisible();
  const [item] = (await read(page, app.id)).requirements;
  const changed = await elsewhere(page, app.id, {
    requirements: [{ ...item, text: "Two samples" }],
  });
  await page.reload();
  await add.click();
  await expect(page.getByText("Item changed. Check your list.")).toBeVisible();
  expect((await read(page, app.id)).requirements).toEqual(changed.requirements);
});

test("a suggestion cannot duplicate a new requirement or change a closed application", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Elsewhere"), CLEAN_CV, false);
  await showWriting(page, app.id, await proposal(page, app.id));
  await page.clock.install();
  await go(page, `applications/${app.id}?look=writing`);
  const add = page.getByRole("button", { name: /^Put on my list: copies/ });
  await expect(add).toBeVisible();
  await settled(page);
  const added = await elsewhere(page, app.id, {
    requirements: [
      { text: "copies of your certificates", kind: "other", resolved: true },
    ],
  });
  await add.click();
  await expect(page.getByText("On your list", { exact: true })).toBeVisible();
  expect((await read(page, app.id)).requirements).toEqual(added.requirements);

  const closed = await elsewhere(page, app.id, {
    stage: "closed",
    outcome: "not_pursued",
  });
  await page
    .getByRole("button", { name: /^Put on my list: the reference/ })
    .click();
  await expect(
    page.getByRole("button", { name: /^Put on my list/ }),
  ).toHaveCount(0);
  expect((await read(page, app.id)).version).toBe(closed.version);
});

test("what the ad wants sent goes on the list by one press, and a letter among the papers", async ({
  page,
}) => {
  const app = await make(page, unique("Wanted"));
  const file = await call(page, "/documents", "POST", {
    application_id: app.id,
    kind: "cv",
    title: "CV",
    pdf: { name: "cv.pdf", size: 1 },
  });
  await attachSource(page, file.id, "Synthetic text.", "cv");
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  const wanted = page.locator("section.stack", {
    has: page.getByRole("heading", {
      name: "They also want you to send or do",
    }),
  });
  const item = (words: string) =>
    wanted.getByRole("listitem").filter({ hasText: words });
  const papers = item("“copies of your certificates”");
  const number = item("“the reference number VG-114”");
  const letter = item("They want a letter.");
  await page.getByText("Developer in logistics.", { exact: true }).click();
  const mark = page.getByRole("textbox", { name: "Change this line" });
  await mark.fill("I keep trains running.");

  // chai is not reached at first. Then it is, and only its answer is lost.
  let sent = 0;
  await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
    if (route.request().method() !== "PATCH" || ++sent > 2)
      return route.continue();
    if (sent === 2) await route.fetch();
    return route.abort();
  });
  const put = papers.getByRole("button", { name: /^Put on my list/ });
  await put.focus();
  await page.keyboard.press("Enter");
  await expect(wanted.getByRole("alert")).toContainText("Chai did not answer.");
  await expect(put).toBeFocused();
  expect(await asksOf(page, app.id)).toEqual([]);
  await page.keyboard.press("Enter");
  await expect(papers).toContainText("On your list");
  await expect(papers).toBeFocused();
  await expect(wanted.getByRole("alert")).toHaveCount(0);

  await number.getByRole("button", { name: /^Put on my list/ }).dblclick();
  await expect(number).toContainText("On your list");
  await letter.getByRole("button", { name: /^Ask me for a letter/ }).click();
  await expect(letter).toContainText("On your list");
  await expect(mark).toHaveValue("I keep trains running.");
  const now = await read(page, app.id);
  expect(now.required_documents).toEqual(["cv", "letter"]);
  expect(await asksOf(page, app.id)).toEqual([
    ["copies of your certificates", false, false],
    ["the reference number VG-114", false, false],
  ]);

  await page.reload();
  await expect(wanted.getByText("On your list", { exact: true })).toHaveCount(
    3,
  );
  await expect(wanted.getByRole("button")).toHaveCount(0);
  await go(page, `applications/${app.id}?look=papers`);
  await expect(
    page
      .getByRole("region", { name: "What they ask for" })
      .getByRole("checkbox", { checked: false }),
  ).toHaveCount(2);
  await expect(row(page, "Letter")).toContainText("Not here yet");
});

for (const theme of ["light", "dark"])
  test(`the application page in each stage and its dialogs have no serious accessibility finding (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    // The row of places on a phone lies over whatever the window ends with.
    if (isPhone(page)) await page.setViewportSize({ width: 390, height: 2400 });
    await page.reload();
    test.setTimeout(90000);
    const first = async (query: string) =>
      (await call(page, `/applications?${query}&limit=1`)).items[0].id;
    const quiet = await make(page, unique("Quiet"), {
      stage: "applied",
      appliedDaysAgo: 60,
    });
    const offer = await make(page, unique("Offered"), { stage: "applied" });
    await call(page, `/applications/${offer.id}`, "PATCH", {
      expected_version: offer.version,
      reply: { kind: "offer", note: "A synthetic offer." },
    });
    const pages = [
      ["ready", await first("stage=ready&sort=deadline")],
      ["shortlisted", await first("stage=shortlisted&needs=documents")],
      ["interview", await first("stage=interview&q=Research")],
      ["quiet", quiet.id],
      ["offer", offer.id],
      ["closed", await first("stage=closed&outcome=rejected")],
    ];
    pages.push(["checked", `${pages[0][1]}?look=cv`]);
    // A draft that did not fit on two pages.
    const long = await makeCv(page, unique("Too long"), CLEAN_CV);
    await showWriting(page, long.id, {
      ...(await proposal(page, long.id)),
      state: "failed",
      code: "too_long",
      document_id: null,
    });
    pages.push(["new CV", `${long.id}?look=writing`]);
    for (const [, id] of pages) {
      await go(page, `applications/${id}`);
      await expect(page.locator("[data-waiting]")).toHaveCount(0);
      await settled(page);
      expect(await axe(page)).toEqual([]);
    }
    // One of the slips of the ready desk.
    await go(page, `applications/${pages[0][1]}`);
    await more(page, "Fix the status");
    await expect(page.locator("dialog[open]")).toBeVisible();
    expect(await axe(page)).toEqual([]);
    await page.keyboard.press("Escape");
    // A stamp's slip, and the versions of a paper.
    await go(page, `applications/${pages[2][1]}`);
    await showControls(page);
    await page
      .getByRole("group", { name: "Stamp it" })
      .getByRole("button", { name: "Offer" })
      .click();
    await expect(page.locator("dialog[open]")).toBeVisible();
    expect(await axe(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await go(page, `applications/${pages[1][1]}`);
    await more(page, "Which papers they want");
    await expect(page.locator("dialog[open]")).toBeVisible();
    expect(await axe(page)).toEqual([]);
  });

/** One visit to a tab, also when the step and the tab both name the CV. */
const chooseSheet = (page: Page, name: string) =>
  page.getByRole("tab", { name, exact: true }).click();

test("visited sheets keep the open note and Undo brings its editor back", async ({
  page,
}) => {
  const app = await make(page, unique("Keep my place"));
  await call(page, `/jobs/${app.job_id}/notes`, "POST", {
    application_id: app.id,
    body: "Which days are on site? ".repeat(20) + "Ask Andrea.",
  });
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "Notes");
  await page.getByText("Read it all").click();
  await page.getByRole("button", { name: "Add a note" }).click();
  const note = dialog(page).getByLabel("Your note");
  await note.fill("Ask about travel.");
  await dialog(page).getByRole("button", { name: "Cancel" }).click();
  await chooseSheet(page, "Job ad");
  await expect(page.getByRole("button", { name: "Add a note" })).toHaveCount(0);
  await undo(page);
  await expect(note).toHaveValue("Ask about travel.");
  await page.keyboard.press("Escape");
  const ending = page.getByText(/Ask Andrea\.$/);
  await expect(ending).toBeVisible();
  await page.getByRole("button", { name: "Add a note" }).click();
  await note.fill("They work on site on Fridays.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(page.getByText("They work on site on Fridays.")).toBeVisible();
  await expect(ending).toBeVisible();
});

test("a PDF chai could not read opens only on request", async ({ page }) => {
  const app = await make(page, unique("Damaged"));
  await addCvVersion(page, app.id, Buffer.from("%PDF-1.4\n"));
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "CV");
  const cv = sheet(page, "CV");
  await expect(cv.getByText("Chai could not read this PDF.")).toBeVisible();
  await expect(cv.locator("object")).toHaveCount(0);
  const name = "Show it large: CV, version 1";
  if (isPhone(page)) {
    await expect(cv.getByRole("link", { name })).toHaveAttribute(
      "target",
      "_blank",
    );
  } else {
    await cv.getByRole("button", { name }).click();
    await expect(dialog(page).locator("object")).toBeVisible();
  }
});

test("the page of a PDF stays white until its viewer has drawn it", async ({
  page,
}) => {
  const app = await make(page, unique("White paper"));
  await addCvVersion(page, app.id, syntheticPdf("Alex Example", "Training"));
  const file = hold();
  await page.route("**/files/*/content", async (route) => {
    await file.held;
    await route.continue();
  });
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "CV");
  const viewer = page.locator("object:visible");
  await expect(viewer).toHaveCSS("opacity", "0");
  // Some viewers never say that they have loaded.
  await expect(viewer).toHaveCSS("opacity", "1");
  // The next page has a viewer of its own.
  await page.getByRole("button", { name: "Show page 2" }).click();
  await expect(viewer).toHaveCSS("opacity", "0");
  await viewer.evaluate((box) => box.dispatchEvent(new Event("load")));
  await expect(viewer).not.toHaveClass(/desk-opening/);
  await expect(viewer).toHaveCSS("opacity", "1");
  file.release();
});

test("visited sheets keep a PDF and the view chosen for it", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Read twice"), CLEAN_CV);
  // Count actual network requests. Chrome also reports the viewer's navigation.
  let requests = 0;
  await page.route("**/files/*/content", (route) => {
    requests++;
    return route.continue();
  });
  await go(page, `applications/${app.id}`);
  await chooseSheet(page, "CV");
  const viewer = page.locator("object:visible");
  await expect(viewer).toHaveCount(1);
  const object = await viewer.elementHandle();
  await expect.poll(() => requests).toBe(1);
  await chooseSheet(page, "Job ad");
  await expect(viewer).toHaveCount(0);
  await chooseSheet(page, "CV");
  await settled(page);
  expect(await object!.evaluate((box) => box.isConnected)).toBe(true);
  expect(requests).toBe(1);
  await page.getByRole("button", { name: "Text", exact: true }).click();
  await chooseSheet(page, "Job ad");
  await chooseSheet(page, "CV");
  const text = page.getByRole("group", { name: "Text: CV" });
  await expect(text).toBeVisible();
  await tab(page, "Papers");
  await page.getByRole("link", { name: "Look at your CV" }).click();
  await page.getByRole("link", { name: "Back to your papers" }).first().click();
  await tab(page, "CV");
  await expect(text).toBeVisible();
});

test("visited sheets follow the keyboard across a change of width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const app = await makeCv(page, unique("Focus"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await page.getByText("Developer in logistics.", { exact: true }).click();
  await chooseSheet(page, "Job ad");
  const lines = page.getByRole("textbox", { name: "Change this line" });
  await lines.fill("Still typing");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(lines).toBeFocused();
  await expect(page.getByRole("tab", { selected: true })).toHaveText("Changes");
  await chooseSheet(page, "Notes");
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(page.getByRole("tab", { name: "Notes" })).toBeFocused();
    await expect(page.getByRole("tabpanel")).toHaveCount(1);
    await expect(page.getByRole("tabpanel")).toHaveAccessibleName("Notes");
  }
});

test("visited sheets survive a missing notes script and let the reader try again", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Offline notes"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await page.getByText("Developer in logistics.", { exact: true }).click();
  const mark = page.getByRole("textbox", { name: "Change this line" });
  await mark.fill("I keep trains running.");
  await page.route("**/assets/Past-*.js", (route) => route.abort());
  await page.route("**/health", (route) => route.abort());
  await chooseSheet(page, "Notes");
  const retry = sheet(page, "Notes").getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  await page.unroute("**/assets/Past-*.js");
  await page.unroute("**/health");
  await retry.click();
  await expect(page.getByRole("button", { name: "Add a note" })).toBeVisible();
  await tab(page, "Changes");
  await expect(mark).toHaveValue("I keep trains running.");
});

test("visited sheets let a note finish while the new version loads", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Delay"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  let viewers = 0;
  await page.route("**/files/*/content", (route) => {
    viewers++;
    return route.continue();
  });
  const gate = hold();
  await page.route("**/assets/NewVersion-*.js", async (route) => {
    await gate.held;
    await route.continue();
  });
  const script = page.waitForRequest("**/assets/NewVersion-*.js");
  await go(page, `applications/${app.id}?look=writing`);
  await script;
  await tab(page, "CV");
  await chooseSheet(page, "Notes");
  await page.getByRole("button", { name: "Add a note" }).click();
  const note = dialog(page).getByLabel("Your note");
  await note.fill("What about travel?");
  gate.release();
  await settled(page);
  expect(viewers).toBe(0);
  await expect(note).toBeFocused();
  await page.keyboard.press("Escape");
  await chooseSheet(page, "CV");
  await expect.poll(() => viewers).toBe(1);
  await tab(page, "Changes");
  await expect(page.getByText("Questions for you")).toBeVisible();
});

test("visited sheets offer a failed revision again beside the decision", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Retry"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  let refused = true;
  await page.route("**/api/v1/documents/new", (route) =>
    refused ? route.fulfill({ status: 403, json: {} }) : route.fallback(),
  );
  await page.clock.install();
  await go(page, `applications/${app.id}?look=writing`);
  await expect(
    page.getByRole("button", { name: "Use this CV" }),
  ).toBeDisabled();
  // Asking how far the CV is must not take the button away.
  const again = sheet(page, "CV").getByRole("button", { name: "Try again" });
  await again.focus();
  const asked = page.waitForResponse(`**/api/v1/applications/${app.id}/cv`);
  await poll(page);
  await asked;
  await settled(page);
  await expect(again).toBeFocused();
  refused = false;
  await again.click();
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
});

test("visited sheets keep the field above the dock in a low window", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 480 });
  const app = await makeCv(page, unique("Large"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await largeType(page);
  const fold = page
    .locator("summary")
    .filter({ hasText: "Developer in logistics." });
  await fold.click();
  const field = page.getByRole("textbox", { name: "Change this line" });
  for (const height of [480, 550]) {
    await page.setViewportSize({ width: 320, height });
    await fold.focus();
    await fold.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await page.keyboard.press("Tab");
    await expect(field).toBeFocused();
    await page.keyboard.press("Control+a");
    await page.keyboard.type("One\nTwo\nThree");
    const box = await field.boundingBox();
    for (const bar of [".thumb", ".ch-dock"])
      expect(box!.y + box!.height).toBeLessThanOrEqual(
        (await page.locator(bar).boundingBox())!.y,
      );
  }
});

test("papers arriving during a press on Notes keep the chosen sheet", async ({
  page,
  browserName,
}) => {
  const app = await make(page, unique("Late papers"), { ready: true });
  const papers = hold();
  const fetched = hold();
  await page.route(
    `**/api/v1/documents?application_id=${app.id}*`,
    async (route) => {
      const response = await route.fetch();
      fetched.release();
      await papers.held;
      await route.fulfill({ response });
    },
  );
  await showWriting(page, app.id, run(app.id));
  await go(page, `applications/${app.id}?look=writing`);
  const notes = page.getByRole("tab", { name: "Notes" });
  // Hold the answer in transit without counting the server's work as part of the press.
  await fetched.held;
  await notes.hover();
  const touch =
    isPhone(page) && browserName === "chromium"
      ? await page.context().newCDPSession(page)
      : null;
  const box = (await notes.boundingBox())!;
  if (touch)
    await touch.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: box.x + box.width / 2, y: box.y + box.height / 2 }],
    });
  else await page.mouse.down();
  const revision = page.waitForRequest("**/api/v1/documents/*");
  papers.release();
  await revision;
  if (touch)
    await touch.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [],
    });
  else await page.mouse.up();
  await expect(notes).toHaveAttribute("aria-selected", "true");
  await expect(
    page.getByRole("tab", { name: "CV", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Add a note" })).toBeVisible();
});

test("the application count arriving during a press keeps Add a note in place", async ({
  page,
}) => {
  const app = await make(page, unique("Count"), { ready: true });
  const list = hold();
  await page.route("**/api/v1/applications?sort=oldest*", async (route) => {
    await list.held;
    return route.continue();
  });
  await showWriting(page, app.id, run(app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await page.reload();
  await chooseSheet(page, "Notes");
  const add = page.getByRole("button", { name: "Add a note" });
  await add.hover({ position: { x: 12, y: 10 } });
  await expect(page.locator(".sillrow strong")).toBeEmpty();
  await page.mouse.down();
  list.release();
  await expect(page.locator(".sillrow strong")).toHaveText(
    /Application \d+ of \d+/,
  );
  await page.mouse.up();
  await expect(dialog(page).getByLabel("Your note")).toBeVisible();
});

for (const change of ["the CV fails", "the application changes elsewhere"]) {
  test(`visited sheets protect a note when ${change}`, async ({ page }) => {
    const app = await make(page, unique("Polling"), { ready: true });
    await page.clock.install();
    let status = "running";
    await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: { ...(await response.json()), cv_writing: status },
      });
    });
    const shown = await showWriting(page, app.id, run(app.id));
    await go(page, `applications/${app.id}`);
    await chooseSheet(page, "Notes");
    await page.getByRole("button", { name: "Add a note" }).click();
    const note = dialog(page).getByLabel("Your note");
    await note.fill("Still writing.");
    if (change === "the application changes elsewhere") {
      await call(page, `/applications/${app.id}`, "PATCH", {
        expected_version: app.version,
        stage: "applied",
        applied_at: new Date().toISOString(),
      });
    } else {
      status = "failed";
      shown.now = run(app.id, {
        state: "failed",
        code: "pending_quota",
        step: null,
      });
    }
    await polled(page);
    await settled(page);
    await expect(note).toBeFocused();
    await expect(note).toHaveValue("Still writing.");
    await page.keyboard.press("Escape");
    if (change === "the application changes elsewhere")
      await expect(page.getByText(/You sent it on/).first()).toBeVisible();
    else {
      await expect(sheet(page, "This did not work")).toBeVisible();
      await chooseSheet(page, "Notes");
      await polled(page);
      await expect(sheet(page, "Notes and history")).toBeVisible();
    }
  });
}

test("the open desk follows another run even between two reviews", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Another run"), CLEAN_CV);
  await page.clock.install();
  const review = await proposal(page, app.id);
  const shown = await showWriting(page, app.id, run(app.id));
  await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), cv_writing: shown.now?.state },
    });
  });
  await go(page, `applications/${app.id}`);
  await expect(page.getByText("You can leave this page.")).toBeVisible();
  shown.now = run(app.id, {
    state: "failed",
    code: "pending_quota",
    step: null,
  });
  await page.clock.fastForward(2100);
  await expect(sheet(page, "This did not work")).toBeVisible();
  await settled(page);
  shown.now = run(app.id, { id: "run-2" });
  await page.clock.fastForward(5000);
  await settled(page);
  await expect(sheet(page, "This did not work")).toBeVisible();
  await polled(page);
  await expect(page.getByText("You can leave this page.")).toBeVisible();
  shown.now = { ...review, id: "run-2" };
  await page.clock.fastForward(2100);
  await expect(page.getByText("Questions for you")).toBeVisible();
  await chooseSheet(page, "Notes");
  await settled(page);
  const back = page.getByRole("link", { name: "Back to your papers" });
  await back.focus();
  shown.now = {
    ...(await proposal(page, app.id, "next")),
    id: "run-3",
    ad_changed: true,
  };
  await polled(page);
  await expect(
    page.getByText("The ad has changed since you started."),
  ).toBeVisible();
  await expect(back).toBeFocused();
  await chooseSheet(page, "Notes");
  await polled(page);
  await settled(page);
  await expect(sheet(page, "Notes and history")).toBeVisible();
});

test("the open desk holds unsaved edits until the person switches reviews", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Keep my edits"), CLEAN_CV);
  await page.clock.install();
  const shown = await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await page.getByText("Developer in logistics.", { exact: true }).click();
  const field = page.getByRole("textbox", { name: "Change this line" });
  await field.fill("I keep trains running.");
  await settled(page);
  const back = page.getByRole("link", { name: "Back to your papers" });
  await back.focus();
  shown.now = {
    ...(await proposal(page, app.id, "next")),
    id: "run-2",
  };
  await polled(page);
  await settled(page);
  await expect(field).toHaveValue("I keep trains running.");
  await expect(back).toBeFocused();
  await expect(page.getByText("A newer CV is ready.")).toBeVisible();
  const switchReview = page.getByRole("button", {
    name: "Discard my changes and continue",
  });
  await switchReview.click();
  await expect(switchReview).toHaveCount(0);
  await page.getByText("Developer in logistics.", { exact: true }).click();
  await expect(field).toHaveValue("Developer in logistics.");
});

for (const state of ["used", "thrown_away"] as const) {
  test(`the open desk holds unsaved edits when the proposal is ${state.replace("_", " ")} elsewhere`, async ({
    page,
  }) => {
    const app = await makeCv(page, unique("Keep the old review"), CLEAN_CV);
    await page.clock.install();
    const review = await proposal(page, app.id);
    const shown = await showWriting(page, app.id, review);
    await page.route(`**/api/v1/applications/${app.id}`, async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        json: {
          ...(await response.json()),
          cv_writing: shown.now?.state === "review" ? "review" : null,
        },
      });
    });
    await go(page, `applications/${app.id}`);
    await page.getByText("Developer in logistics.", { exact: true }).click();
    const mark = page.getByRole("textbox", { name: "Change this line" });
    await mark.fill("I keep trains running.");
    shown.now = { ...review, state };
    await polled(page);
    await settled(page);
    await expect(mark).toHaveValue("I keep trains running.");
    await expect(page.getByText(/This review is out of date/)).toBeVisible();
    await expect(page.getByText("New version to look at")).toHaveCount(0);
    await page
      .getByRole("button", { name: "Discard my changes and continue" })
      .click();
    await expect(sheet(page, "Your papers")).toBeVisible();
    await expect(mark).toHaveCount(0);
  });
}

test("the open desk moves tab focus with an arriving result", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Tab focus"), CLEAN_CV);
  const shown = await showWriting(page, app.id, run(app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await chooseSheet(page, "Notes");
  await expect(page.getByRole("tab", { name: "Notes" })).toBeFocused();
  shown.now = await proposal(page, app.id);
  await expect(page.getByText("Questions for you")).toBeVisible();
  const selected = page.getByRole("tab", { selected: true });
  await expect(selected).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(selected).toHaveText(isPhone(page) ? "Job ad" : "Notes");
});

test("the open desk can retry the review script from the CV tab", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Missing review"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  const module = "**/assets/NewVersion-*.js";
  const gate = hold();
  await page.route(module, async (route) => {
    await gate.held;
    await route.abort();
  });
  const script = page.waitForRequest(module);
  await go(page, `applications/${app.id}?look=writing`);
  await script;
  await chooseSheet(page, "CV");
  const preview = page
    .getByRole("tabpanel")
    .getByRole("region", { name: "CV", exact: true });
  await expect(preview.getByRole("status")).toHaveText("Opening it");
  gate.release();
  const retry = preview.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  await page.unroute(module);
  await retry.click();
  await expect(sheet(page, "As it will look")).toBeVisible();
  await expect(
    page.getByRole("tab", { name: "CV", exact: true }),
  ).toBeFocused();
  await tab(page, "Changes");
  await expect(page.getByText("Questions for you")).toBeVisible();
});

test("the open desk keeps an edited line when the note editor cannot load", async ({
  page,
}) => {
  const app = await makeCv(page, unique("Missing editor"), CLEAN_CV);
  await showWriting(page, app.id, await proposal(page, app.id));
  await go(page, `applications/${app.id}?look=writing`);
  await page.getByText("Developer in logistics.", { exact: true }).click();
  const mark = page.getByRole("textbox", { name: "Change this line" });
  await mark.fill("I keep trains running.");
  await chooseSheet(page, "Notes");
  const module = "**/assets/WriteNote-*.js";
  await page.route(module, (route) => route.abort());
  await page.route("**/health", (route) => route.abort());
  await page.getByRole("button", { name: "Add a note" }).click();
  const retry = sheet(page, "Notes and history").getByRole("button", {
    name: "Try again",
  });
  await expect(retry).toBeVisible();
  await page.unroute(module);
  await page.unroute("**/health");
  await retry.click();
  await expect(dialog(page).getByLabel("Your note")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Add a note" })).toBeFocused();
  await tab(page, "Changes");
  await expect(mark).toHaveValue("I keep trains running.");
});

test("the open desk keeps the pasted ad when another window supplies it", async ({
  page,
}) => {
  const app = await make(page, unique("Other ad"), {
    posting: "",
    url: "https://example.org/hiring",
  });
  await page.clock.install();
  await go(page, `applications/${app.id}`);
  await tab(page, "Job ad");
  await page.getByRole("button", { name: "Paste the ad" }).click();
  const typed = dialog(page).getByLabel("The text of the ad");
  await typed.fill("Build railway maps.");
  const job = await call(page, `/jobs/${app.job_id}`);
  await call(page, `/jobs/${app.job_id}`, "PATCH", {
    expected_version: job.version,
    posting: "Draw coastal paths.",
  });
  await polled(page);
  await settled(page);
  await expect(typed).toBeFocused();
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Draw coastal paths.");
  await expect(both).toContainText("Build railway maps.");
  await page.keyboard.press("Escape");
  await expect(typed).toHaveValue("Build railway maps.");
  await page.keyboard.press("Escape");
  const resume = page.getByRole("button", { name: "Continue pasting" });
  await expect(resume).toBeVisible();
  await page.reload();
  await tab(page, "Job ad");
  await resume.click();
  await expect(typed).toHaveValue("Build railway maps.");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(both).toContainText("Draw coastal paths.");
  await both.getByRole("button", { name: "Take the other one" }).click();
  await page.keyboard.press("Escape");
  await expect(resume).toHaveCount(0);
  await expect(sheet(page, "Job ad")).toContainText("Draw coastal paths.");
});

for (const part of [
  "OneMore",
  "EditQuestion",
  "Answering",
  "PastePosting",
  "Permission",
  "Slips",
  "Versions",
]) {
  test(`the open desk offers a retry for a missing ${part} script`, async ({
    page,
  }) => {
    const app =
      part === "Versions"
        ? await makeCv(page, unique(part), CLEAN_CV)
        : await make(page, unique(part), {
            posting: "",
            url: "https://example.org/hiring",
          });
    if (part === "Answering")
      await call(page, `/applications/${app.id}`, "PATCH", {
        expected_version: app.version,
        questions: [{ id: "shift", label: "Preferred shift" }],
      });
    await go(page, `applications/${app.id}`);
    await expect(sheet(page, "Your papers")).toBeVisible();
    const module = `**/assets/${part}-*.js`;
    await page.route(module, (route) => route.abort());
    await page.route("**/health", (route) => route.abort());
    if (part === "OneMore") await more(page, "Add a requirement");
    if (part === "EditQuestion")
      await page.getByRole("button", { name: "Add a question" }).click();
    if (part === "Slips") await more(page, "Deadline and priority");
    if (part === "Answering")
      await page
        .getByRole("button", { name: "Write it: Preferred shift" })
        .click();
    if (part === "PastePosting") {
      await tab(page, "Job ad");
      await page.getByRole("button", { name: "Paste the ad" }).click();
    }
    if (part === "Permission")
      await page
        .getByRole("button", { name: "Let chai put it together" })
        .click();
    if (part === "Versions")
      await pick(
        page,
        row(page, "CV").getByRole("button", { name: "More for your CV" }),
        "Remove version 1",
      );
    const retry = page
      .getByRole("main")
      .getByRole("button", { name: "Try again" });
    await expect(retry).toBeVisible();
    await expect(page.getByRole("tablist")).toBeVisible();
    await page.unroute(module);
    await page.unroute("**/health");
    await retry.click();
    if (part === "OneMore")
      await expect(page.getByLabel("What else do they ask for?")).toBeFocused();
    else await expect(dialog(page)).toBeVisible();
  });
}
