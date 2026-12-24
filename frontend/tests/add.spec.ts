import { hold, job, sign, slip, triageOf, unique } from "./ads";
import { test, expect, type Page } from "./fixtures";
import {
  answerAt,
  call,
  fillStore,
  findings,
  fitsViewport,
  go,
  loseAnswerOf,
  signInAgain,
  themes,
  useTheme,
} from "./session";

// Add a job: paste its address or its text, check the details, circle it or
// not. No address is read here: the answers of the server to one are made up.
// Each test starts from the seeded workspace (fixtures.ts).
test.beforeEach(async ({ page }) => {
  await go(page, "today");
});

const sheet = (page: Page) => page.getByRole("dialog", { name: "Add a job" });
const field = (page: Page) =>
  sheet(page).getByLabel("Its address, or its whole text");
const press = (page: Page, name: string) =>
  sheet(page).getByRole("button", { name, exact: true }).click();
const open = (page: Page) =>
  page
    .getByRole("banner")
    .getByRole("button", { name: "Add a job", exact: true })
    .click();
const text = (title: string) =>
  `${title}\n\nWe bake bread at night in Zurich and need one more hand.`;
const find = async (page: Page, title: string) =>
  (await call(page, `/jobs?q=${encodeURIComponent(title)}`)).items as {
    id: string;
    title: string;
    company: string;
    url: string;
    triage: string;
  }[];
/** What the server says to the next jobs that are added. */
const answer = (page: Page, status: number, json: object) =>
  page.route("**/api/v1/jobs", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status, json })
      : route.fallback(),
  );

test("a pasted text becomes a job with its details, and is circled", async ({
  page,
}) => {
  const name = unique("Night baker");
  await open(page);
  // Nothing pasted is nothing to read.
  await press(page, "Read it");
  await expect(field(page)).toBeFocused();
  await field(page).fill(
    `https://jobs.example.org/${Date.now()}\n${text(name)}`,
  );
  await press(page, "Read it");
  // Its first line is the title until somebody knows better.
  await expect(sheet(page).getByLabel("Job title")).toHaveValue(name);
  expect(await find(page, name)).toHaveLength(0);
  await sheet(page).getByLabel("Company").fill("Backhaus Brot");
  await sheet(page).getByLabel("Place").fill("Zurich");
  await press(page, "Keep it");
  await expect(
    sheet(page).getByRole("heading", { name, exact: true }),
  ).toBeFocused();
  await expect(sheet(page)).toContainText(
    "Backhaus Brot, Zurich. It is in Jobs now.",
  );
  await press(page, "Circle it");
  await expect(sheet(page)).toHaveCount(0);
  await expect(slip(page)).toContainText(`Circled ${name}.`);
  const [made] = await find(page, name);
  expect(made).toMatchObject({
    title: name,
    company: "Backhaus Brot",
    triage: "shortlisted",
  });
  expect(made.url).toMatch(/^https:\/\/jobs\.example\.org\//);
  await expect(
    slip(page).getByRole("button", { name: "Open its desk" }),
  ).toBeVisible();
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(slip(page)).toContainText(`${name} is new again.`);
  expect(await triageOf(page, made.id)).toBe("new");
});

test("a first line that is no title is not taken for one", async ({ page }) => {
  await open(page);
  await field(page).fill(
    "We bake bread at night in Zurich.\n\nOne more hand would help us.",
  );
  await press(page, "Read it");
  await expect(sheet(page).getByLabel("Job title")).toHaveValue("");
  await expect(sheet(page).getByLabel("Company")).toBeVisible();
});

test("a job that is not circled stays in Jobs, as added by you", async ({
  page,
}) => {
  const name = unique("Left there");
  await page.keyboard.press("n");
  await field(page).fill(text(name));
  await page.keyboard.press("ControlOrMeta+Enter");
  await press(page, "Keep it");
  await press(page, "Leave it there");
  await expect(slip(page)).toContainText(`Added ${name}.`);
  await slip(page).getByRole("button", { name: "Open it" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  await page.getByText("History", { exact: true }).click();
  await expect(page.getByRole("list", { name: "History" })).toContainText(
    "Added by you",
  );
  await expect(page.getByRole("main")).toContainText("You added it");
  expect(await find(page, name)).toHaveLength(1);
});

test("an address chai has already is named, and leads to that job", async ({
  page,
}) => {
  const url = `https://jobs.example.org/known-${Date.now()}`;
  const made = await job(page, unique("Known"), { url });
  await open(page);
  await field(page).fill(url);
  await expect(sheet(page)).toContainText("You have this one already.");
  await expect(sheet(page)).toContainText(
    `${made.title} at Northwind Data, found today.`,
  );
  await press(page, "Open it");
  await expect(sheet(page)).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(made.title);
});

test("a site that cannot be read asks for the text, and keeps the address", async ({
  page,
}) => {
  const url = `https://jobs.example.org/${Date.now()}`;
  const name = unique("Blocked");
  await answer(page, 422, { error: { code: "blocked_site", message: "No." } });
  await open(page);
  await field(page).fill(url);
  await press(page, "Read it");
  await expect(sheet(page)).toContainText(
    "This site does not let us read its ads. Open the ad, copy its text and paste it here.",
  );
  await expect(field(page)).toHaveValue(url);
  await expect(field(page)).toBeFocused();
  await page.unroute("**/api/v1/jobs");
  // The text alone is enough: the address was given.
  await field(page).fill(text(name));
  await press(page, "Read it");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  expect((await find(page, name))[0].url).toBe(url);
});

test("an ad without a readable text is kept by its address, and completed", async ({
  page,
}) => {
  const url = `https://jobs.example.org/${Date.now()}`;
  const made = await job(page, "jobs.example.org", { url, posting: "" });
  await answer(page, 200, { ...made, created: true, needs_text: true });
  await open(page);
  await field(page).fill(url);
  await press(page, "Read it");
  await expect(sheet(page)).toContainText("Chai could not read this ad.");
  await expect(sheet(page)).toContainText(
    "Its address is in Jobs now, without the text.",
  );
  const name = unique("Completed");
  await field(page).fill(text(name));
  // What it asked for is done, so it is not asked for any more.
  await expect(sheet(page)).not.toContainText("could not read this ad");
  await expect(field(page)).toBeFocused();
  await press(page, "Read it");
  await sheet(page).getByLabel("Job title").fill(name);
  await press(page, "Keep it");
  await expect(
    sheet(page).getByRole("heading", { name, exact: true }),
  ).toBeVisible();
  const stored = await call(page, `/jobs/${made.id}`);
  expect([stored.title, stored.url]).toEqual([name, url]);
  expect(stored.posting).toContain("We bake bread at night");
});

test("without an answer nothing is claimed, what is typed stays, and a second press waits", async ({
  page,
}) => {
  const name = unique("No answer");
  await open(page);
  await field(page).fill(text(name));
  await press(page, "Read it");
  const { held, release } = hold();
  const sent: string[] = [];
  await page.route("**/api/v1/jobs", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    sent.push(route.request().url());
    await held;
    return route.abort();
  });
  await press(page, "Keep it");
  await page.keyboard.press("Enter");
  await expect(sheet(page).getByText("Keeping it")).toBeVisible();
  release();
  await expect(sheet(page)).toContainText(
    "Chai did not answer. Try again, the job is added only once.",
  );
  expect(sent).toHaveLength(1);
  await expect(sheet(page).getByLabel("Job title")).toHaveValue(name);
  await page.unroute("**/api/v1/jobs");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
});

test("a pasted ad outlives the session, and goes once it is added or cancelled", async ({
  page,
}) => {
  const name = unique("Outlives");
  await open(page);
  await field(page).fill(text(name));
  await press(page, "Read it");
  await sheet(page).getByLabel("Company").fill("Backhaus Brot");
  await signInAgain(page);
  await open(page);
  await expect(sheet(page).getByLabel("Job title")).toHaveValue(name);
  await expect(sheet(page).getByLabel("Company")).toHaveValue("Backhaus Brot");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  await press(page, "Leave it there");
  await open(page);
  await expect(field(page)).toHaveValue("");
  // Closing keeps what was typed, Cancel does not.
  await field(page).fill(text("Another baker"));
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await open(page);
  await expect(field(page)).toHaveValue(text("Another baker"));
  await press(page, "Cancel");
  await open(page);
  await expect(field(page)).toHaveValue("");
});

test("offline nothing is added, and what is typed stays", async ({
  page,
  context,
}) => {
  await answerAt(page, "http://chai.example.test");
  await page.goto("http://chai.example.test/#today");
  await open(page);
  await field(page).fill("https://jobs.example.org/offline");
  await context.setOffline(true);
  await expect(
    sheet(page).getByRole("button", { name: "Read it" }),
  ).toBeDisabled();
  await context.setOffline(false);
  await expect(
    sheet(page).getByRole("button", { name: "Read it" }),
  ).toBeEnabled();
  await expect(field(page)).toHaveValue("https://jobs.example.org/offline");
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

const detail = (page: Page, name: string) =>
  sheet(page).getByLabel(name, { exact: true });

test("Back and the same text keep the corrections, another text asks first", async ({
  page,
}) => {
  const [first, second] = [unique("First baker"), unique("Second baker")];
  await open(page);
  await field(page).fill(text(first));
  await press(page, "Read it");
  await detail(page, "Company").fill("Backhaus Brot");
  await detail(page, "Text of the ad").fill("My corrected text.");
  await press(page, "Back");
  await press(page, "Read it");
  await expect(detail(page, "Text of the ad")).toHaveValue(
    "My corrected text.",
  );
  await expect(detail(page, "Company")).toHaveValue("Backhaus Brot");

  // Also after the page was loaded again.
  await press(page, "Back");
  await page.reload();
  await open(page);
  await field(page).fill(text(second));
  await press(page, "Read it");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "You corrected the details of another text.",
  );
  await press(page, "Go back to my corrections");
  await expect(detail(page, "Job title")).toHaveValue(first);
  await expect(detail(page, "Text of the ad")).toHaveValue(
    "My corrected text.",
  );
  await press(page, "Back");
  await expect(field(page)).toHaveValue(text(first));
  await field(page).fill(text(second));
  await press(page, "Read it");
  await press(page, "Begin with the new text");
  await expect(detail(page, "Job title")).toHaveValue(second);
  await expect(detail(page, "Company")).toHaveValue("");
  await expect(detail(page, "Text of the ad")).toHaveValue(text(second));
});

test("another text takes nothing over from the one before", async ({
  page,
}) => {
  const [first, second] = [unique("First cook"), unique("Second cook")];
  await open(page);
  await field(page).fill(
    `https://jobs.example.org/${Date.now()}\n${text(first)}`,
  );
  await press(page, "Read it");
  await expect(detail(page, "Job title")).toHaveValue(first);
  await press(page, "Back");
  await field(page).fill(text(second));
  // Nothing was corrected, so there is nothing to ask.
  await press(page, "Read it");
  await expect(detail(page, "Job title")).toHaveValue(second);
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  expect((await find(page, second))[0].url).toBe("");
});

test("a draft that this browser cannot keep holds the sheet open", async ({
  page,
}) => {
  await fillStore(page);
  await open(page);
  await field(page).fill(text("A baker without room"));
  await page.keyboard.press("Escape");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "This browser has no room for your draft.",
  );
  await expect(slip(page)).toHaveCount(0);
  await expect(field(page)).toHaveValue(text("A baker without room"));
  // Once there is room again, closing keeps it.
  await page.evaluate(() => localStorage.removeItem("filler"));
  await field(page).fill(text("A baker with room"));
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await page.reload();
  await open(page);
  await expect(field(page)).toHaveValue(text("A baker with room"));
  // Without room, one press throws it away.
  await fillStore(page);
  await field(page).fill(text("A baker without room").repeat(9));
  await page.keyboard.press("Escape");
  await press(page, "Throw it away");
  await expect(sheet(page)).toHaveCount(0);
  await open(page);
  await expect(field(page)).toHaveValue("");
});

test("details of an added job that changed elsewhere are compared first", async ({
  page,
}) => {
  const url = `https://jobs.example.org/${Date.now()}`;
  const made = await job(page, unique("Compared"), { url });
  await answer(page, 200, { ...made, created: true, needs_text: false });
  await open(page);
  await field(page).fill(url);
  await press(page, "Read it");
  await detail(page, "Company").fill("My company");
  await call(page, `/jobs/${made.id}`, "PATCH", {
    expected_version: made.version,
    company: "Their company",
  });
  await press(page, "Keep it");
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Company: My company");
  await expect(both).toContainText("Company: Their company");
  expect((await call(page, `/jobs/${made.id}`)).company).toBe("Their company");
  await both.getByRole("button", { name: "Keep mine" }).click();
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  expect((await call(page, `/jobs/${made.id}`)).company).toBe("My company");
});

test("a title alone is enough, and so is a text without a title", async ({
  page,
}) => {
  const name = unique("Only a title");
  await open(page);
  await field(page).fill(name);
  await press(page, "Read it");
  await expect(detail(page, "Job title")).toHaveValue(name);
  await expect(detail(page, "Text of the ad")).toHaveValue("");
  await expect(sheet(page)).toContainText(
    "Without the text, AI cannot check this job.",
  );
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  expect(await find(page, name)).toHaveLength(1);
  await press(page, "Leave it there");

  const words = `We need one more hand at night, says ${unique("nobody")}.`;
  await open(page);
  await field(page).fill(words);
  await press(page, "Read it");
  await expect(detail(page, "Job title")).toHaveValue("");
  await expect(detail(page, "Text of the ad")).toHaveValue(words);
  // Neither of the two is nothing to keep.
  await detail(page, "Text of the ad").fill("");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("Write a title or paste the text.");
  await detail(page, "Text of the ad").fill(words);
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
});

test("a long ad is kept whole and not sent before it fits", async ({
  page,
}) => {
  const end = "Apply by 28 December.";
  const long = "a".repeat(200_500 - end.length) + end;
  let sent = 0;
  await page.route("**/api/v1/jobs", (route) => {
    if (route.request().method() === "POST") sent++;
    return route.fallback();
  });
  await open(page);
  await field(page).fill(long);
  await expect(sheet(page)).toContainText(
    "This is 500 characters too long. It has 200,500, and 200,000 fit.",
  );
  await press(page, "Read it");
  await expect(field(page)).toBeFocused();
  expect((await field(page).inputValue()).endsWith(end)).toBe(true);
  await field(page).fill(text(unique("Fits")));
  await press(page, "Read it");
  await detail(page, "Text of the ad").fill(long);
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("This is 500 characters too long.");
  await expect(detail(page, "Text of the ad")).toHaveValue(long);
  expect(sent).toBe(0);
});

test("after a lost answer an ad is added once, with what was typed since", async ({
  page,
}) => {
  const name = unique("Lost answer");
  await open(page);
  await field(page).fill(text(name));
  await press(page, "Read it");
  await loseAnswerOf(page, "**/api/v1/jobs");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("Chai did not answer.");
  await signInAgain(page);
  await open(page);
  await detail(page, "Company").fill("Backhaus Brot");
  await press(page, "Keep it");
  await expect(sheet(page)).toContainText("Backhaus Brot");
  await expect(sheet(page)).toContainText("It is in Jobs now.");
  const made = await find(page, name);
  expect(made).toHaveLength(1);
  expect(made[0].company).toBe("Backhaus Brot");
});

for (const theme of ["light", "dark"] as const)
  test(`every step has no serious accessibility finding and fits (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await page.reload();
    const check = async (step: string) => {
      expect(await findings(page), step).toEqual([]);
      await fitsViewport(page);
    };
    await answer(page, 422, {
      error: { code: "blocked_site", message: "No." },
    });
    await open(page);
    await expect(sign(page, "Which job did you find?")).toBeVisible();
    await check("paste");
    await field(page).fill("https://jobs.example.org/reached");
    await press(page, "Read it");
    await expect(sheet(page)).toContainText("does not let us read");
    await check("refused");
    await page.unroute("**/api/v1/jobs");
    await field(page).fill(text(`${"Nachtschicht".repeat(12)}\n`));
    await press(page, "Read it");
    await sheet(page)
      .getByLabel("Job title")
      .fill("Nachtschicht".repeat(12) + unique(""));
    await check("details");
    await press(page, "Keep it");
    await expect(sheet(page)).toContainText("It is in Jobs now.");
    await check("circle");
  });
