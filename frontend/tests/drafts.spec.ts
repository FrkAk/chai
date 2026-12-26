import { hold, job, slip, unique } from "./ads";
import { SENIOR, changeEntry, editEntry, entryByTitle, keep, told } from "./cv";
import { test, expect, type Page } from "./fixtures";
import { more, tab } from "./desk";
import { call, go, localDay, loseAnswerOf } from "./session";

// What is typed and not kept yet: with a second window open, after an answer
// that was lost, and while the person has not decided. Each test starts from
// the seeded workspace (fixtures.ts).
const STAYS = "Your draft stays in this browser.";
const dialog = (page: Page) => page.locator("dialog[open]").last();
const press = (page: Page, name: string) =>
  dialog(page).getByRole("button", { name, exact: true }).click();
const read = (page: Page, id: string) => call(page, `/applications/${id}`);
const change = async (page: Page, id: string, patch: object) =>
  call(page, `/applications/${id}`, "PATCH", {
    expected_version: (await read(page, id)).version,
    ...patch,
  });

/** An application that was sent, with one answer. */
async function answered(page: Page, title: string, reply: object) {
  const { id } = await job(page, unique(title));
  const started = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: id }],
  });
  const app = started.items[0].result;
  await change(page, app.id, { stage: "applied" });
  return change(page, app.id, { reply });
}
const offer = { kind: "offer", note: "60 000 a year" };
const terms = (page: Page) => dialog(page).getByLabel("What they offer");
const openTerms = (page: Page) => more(page, "Change the offer");

test("saving the draft of one window leaves that of the other", async ({
  page,
  context,
}) => {
  await page.goto("/");
  const app = await answered(page, "Two drafts", offer);
  const other = await context.newPage();
  for (const window of [page, other]) {
    await go(window, `applications/${app.id}`);
    await openTerms(window);
  }
  await terms(other).fill("Version B");
  await terms(page).fill("My unfinished counteroffer");
  // chai keeps one draft: the second window says so before it closes.
  await page.keyboard.press("Escape");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Another window has a draft of this",
  );
  await press(other, "Keep it");
  await expect(slip(other)).toContainText("Changed the offer");
  // Now there is a place for this one.
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText(STAYS);
  await page.reload();
  await openTerms(page);
  await expect(terms(page)).toHaveValue("My unfinished counteroffer");
  expect((await read(page, app.id)).replies[0].note).toBe("Version B");
});

test("a comparison that is closed decides nothing, also after a new page", async ({
  page,
}) => {
  await page.goto("/");
  const app = await answered(page, "Undecided", offer);
  const { id } = app.replies[0];
  await go(page, `applications/${app.id}`);
  await openTerms(page);
  await terms(page).fill("Mine");
  await change(page, app.id, { reply: { id, note: "Theirs" } });
  await press(page, "Keep it");
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Theirs");
  await page.keyboard.press("Escape");
  await expect(both).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText(STAYS);
  await page.reload();
  await openTerms(page);
  await expect(terms(page)).toHaveValue("Mine");
  await press(page, "Keep it");
  await expect(both).toContainText("Theirs");
  expect((await read(page, app.id)).replies[0].note).toBe("Theirs");
  await press(page, "Keep mine");
  await expect(slip(page)).toContainText("Changed the offer");
  expect((await read(page, app.id)).replies[0].note).toBe("Mine");
});

test("a comparison of Profile that is closed is asked again", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByLabel("Job title").fill("Platform engineer");
  await changeEntry(page, SENIOR, { title: "Data engineer" });
  await keep(page);
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("Data engineer");
  await press(page, "Close");
  await expect(both).toHaveCount(0);
  await keep(page);
  await expect(both).toContainText("Data engineer");
  // Nothing is written before the person chose.
  await entryByTitle(page, "Data engineer");
  await press(page, "Keep mine");
  await told(page, "Kept Example Labs.");
  await entryByTitle(page, "Platform engineer");
});

const notesOf = async (page: Page, jobId: string) =>
  (await call(page, `/jobs/${jobId}/timeline`)).items
    .flatMap(({ note }: { note?: { body: string } }) =>
      note ? [note.body] : [],
    )
    .sort();
const note = (page: Page) => page.getByLabel("A new note");
const keepNote = (page: Page) =>
  page.getByRole("button", { name: "Keep the note" }).click();
async function openNotes(page: Page, id: string) {
  await go(page, `jobs?job=${id}`);
  await page.getByText("Notes", { exact: true }).click();
}

test("a note that was cleared after a lost answer and typed again is one note", async ({
  page,
}) => {
  await page.goto("/");
  const { id } = await job(page, unique("Cleared"));
  await openNotes(page, id);
  await note(page).fill("Ask who leads the team.");
  await loseAnswerOf(page, "**/notes");
  await keepNote(page);
  await expect(page.getByText("Chai did not answer.")).toBeVisible();
  await note(page).fill("");
  await page.reload();
  await page.locator("summary", { hasText: /^Notes/ }).click();
  await note(page).fill("Ask who leads the team.");
  await keepNote(page);
  await expect(note(page)).toHaveValue("");
  expect(await notesOf(page, id)).toEqual(["Ask who leads the team."]);
});

/** On a phone the notes of a sent application are behind a tab. */
async function addDeskNote(page: Page) {
  await tab(page, "Notes");
  await page
    .getByRole("region", { name: "Notes and history" })
    .getByRole("button", { name: "Add a note" })
    .click();
}

test("a note of a desk stays one note through Cancel and Undo", async ({
  page,
}) => {
  await page.goto("/");
  const app = await answered(page, "One note", offer);
  await go(page, `applications/${app.id}`);
  const typed = dialog(page).getByLabel("Your note");
  await addDeskNote(page);
  await typed.fill("Ask about the team.");
  await loseAnswerOf(page, "**/api/v1/jobs/*/notes");
  await press(page, "Keep it");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Chai did not answer.",
  );
  await press(page, "Cancel");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(typed).toBeVisible();
  await expect(typed).toHaveValue("Ask about the team.");
  await press(page, "Keep it");
  await expect(slip(page)).toContainText("Kept the note.");
  expect(await notesOf(page, app.job_id)).toEqual(["Ask about the team."]);
});

test("a sheet waits for the answer before it closes", async ({ page }) => {
  await page.goto("/");
  const app = await answered(page, "On its way", offer);
  await go(page, `applications/${app.id}`);
  await openTerms(page);
  await terms(page).fill("65 000 a year");
  const { held, release } = hold();
  await page.route(/\/applications\/[^/?]+$/, async (route) => {
    if (route.request().method() === "PATCH") await held;
    await route.fallback();
  });
  await press(page, "Keep it");
  await expect(
    dialog(page).getByRole("button", { name: "Cancel" }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(terms(page)).toBeVisible();
  release();
  await expect(slip(page)).toContainText("Changed the offer");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
});

test("the first note of a desk is one note after a lost answer and a new page", async ({
  page,
}) => {
  await page.goto("/");
  const app = await answered(page, "First note", offer);
  await go(page, `applications/${app.id}`);
  await addDeskNote(page);
  const typed = dialog(page).getByLabel("Your note");
  await typed.fill("Ask about the team.");
  await loseAnswerOf(page, "**/api/v1/jobs/*/notes");
  await press(page, "Keep it");
  await expect(dialog(page).getByRole("alert")).toContainText(
    "Chai did not answer.",
  );
  await page.reload();
  await addDeskNote(page);
  await expect(typed).toBeVisible();
  await expect(typed).toHaveValue("Ask about the team.");
  await press(page, "Keep it");
  await expect(slip(page)).toContainText("Kept the note.");
  expect(await notesOf(page, app.job_id)).toEqual(["Ask about the team."]);
});

test("two windows write two notes, each with its own words", async ({
  page,
  context,
}) => {
  await page.goto("/");
  const { id } = await job(page, unique("Two notes"));
  const other = await context.newPage();
  for (const window of [page, other]) await openNotes(window, id);
  await note(page).fill("From the first window.");
  await note(other).fill("From the second window.");
  const { held, release } = hold();
  await page.route(
    "**/notes",
    async (route) => {
      const response = await route.fetch();
      await held;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await keepNote(page);
  await keepNote(other);
  await expect(note(other)).toHaveValue("");
  release();
  await expect(note(page)).toHaveValue("");
  expect(await notesOf(page, id)).toEqual([
    "From the first window.",
    "From the second window.",
  ]);
  // What one of them types goes on in that one only.
  await note(other).fill("One more.");
  await expect(note(page)).toHaveValue("");
});

test("only an address goes on to the text that is pasted next", async ({
  page,
}) => {
  await go(page, "today");
  const sheet = page.getByRole("dialog", { name: "Add a job" });
  const field = sheet.getByLabel("Its address, or its whole text");
  const sent: { url: string }[] = [];
  await page.route("**/api/v1/jobs", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    sent.push(route.request().postDataJSON());
    return route.fallback();
  });
  for (const first of [
    "Nurse",
    "Night shift nurse",
    "https://jobs.example.org/4711 Nurse",
  ]) {
    await page.keyboard.press("n");
    await field.fill(first);
    await press(page, "Read it");
    await press(page, "Back");
    await field.fill(`${unique("Ward nurse")}\nWe care for people at night.`);
    await press(page, "Read it");
    await press(page, "Keep it");
    await press(page, "Leave it there");
    await expect(sheet).toHaveCount(0);
  }
  expect(sent.map(({ url }) => url)).toEqual(["", "", ""]);

  // An address that cannot be read stays with the text pasted for it.
  await page.route(
    "**/api/v1/jobs",
    (route) =>
      route.fulfill({
        status: 422,
        json: { error: { code: "blocked_site", message: "Blocked." } },
      }),
    { times: 1 },
  );
  await page.keyboard.press("n");
  const address = `https://jobs.example.org/${Date.now()}`;
  await field.fill(address);
  await press(page, "Read it");
  await expect(sheet.getByRole("alert")).toBeVisible();
  await field.fill(`${unique("Ward nurse")}\nWe care for people at night.`);
  await press(page, "Read it");
  await press(page, "Keep it");
  await expect(sheet).toContainText("It is in Jobs now.");
  expect(sent.at(-1)!.url).toBe(address);
});

test("a day that is not finished stays as it was typed", async ({ page }) => {
  await page.goto("/");
  const app = await answered(page, "Half a day", {
    kind: "interview",
    interview: { day: localDay(3) },
  });
  await go(page, `applications/${app.id}`);
  const open = () =>
    page.getByRole("button", { name: "Change the time" }).click();
  const day = dialog(page).getByLabel("Day of the interview");
  await open();
  await day.fill("2027-01-");
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText(STAYS);
  await open();
  await expect(day).toHaveValue("2027-01-");
  await expect(dialog(page)).toContainText("Chai cannot read this day.");
  await expect(
    dialog(page).getByRole("button", { name: "Keep it" }),
  ).toBeDisabled();
  // Also when the page is loaded again while it is typed.
  await day.fill("5 Ja");
  await page.reload();
  await open();
  await expect(day).toHaveValue("5 Ja");
  await day.fill("5 January 2031");
  await press(page, "Keep it");
  await expect(slip(page)).toContainText("Changed the interview time");
  expect((await read(page, app.id)).replies[0].interview.day).toBe(
    "2031-01-05",
  );
});

test("a source that another window saved meanwhile keeps what was typed here", async ({
  page,
}) => {
  await page.goto("/");
  const made = await call(page, "/sources", "POST", {
    name: unique("Synthetic search"),
    kind: "sites",
    config: {
      query: "baker",
      location: "Zurich",
      country: "switzerland",
      providers: ["indeed"],
    },
    filters: {},
    enabled: false,
  });
  const edit = () => go(page, `sources/add?edit=${made.id}`);
  const skip = dialog(page).getByLabel("Skip titles with");
  await edit();
  await skip.fill("intern");
  await call(page, `/sources/${made.id}`, "PATCH", {
    expected_version: made.version,
    filters: { exclude_titles: ["trainee"] },
  });
  const both = dialog(page).getByRole("alert");
  // Closed before a choice, the draft is there again and asks again.
  for (const _ of [1, 2]) {
    await press(page, "Save");
    await expect(both).toContainText("Skip titles with: intern");
    await expect(both).toContainText("Skip titles with: trainee");
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await page.reload();
    await edit();
    await expect(dialog(page)).toContainText("This is what you typed before.");
  }
  // Mine is chosen: it is kept as well until it is saved.
  await press(page, "Save");
  await press(page, "Keep mine");
  await expect(both).toHaveCount(0);
  await page.reload();
  await expect(dialog(page)).toContainText("This is what you typed before.");
  await press(page, "Save");
  await expect(slip(page)).toContainText("Saved");
  const now = await call(page, `/sources/${made.id}`);
  expect(now.filters.exclude_titles).toEqual(["intern"]);
});
