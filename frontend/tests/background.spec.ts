import { test, expect, type Locator, type Page } from "./fixtures";
import {
  offerReading,
  JUNIOR,
  SENIOR,
  changeEntry,
  editEntry,
  keep,
  slip,
  review,
  entryByTitle,
  linesOf,
} from "./cv";
import { program, readWhatGoes, showAi, turnOn, whatGoes } from "./matching";
import {
  call,
  describeSearch,
  findings,
  fitsViewport,
  go,
  isPhone,
  judgedJobs,
} from "./session";

// What the AI may know of the person: Profile without its name fields, one press away.

// Profile can cache the harness list before Settings opens.
test.beforeEach(async ({ page }) => {
  await showAi(page, { claude: program() });
});

/** Open the job check settings. */
async function open(page: Page) {
  await go(page, "settings?section=preparation");
}
/** The button that keeps the ticks. */
const save = (page: Page) =>
  whatGoes(page).getByRole("button", { name: "Save" });

test("a line that is unticked stays out, before checks start and after", async ({
  page,
}) => {
  await open(page);
  const sheet = await readWhatGoes(page);
  await expect(sheet).toContainText(
    "This is the text chai sends. Chai leaves out the name and contacts from your profile, and the fields with your employers and schools.",
  );
  await expect(sheet).toContainText(
    "Unchanged lines from imports without AI can go unchecked, a job only with its employer.",
  );
  // Only the person reads the names of what waits for a check.
  const text = sheet
    .locator(".ch-note")
    .filter({ has: page.getByRole("checkbox") });
  await expect(text).toContainText(SENIOR);
  await expect(text).not.toContainText("Example Labs");
  await expect(sheet).toContainText(
    "It goes to Anthropic, as reader@example.org, with each ad that Claude Code checks. Claude Code adds the email address of your account.",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  const line = sheet.getByRole("checkbox", { name: /40 million/ });
  await expect(save(page)).toHaveCount(0);
  await line.uncheck();
  await save(page).click();
  await expect(sheet).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "See what goes" }),
  ).toBeFocused();
  expect((await call(page, "/career/background")).text).not.toContain(
    "40 million",
  );
  // Your profile keeps it.
  expect(JSON.stringify(await call(page, "/career/highlights"))).toContain(
    "40 million",
  );
  await turnOn(page);
  await readWhatGoes(page);
  await expect(line).not.toBeChecked();
  await line.check();
  await save(page).click();
  await expect(sheet).toHaveCount(0);
  expect((await call(page, "/career/background")).text).toContain("40 million");
  expect((await call(page, "/matching")).enabled).toBe(true);
});

test("a fact that changed while the sheet was open is read again", async ({
  page,
}) => {
  await open(page);
  const put = async (text: string) => {
    const { sections } = await call(page, "/preferences");
    await call(page, "/preferences/facts", "PUT", {
      expected_version: sections.find(
        (one: { section: string }) => one.section === "facts",
      ).version,
      items: [{ text }],
    });
  };
  await put("I need a work permit.");
  const sheet = await readWhatGoes(page);
  await sheet.getByRole("checkbox", { name: "I need a work permit." }).check();
  await put("I have a work permit.");
  const { version } = await call(page, "/matching");
  await save(page).click();
  await expect(page.locator(".ch-slip")).toContainText(
    "Your Facts about me changed. Read them again.",
  );
  await expect(
    sheet.getByRole("checkbox", { name: "I have a work permit." }),
  ).not.toBeChecked();
  await expect(save(page)).toHaveCount(0);
  expect((await call(page, "/matching")).version).toBe(version);
});

/** A search that names an employer, and a decision with its reason. */
async function describe(page: Page) {
  await judgedJobs(page, "Names");
  await describeSearch(page, {
    looking_for: ["Quiet work"],
    ruled_out: ["No more work at Birkensteg GmbH"],
  });
  await putAside(page);
}
/** Put a job aside that the AI found fitting. */
async function putAside(page: Page) {
  const { items } = await call(page, "/jobs?verdict=relevant&limit=1");
  await call(page, "/jobs/triage", "POST", {
    items: [
      {
        job_id: items[0].id,
        to: "dismissed",
        reason: "Too close to Birkensteg",
      },
    ],
  });
}

test("what a person wrote stands there word for word", async ({ page }) => {
  await page.goto("/health");
  await describe(page);
  await open(page);
  await readWhatGoes(page);
  const sheet = whatGoes(page);
  await expect(sheet).toContainText(
    "This goes as you wrote it, with the names in it. A company name stays even when it looks like a link, such as Example.org. Chai takes out your own name and contacts, and the phone numbers, email addresses and links that it recognizes. What you write later goes too, including why you put a job aside. Chai does not show it to you again.",
  );
  await expect(
    sheet.getByText("No more work at Birkensteg GmbH", { exact: true }),
  ).toBeVisible();
  await expect(sheet).toContainText(
    "you put it aside: Too close to Birkensteg",
  );
  expect(await findings(page)).toEqual([]);
});

test("the sheet works with the keyboard alone and on a narrow screen", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/health");
  await describe(page);
  await open(page);
  const opens = page.getByRole("button", { name: "See what goes" });
  await opens.focus();
  await page.keyboard.press("Enter");
  const sheet = whatGoes(page);
  const line = sheet.getByRole("checkbox", { name: /40 million/ });
  await expect(line).toBeVisible();
  await fitsViewport(page);
  /** Go on with Tab, always within the sheet, until this has the focus. */
  const tabTo = async (target: Locator) => {
    for (let step = 0; step < 60; step++) {
      await page.keyboard.press("Tab");
      await expect(sheet.locator(":focus")).toHaveCount(1);
      if (await target.evaluate((it) => it === document.activeElement)) return;
    }
    throw new Error("Tab does not reach it");
  };
  await tabTo(line);
  await expect(line).toBeInViewport();
  await page.keyboard.press("Space");
  await expect(line).not.toBeChecked();
  await tabTo(save(page));
  await expect(save(page)).toBeInViewport();
  expect(await findings(page)).toEqual([]);
  // Closed with a key, nothing is kept and the reading goes on where it was.
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(opens).toBeFocused();
  expect((await call(page, "/matching")).version).toBe(0);
  await page.keyboard.press("Enter");
  await expect(line).toBeChecked();
});

test("job checks leave out edited work until the person confirms it", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Senior test engineer";
  await call(page, "/career/import", "POST", {
    entries: [
      {
        title,
        organization: "Cloud Pebble",
        dates: { kind: "period", start: "2001-01", end: "2001-12" },
      },
    ],
  });
  await go(page, "profile");
  const job = page.getByRole("article", { name: title });
  const yes = (inHere: Locator) =>
    inHere.getByRole("button", { name: "Yes, it is true" });
  await expect(job).toBeVisible();
  await expect(yes(job)).toHaveCount(0);
  const edit = await editEntry(page, title);
  await edit.getByLabel("In short").fill("Tested the first release.");
  await keep(page);
  const saved = slip(page, title);
  const why =
    "Job checks can use this job only after you check it. Until then your totals leave the job out.";
  await expect(saved).toContainText(why);
  await expect(job).toContainText(why);
  await yes(saved).click();
  await expect(yes(job)).toHaveCount(0);
  expect((await call(page, "/career/background")).text).toContain(
    "Tested the first release.",
  );
  await review(page, "entry", await entryByTitle(page, title), {
    verified: false,
  });
  await page.reload();
  await yes(job).click();
  await expect(yes(job)).toHaveCount(0);
  await expect
    .poll(async () => (await entryByTitle(page, title)).verified)
    .toBe(true);
  await review(page, "entry", await entryByTitle(page, title), {
    verified: false,
  });
  await open(page);
  const sheet = await readWhatGoes(page);
  const left = sheet.getByRole("article", { name: title });
  await expect(left).toContainText("Tested the first release.");
  await expect(sheet).toContainText("The totals leave out");
  await fitsViewport(page);
  const line = sheet.getByRole("checkbox", { name: /40 million/ });
  let release = () => {};
  const wait = new Promise<void>((done) => (release = done));
  await page.route("**/api/v1/career/review", async (route) => {
    await wait;
    await route.continue();
  });
  await yes(left).click();
  await expect(left.getByRole("button", { name: "Checking" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  await line.uncheck();
  release();
  await expect(left).toHaveCount(0);
  await expect(line).not.toBeChecked();
  await expect(sheet).toContainText("2001-01 until 2001-12");
  await save(page).click();
  await expect(sheet).toHaveCount(0);
  expect((await call(page, "/career/background")).text).not.toContain(
    "40 million",
  );
});

test("the language filter and the languages sent with the background have different homes", async ({
  page,
}) => {
  await open(page);
  const { settings } = await call(page, "/preferences");
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    spoken_languages: ["en"],
  });
  await call(page, "/career/import", "POST", {
    entries: [{ kind: "language", title: "German", narrative: "B1" }],
  });
  await readWhatGoes(page);
  const sheet = whatGoes(page);
  await expect(sheet).toContainText("German, B1");
  await expect(sheet).toContainText("Change your languages in Profile");
  await expect(sheet).toContainText(
    "The languages in What I look for filter ads",
  );
});

test("checking work from the sheet refuses words changed meanwhile", async ({
  page,
}) => {
  await open(page);
  await readWhatGoes(page);
  const job = whatGoes(page).getByRole("article", { name: JUNIOR });
  await expect(job).toBeVisible();
  await changeEntry(page, JUNIOR, { narrative: "Led the new team." });
  await yes(job).click();
  await expect(
    page
      .getByRole("alert")
      .locator(".ch-slip")
      .filter({ hasText: "This job changed" }),
  ).toBeVisible();
  await expect(job).toContainText("Led the new team.");
  expect((await entryByTitle(page, JUNIOR)).verified).toBe(false);
});

/** The yes to what is named beside it. */
const yes = (inHere: Locator) =>
  inHere.getByRole("button", { name: /^Yes, (it|all of it) is true$/ });
/** The text that goes with each ad now. */
const goes = async (page: Page): Promise<string> =>
  (await call(page, "/career/background")).text;

test("a changed line is named at the save, in Profile and on the sheet, and one yes brings it back", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Senior rig engineer";
  await call(page, "/career/import", "POST", {
    entries: [
      {
        title,
        organization: "Cloud Pebble",
        dates: { kind: "period", start: "2001-01", end: "2001-12" },
        highlights: ["Cut the cycle time by half", "Wrote the planner"],
      },
    ],
  });
  await go(page, "profile");
  const job = page.getByRole("article", { name: title });
  const change = async (label: string, words: string) => {
    const edit = await editEntry(page, title);
    await edit.getByLabel(label, { exact: true }).fill(words);
    await keep(page);
    await expect(edit).toHaveCount(0);
  };
  await change("Line 1", "Cut the cycle time by 60 percent");
  const why = "Job checks can use this line only after you check it.";
  const saved = slip(page, "Kept Cloud Pebble.");
  await expect(saved).toContainText(why);
  await expect(saved.getByRole("listitem")).toHaveText([
    "Cut the cycle time by 60 percent",
  ]);
  await expect(job).toContainText(why);
  // Both lines say "Not checked", but this yes covers only the changed one.
  await expect(job.getByRole("list").last().getByRole("listitem")).toHaveText([
    "Cut the cycle time by 60 percent",
  ]);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  expect(await goes(page)).not.toContain("60 percent");
  await yes(saved).click();
  await expect(slip(page, "Checked 1 line.")).toBeVisible();
  await expect(yes(job)).toHaveCount(0);
  expect(await goes(page)).toContain("60 percent");
  // The other line and the job go as they came. Nobody has checked them.
  const lines = await linesOf(page, title);
  expect(lines.map((line) => line.approved)).toEqual([true, false]);

  // A program changes the other line, and the owner the job itself.
  const [, line] = lines;
  await call(page, `/career/highlights/${line.id}`, "PATCH", {
    expected_version: line.version,
    text: "Wrote the planner in Rust",
  });
  await changeEntry(page, title, { narrative: "Led the rig team." });
  await open(page);
  await readWhatGoes(page);
  const left = whatGoes(page).getByRole("article", { name: title });
  await expect(left).toContainText("Led the rig team.");
  await expect(left).toContainText(
    "Job checks can use this job and this line only after you check them.",
  );
  await expect(left.getByRole("listitem")).toHaveText([
    "Wrote the planner in Rust",
  ]);
  await expect(whatGoes(page)).toContainText(
    "a changed or moved line by itself, otherwise the whole entry",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  await yes(left).click();
  await expect(left).toHaveCount(0);
  await expect(whatGoes(page)).toContainText("Wrote the planner in Rust");
  await expect(whatGoes(page)).toContainText("Led the rig team.");
  expect(await goes(page)).toContain("Wrote the planner in Rust");
});

test("a yes to a line refuses words that were changed meanwhile", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Rig tester";
  await call(page, "/career/import", "POST", {
    entries: [
      { title, organization: "Cloud Pebble", highlights: ["Tested rigs"] },
    ],
  });
  const change = async (text: string) => {
    const [{ id, version }] = await linesOf(page, title);
    await call(page, `/career/highlights/${id}`, "PATCH", {
      expected_version: version,
      text,
    });
  };
  await change("Tested twelve rigs");
  await go(page, "profile");
  const job = page.getByRole("article", { name: title });
  await expect(yes(job)).toBeVisible();
  if (isPhone(page)) {
    await expect(job.getByRole("listitem")).toHaveCount(1);
    await expect(
      job.getByRole("listitem").getByText("Not checked"),
    ).toBeVisible();
  }
  await change("Tested ninety rigs");
  await yes(job).click();
  await expect(page.getByRole("alert").locator(".ch-slip")).toContainText(
    "This job changed. Read it again before you check it.",
  );
  await expect(job).toContainText("Tested ninety rigs");
  expect((await linesOf(page, title))[0].approved).toBe(false);
});

test("projects, schools and languages that wait for a check say so too", async ({
  page,
}) => {
  await page.goto("/health");
  const entries = [
    { kind: "project", title: "Kite planner", narrative: "Plans kite days." },
    { kind: "education", title: "Diploma in Rigging", organization: "Pebble" },
    { kind: "language", title: "Dutch", narrative: "A2" },
  ];
  await call(page, "/career/import", "POST", { entries });
  expect(await goes(page)).toContain("Dutch, A2");
  await changeEntry(page, "Kite planner", { narrative: "Plans windy days." });
  await changeEntry(page, "Diploma in Rigging", { narrative: "With honours." });
  await changeEntry(page, "Dutch", { narrative: "B2" });
  expect(await goes(page)).not.toMatch(/windy|Diploma in Rigging|Dutch/);
  await go(page, "profile");
  await page.getByRole("button", { name: /^Show all/ }).click();
  for (const [title, name] of [
    ["Kite planner", "project"],
    ["Diploma in Rigging", "entry"],
    ["Dutch", "language"],
  ]) {
    const entry = page
      .getByRole("article")
      .filter({ has: page.getByRole("heading", { name: title }) });
    await expect(entry).toContainText(
      `Job checks can use this ${name} only after you check it.`,
    );
  }
  await fitsViewport(page);
  await open(page);
  await readWhatGoes(page);
  const sheet = whatGoes(page);
  await sheet.getByRole("button", { name: /^Show all/ }).click();
  for (const [title, words] of [
    ["Kite planner", "Plans windy days."],
    ["Diploma in Rigging", "With honours."],
    ["Dutch", "B2"],
  ]) {
    const left = sheet.getByRole("article", { name: title });
    await expect(left).toContainText(words);
    await yes(left).click();
    await expect(left).toHaveCount(0);
  }
  expect(await goes(page)).toMatch(/Dutch, B2[^]*windy/);
});

test("skills taken out name the entries that wait for a check, also after Undo", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Rope engineer";
  const entry = {
    title,
    organization: "Cloud Pebble",
    skills: ["Splicing", "Knots"],
  };
  await call(page, "/career/import", "POST", { entries: [entry] });
  await go(page, "profile");
  const job = page.getByRole("article", { name: title });
  await expect(yes(job)).toHaveCount(0);
  await page.getByRole("button", { name: "Edit skills" }).click();
  await page.getByRole("button", { name: "Take out Splicing" }).click();
  await keep(page);
  const why = `Job checks can use ${title} only after you check it in Profile.`;
  const saved = slip(page, "Took out Splicing.");
  await expect(saved).toContainText(why);
  await expect(yes(job)).toBeVisible();
  await saved.getByRole("button", { name: "Undo" }).click();
  await expect(slip(page, "Put it back.")).toContainText(why);
  await expect(job).toContainText("Splicing");
  await yes(job).click();
  await expect(yes(job)).toHaveCount(0);
  await expect.poll(() => goes(page)).toContain("Splicing");
});

test("a line whose yes is taken back says what that means for job checks", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Mast engineer";
  await call(page, "/career/import", "POST", {
    entries: [
      { title, organization: "Cloud Pebble", highlights: ["Raised masts"] },
    ],
  });
  const { id } = await entryByTitle(page, title);
  await go(page, `profile/facts?entry=${id}`);
  const said = page.getByText("Job checks can use this");
  await expect(page.getByText("Fact 1 of 2")).toBeVisible();
  await expect(said).toHaveCount(0);
  await page.waitForTimeout(500);
  await yes(page.locator("main")).click();
  await expect(page.getByText("Fact 2 of 2")).toBeVisible();
  await slip(page, "Checked.").getByRole("button", { name: "Undo" }).click();
  await expect(said).toContainText("this job only after you check it");
});

test("the slip asks for no yes to words that another window added to a job", async ({
  page,
}) => {
  await page.goto("/health");
  const title = "Sail engineer";
  await call(page, "/career/import", "POST", {
    entries: [{ title, organization: "Cloud Pebble", skills: ["Sewing"] }],
  });
  await go(page, "profile");
  const edit = await editEntry(page, title);
  await edit.getByLabel("In short").fill("Sews sails.");
  await changeEntry(page, title, { skills: ["Sewing", "Rigging"] });
  await keep(page);
  const saved = slip(page, title);
  await expect(saved).toContainText("Job checks can use this job only after");
  await expect(yes(saved)).toHaveCount(0);
  const job = page.getByRole("article", { name: title });
  await expect(job).toContainText("Rigging");
  await yes(job).click();
  await expect(yes(job)).toHaveCount(0);
  await expect.poll(() => goes(page)).toMatch(/Rigging[^]*Sews sails/);
});

test("an old CV without an employer is named when it is added", async ({
  page,
}) => {
  await offerReading(page, [{ kind: "experience", title: "Deck engineer" }]);
  await go(page, "profile/import");
  await page
    .getByLabel("The text of your CV")
    .fill("Experience\nDeck engineer\n2016 - 2019\n- Built decks.");
  await page.getByRole("button", { name: "Go on" }).click();
  await page.getByRole("button", { name: "Read it" }).click();
  await page.getByRole("checkbox", { name: "Deck engineer" }).check();
  await page.getByRole("button", { name: "Add 1 entry" }).click();
  await expect(slip(page, "Added 1 entry.")).toContainText(
    "Job checks can use Deck engineer only after you check it in Profile.",
  );
  await expect(
    yes(page.getByRole("article", { name: "Deck engineer" })),
  ).toBeVisible();
});

test("job checks get only the facts I tick, for as long as those words stay", async ({
  page,
}) => {
  await open(page);
  await turnOn(page);
  const put = async (pay: string) => {
    const { sections } = await call(page, "/preferences");
    await call(page, "/preferences/facts", "PUT", {
      expected_version: sections.find(
        (s: { section: string }) => s.section === "facts",
      ).version,
      items: [
        { text: "I need a work permit. reader@example.org" },
        { text: pay },
        { text: "My notice period is two months." },
      ],
    });
  };
  await put("At least EUR 45,000 a year");
  await readWhatGoes(page);
  const sheet = whatGoes(page);
  const permit = sheet.getByRole("checkbox", {
    name: "I need a work permit.",
    exact: true,
  });
  const pay = sheet.getByRole("checkbox", { name: /At least EUR/ });
  await expect(permit).not.toBeChecked();
  await expect(pay).not.toBeChecked();
  await permit.check();
  await pay.check();
  await save(page).click();
  await expect(sheet).toHaveCount(0);
  await put("At least EUR 50,000 a year");
  await readWhatGoes(page);
  await expect(permit).toBeChecked();
  await expect(pay).not.toBeChecked();
  await expect(
    sheet.getByRole("checkbox", { name: /notice period/ }),
  ).not.toBeChecked();
  await fitsViewport(page);
});
