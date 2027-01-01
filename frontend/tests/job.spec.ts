import {
  ad,
  ads,
  answerOn,
  decisionsOf,
  hold,
  job,
  jobs,
  rule,
  search,
  slip,
  titleOf,
  triageOf,
  unique,
} from "./ads";
import { fromMenu, review } from "./cv";
import { showControls } from "./desk";
import { test, expect, type Page } from "./fixtures";
import {
  call,
  connected,
  drawLate,
  fillStore,
  findings,
  fitsViewport,
  go,
  isPhone,
  judge,
  judgedJobs,
  loseAnswerOf,
  outdate,
  settled,
  signInAgain,
  themes,
  useTheme,
} from "./session";

// One job on its own page: the ad, what was made of it, its notes and history,
// and what is only needed now and then. Each test starts from the seeded
// workspace (fixtures.ts).
test.beforeEach(async ({ page }) => {
  await go(page, "today");
});

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const open = (page: Page, id: string, more = "") =>
  go(page, `jobs?job=${id}${more}`);
/** The decision, at the side or at the thumb. */
const decide = (page: Page, name: string) =>
  page
    .getByRole("main")
    .getByRole("button", { name, exact: true })
    .filter({ visible: true });
const more = (page: Page, name: string) => fromMenu(page, /^More for/, name);
const sheet = (page: Page) => page.getByRole("dialog");
const LONG =
  "Northwind Data moves the freight data of forty ports. You build pipelines in Python and SQL, keep them running and talk to the people who read the reports. We work in Zurich, two days a week from home. You bring three years of practice with data, and you like to write things down.";

test("a job shows its ad with the quoted words, and what was made of it", async ({
  page,
}) => {
  const made = await judgedJobs(page, unique("Quotes"));
  await open(page, made.warehouse.id, "&verdict=hidden");
  await expect(title(page)).toHaveText("Warehouse clerk");
  await expect(page.locator(".job-text .q")).toHaveText(
    "The shift runs from 22:00 to 06:00. (Against what you look for)",
  );
  const note = page.getByRole("complementary", { name: "What to make of it" });
  await expect(note).toContainText("Doesn\u2019t fit what you look for");
  await expect(note).toContainText("Night shifts");
  await decide(page, "Keep it").click();
  await expect(slip(page)).toContainText("Kept");
  await expect(title(page)).not.toHaveText("Warehouse clerk");
});

test("an ad is read as headings and lists, with a quote marked over its items", async ({
  page,
}) => {
  const long =
    "Guide customers as they build large data projects, from the design to the day it runs, and help their own people to keep it running afterwards.";
  const made = await job(page, unique("Shape"), {
    posting: `We move the freight data of forty ports.\n\nYour work:\n\n- Write code in Python\n- Kubernetes\n- ${long}\n\nWhat we offer\n\nA yearly budget to learn.`,
  });
  await judge(page, [
    {
      job: made,
      verdict: "fits",
      reason: "You build data systems.",
      quotes: ["Write code in Python\n- Kubernetes", long],
    },
  ]);
  await open(page, made.id);
  const text = page.locator(".job-text");
  await expect(text.getByRole("heading", { level: 2 })).toHaveText([
    "Your work",
    "What we offer",
  ]);
  const marks = text.locator("li > .q:only-child");
  await expect(marks).toHaveText([
    "Write code in Python (You have it)",
    "Kubernetes (You have it)",
    `${long} (You have it)`,
  ]);
  // However long it is, a mark stays in the lines of its item.
  const [item, mark] = await marks.last().evaluate((el) => {
    const { left } = el.closest("li")!.getBoundingClientRect();
    return [left, el.getClientRects()].map((at) =>
      typeof at === "number" ? at : [...at].map((line) => line.left),
    );
  });
  expect(new Set(mark as number[])).toEqual(new Set([item]));
});

/** What somebody hears where a mark ends. */
const heard = (words: string, ...what: string[]) =>
  `${words}${what.map((one) => ` (${one})`).join("")}`;

test("each point is marked by what the person has, and leads to its words", async ({
  page,
}) => {
  const filler = "We print timetables for small railways. ".repeat(20);
  const made = await job(page, unique("Points"), {
    title: "Senior backend engineer",
    company: "Example Rail",
    posting: `${filler}\n\nThree years with Python\n\n- Go or Rust at a senior level\n- German at C1\n\n${filler} Every second week there are Night shifts for everybody in the team, as our trains run all day and all night.`,
  });
  await judge(page, [
    {
      job: made,
      verdict: "no_fit",
      reason: "It has night shifts.",
      quotes: [
        "Night shifts for everybody in the team, as our trains run all day",
        "Senior backend engineer",
        "three years with Python",
        "Go or Rust",
        "Rust at a senior level",
        "Example Rail",
      ],
      match: [
        {
          person: "no",
          note: "You ruled out night shifts",
          line: "Night shifts",
        },
        { person: "unknown", note: "Not said" },
        { person: "yes", note: "Four years" },
        { person: "partly", note: "Go only" },
        { person: "no", note: "No Rust" },
        { person: "yes", note: "You know trains" },
      ],
      against: "Night shifts",
    },
  ]);
  await open(page, made.id);
  await expect(title(page)).toHaveText(
    heard("Senior backend engineer", "Not known"),
  );
  const text = page.locator(".job-text");
  await expect(text.locator("h2 .q")).toHaveText(
    heard("Three years with Python", "You have it"),
  );
  // Two points over each other both show, each with its own line and square.
  await expect(text.locator("li .q.partly")).toHaveText([
    "Go or ",
    heard("Rust", "You have a part of it"),
  ]);
  await expect(text.locator("li .q.no")).toHaveText([
    heard("Rust", "You have a part of it"),
    heard(" at a senior level", "You do not have it"),
  ]);
  await expect(text.locator("li .sq")).toHaveCount(2);
  await expect(page.getByText("Marked in this ad:")).toHaveText(
    "Marked in this ad: You have it You have a part of it You do not have it Against what you look for Not known ",
  );

  // Words that stand only in the name of the company have no place to lead to.
  const note = page.getByRole("complementary", { name: "What to make of it" });
  await expect(note).toContainText("Example Rail");
  // What goes against a wish is nothing that the person lacks.
  await expect(note).toContainText(
    "Against what you look for: You ruled out night shifts",
  );
  await expect(note).toContainText("You do not have it: No Rust");
  await expect(note.getByRole("button", { name: /Example Rail/ })).toHaveCount(
    0,
  );
  const answer = await answerOn(page);
  await answer.getByRole("button", { name: /Rust at a senior level/ }).click();
  const sought = page.locator(".q.at[tabindex]");
  await expect(sought.first()).toBeFocused();
  await expect(sought.first()).toBeInViewport();
  await expect(page.locator(".job-text .q.at")).toHaveCount(3);
  await answer
    .getByRole("button", { name: /Night shifts for/ })
    .first()
    .click();
  await expect(sought.first()).toBeFocused();
  await expect(sought.first()).toBeInViewport({ ratio: 1 });
  await expect(sought.first()).toContainText("Night shifts for everybody");
  // Its later lines begin where the other lines of the text do.
  const [edge, ...later] = await sought.first().evaluate((el) => {
    const lines = [...el.getClientRects()].slice(1);
    return [el.closest("p")!.getBoundingClientRect(), ...lines].map(
      ({ left }) => left,
    );
  });
  expect(later.length).toBeGreaterThan(0);
  expect(new Set(later)).toEqual(new Set([edge]));
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
});

test("the whole answer stands on the job, first what is not met, and leads into the ad", async ({
  page,
}) => {
  const tag = unique("Whole");
  const made = await job(page, tag, {
    posting:
      "You run our Kubernetes clusters.\n\nYou write Python services.\n\nOn call every third weekend.\n\nWe pay a yearly bonus.",
  });
  await judge(page, [
    {
      job: made,
      verdict: "no_fit",
      reason: "Your Python fits, but they work on weekends.",
      quotes: [
        "On call every third weekend",
        "You write Python services",
        "You run our Kubernetes clusters",
      ],
      match: [
        { person: "yes", note: "You did this before", asks: "Being on call" },
        { person: "yes", note: "Four years", asks: "Python at work" },
        { person: "no", note: "Nothing shows it", asks: "Running Kubernetes" },
      ],
      against: "Night shifts",
      highlights: ["We pay a yearly bonus."],
      check: ["How often do they call at night?"],
    },
  ]);
  await go(page, `${search(tag)}&verdict=hidden`);
  await expect(ad(page, tag)).toContainText("2 of 3 points");
  await open(page, made.id);
  const answer = await answerOn(page);
  await expect(answer).toContainText("2 of 3 points");
  await expect(answer.locator(".point")).toHaveText([
    /^Running Kubernetes\s*You do not have it: Nothing shows it$/,
    /^Being on call\s*You have it: You did this before$/,
    /^Python at work\s*You have it: Four years$/,
  ]);
  await expect(answer.locator(".ch-said").first().getByRole("term")).toHaveText(
    ["You said", "The ad says", "They ask", "Ask or check before you apply"],
  );
  await expect(answer.getByRole("definition").first()).toHaveText(
    "Night shifts",
  );
  await expect(answer).toContainText("How often do they call at night?");
  await expect(page.getByRole("main")).not.toContainText(/%|score|out of/i);
  await expect(page.locator(".job-text .q.look")).toHaveText(
    heard("We pay a yearly bonus.", "Good to know"),
  );
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await answer.getByRole("button", { name: "Running Kubernetes" }).click();
  const words = page.locator(".q.at[tabindex]");
  await expect(words).toBeFocused();
  await expect(words).toBeInViewport();
  await expect(words).toContainText("You run our Kubernetes clusters");
});

test("what the site does not state comes from the check, in the list and beside the ad", async ({
  page,
}) => {
  const tag = unique("Stated");
  const made = await job(page, tag, {
    location: "Bonn",
    posting:
      "Vollzeit oder Teilzeit. Zwei Tage im Homeoffice, 16,50 € die Stunde, Englisch oder Deutsch B2.",
  });
  await judge(page, [
    {
      job: made,
      verdict: "fits",
      reason: "Near you, with days at home.",
      ad: {
        home_office: { value: "some_days", quote: "Zwei Tage im Homeoffice" },
        contract: { value: "permanent", quote: "" },
        hours: { value: "full_or_part_time", quote: "Vollzeit oder Teilzeit" },
        pay: {
          from: 16.5,
          to: 16.5,
          per: "hour",
          currency: "EUR",
          quote: "16,50 € die Stunde",
        },
        languages: [
          {
            language: "English",
            tag: "en",
            choice: 0,
            need: "required",
            level: null,
            quote: "Englisch oder Deutsch B2",
          },
          {
            language: "German",
            tag: "de",
            choice: 0,
            need: "required",
            level: "B2",
            quote: "Englisch oder Deutsch B2",
          },
        ],
      },
    },
  ]);
  for (const employment of ["full_time", "part_time"]) {
    await go(page, `${search(tag)}&employment=${employment}`);
    await expect(ad(page, tag)).toContainText("EUR 16.5 an hour");
  }
  await open(page, made.id);
  const facts = page.locator(".facts");
  for (const line of [
    /^Pay\s*EUR 16\.5 an hour \(says the ad\)$/,
    /^Work place\s*Bonn, some days from home \(says the ad\)$/,
    /^Job type\s*Full or part time \(says the ad\), Permanent \(says the check\)$/,
    /^Languages\s*English or German B2 required \(says the ad\)/,
  ])
    await expect(
      facts.locator(".ch-row").filter({ hasText: line }),
    ).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
});

test("a point says so when chai cannot show any more what it rests on", async ({
  page,
}) => {
  const made = await job(page, unique("Held"), { posting: LONG });
  await judge(page, [
    {
      job: made,
      verdict: "fits",
      reason: "You build pipelines.",
      quotes: ["Python and SQL"],
    },
  ]);
  await open(page, made.id);
  const note = page.getByRole("complementary", { name: "What to make of it" });
  await expect(note).toContainText("You have it: You did this before");
  // The answer named no line of Profile, and any change there can touch it.
  const skill = await call(page, "/career/entries", "POST", {
    kind: "skill",
    title: unique("Pottery"),
  });
  await review(page, "entry", skill, { verified: true });
  await page.reload();
  await expect(note).toContainText(
    "Not known: chai cannot show what this rests on. Your profile or your wishes may have changed.",
  );
  // The count still shows what the checker found at the time.
  await expect(note).toContainText("1 of 1 point");
  await expect(page.locator(".job-text .q")).toHaveText(
    heard("Python and SQL", "Not known"),
  );
});

test("marks from before a change say so, also in an ad that is circled or put aside", async ({
  page,
}) => {
  const made = await jobs(page, unique("Old marks"), 3);
  await rule(
    page,
    made.map(({ id }) => id),
    "maybe",
  );
  for (const [index, to] of ["shortlisted", "dismissed"].entries())
    await call(page, "/jobs/triage", "POST", {
      items: [{ job_id: made[index].id, to, reason: "Outside my search." }],
    });
  await open(page, made[0].id, "&section=all");
  const key = page.getByText("Marked in this ad");
  await expect(key).toContainText("Marked in this ad: ");
  await outdate(page);
  await page.reload();
  for (const { id } of made) {
    await open(page, id, "&section=all");
    await expect(key).toContainText(
      "Marked in this ad, checked before a change: ",
    );
    await expect(key).toBeVisible();
  }
  await fitsViewport(page);
});

test("copying from an ad takes its words alone", async ({
  page,
  context,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "Only Chromium lets a test read it");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const made = await job(page, unique("Copied"), { posting: LONG });
  await judge(page, [
    {
      job: made,
      verdict: "fits",
      reason: "You build pipelines.",
      quotes: ["Python and SQL"],
    },
  ]);
  await open(page, made.id);
  const text = page.locator(".job-text p");
  await expect(text).toContainText(heard("Python and SQL", "You have it"));
  await text.evaluate((el) => getSelection()!.selectAllChildren(el));
  await page.keyboard.press("ControlOrMeta+c");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(LONG);
});

test("an answer without points marks nothing in the ad", async ({ page }) => {
  const made = await job(page, unique("Unmarked"), { posting: LONG });
  await judge(page, [
    {
      job: made,
      verdict: "maybe",
      reason: "Ask about the team.",
    },
  ]);
  await open(page, made.id);
  const opinion = isPhone(page)
    ? page.getByRole("article").filter({ has: title(page) })
    : page.getByRole("complementary", { name: "What to make of it" });
  await expect(
    opinion.getByText("Ask about the team.", { exact: true }),
  ).toBeVisible();
  await expect(page.locator("#content")).not.toContainText("points");
  await expect(page.locator(".q")).toHaveCount(0);
  await expect(page.getByText("Marked in this ad:")).toHaveCount(0);
});

test("a decision goes on with the next job, and after the last one to the page", async ({
  page,
}) => {
  const tag = unique("Next");
  const made = await jobs(page, tag, 2);
  await go(page, search(tag));
  await titleOf(page, made[0].title).click();
  await expect(title(page)).toHaveText(made[0].title);
  await expect(title(page)).toBeFocused();
  const previous = page.getByRole("button", { name: "Previous", exact: true });
  await expect(previous).toBeDisabled();
  await decide(page, "Circle it").click();
  await expect(title(page)).toHaveText(made[1].title);
  await expect.poll(() => triageOf(page, made[0].id)).toBe("shortlisted");
  await decide(page, "Put aside").click();
  await expect(
    page.getByRole("heading", { name: "No ad matches" }),
  ).toBeVisible();
  await expect.poll(() => triageOf(page, made[1].id)).toBe("dismissed");
  await expect(slip(page)).toContainText("Put aside");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(ad(page, made[1].title)).toBeVisible();
});

test("the keys of an opened job move on, decide and close", async ({
  page,
}) => {
  test.skip(isPhone(page), "The keyboard flow is the desktop's.");
  const tag = unique("Keys");
  const made = await jobs(page, tag, 3);
  await go(page, search(tag));
  await titleOf(page, made[0].title).focus();
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(made[0].title);
  await page.keyboard.press("j");
  await expect(title(page)).toHaveText(made[1].title);
  await page.keyboard.press("d");
  await expect(title(page)).toHaveText(made[2].title);
  await page.keyboard.press("z");
  await expect(title(page)).toHaveText(made[1].title);
  await page.keyboard.press("Escape");
  await expect(ads(page)).toHaveCount(3);
  await expect(titleOf(page, made[1].title)).toBeFocused();
});

test("a note is kept with a job, and a refused one keeps its words", async ({
  page,
}) => {
  const made = await job(page, unique("Notes"));
  await open(page, made.id);
  await page.getByText("Notes", { exact: true }).click();
  const field = page.getByLabel("A new note");
  await page.route("**/notes", (route) => route.abort(), { times: 1 });
  await field.fill("Ask who leads the team.");
  await page.getByLabel("Pin it at the top").check();
  await page.getByRole("button", { name: "Keep the note" }).click();
  await expect(page.getByText("Chai did not answer.")).toBeVisible();
  await expect(field).toHaveValue("Ask who leads the team.");
  await page.getByRole("button", { name: "Keep the note" }).click();
  await expect(page.getByRole("list", { name: "Notes" })).toContainText(
    "Ask who leads the team.",
  );
  await expect(page.getByText("Notes, 1 pinned")).toBeVisible();
  await expect(field).toHaveValue("");
  await page.getByText("History", { exact: true }).click();
  await expect(page.getByRole("list", { name: "History" })).toContainText(
    "Added by you",
  );
});

test("a note that is not kept yet is still there after a decision, its Undo and a new sign-in", async ({
  page,
}) => {
  const tag = unique("Begun");
  const [made, next] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await titleOf(page, made.title).click();
  const field = page.getByLabel("A new note");
  await page.getByText("Notes", { exact: true }).click();
  await field.fill("Ask about the shifts.");
  await decide(page, "Put aside").click();
  await expect(title(page)).toHaveText(next.title);
  await expect(field).toHaveValue("");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(title(page)).toHaveText(made.title);
  await expect(field).toBeVisible();
  await expect(field).toHaveValue("Ask about the shifts.");
  await signInAgain(page);
  await expect(field).toHaveValue("Ask about the shifts.");
  // Once it is kept nothing of it is left to type.
  await page.getByRole("button", { name: "Keep the note" }).click();
  await expect(page.getByRole("list", { name: "Notes" })).toContainText(
    "Ask about the shifts.",
  );
  await page.reload();
  await page.getByText("Notes, 1", { exact: true }).click();
  await expect(field).toHaveValue("");
});

const notesOf = async (page: Page, id: string) =>
  (await call(page, `/jobs/${id}/timeline`)).items.flatMap(
    ({ note }: { note?: { body: string } }) => (note ? [note.body] : []),
  );

test("a note is kept once, also after a lost answer and a new page", async ({
  page,
}) => {
  const made = await job(page, unique("Once"));
  await open(page, made.id);
  await page.getByText("Notes", { exact: true }).click();
  const field = page.getByLabel("A new note");
  const keep = page.getByRole("button", { name: "Keep the note" });
  await field.fill("Ask who leads the team.");
  await loseAnswerOf(page, "**/notes");
  await keep.click();
  await expect(page.getByText("Chai did not answer.")).toBeVisible();
  await page.reload();
  await expect(field).toHaveValue("Ask who leads the team.");
  await keep.click();
  await expect(field).toHaveValue("");
  expect(await notesOf(page, made.id)).toEqual(["Ask who leads the team."]);

  // With other words since then, the first ones are not kept a second time.
  await field.fill("Ask about the shifts.");
  await loseAnswerOf(page, "**/notes");
  await keep.click();
  await expect(page.getByText("Chai did not answer.")).toBeVisible();
  await field.fill("Ask about the night shifts.");
  await keep.click();
  await expect(
    page.getByText("What you sent before is kept already."),
  ).toBeVisible();
  await expect(field).toHaveValue("Ask about the night shifts.");
  expect(await notesOf(page, made.id)).toHaveLength(2);
  await keep.click();
  await expect(field).toHaveValue("");
  expect(await notesOf(page, made.id)).toHaveLength(3);
});

test("words typed while a note is being kept stay", async ({ page }) => {
  const made = await job(page, unique("Typing"));
  await open(page, made.id);
  await page.getByText("Notes", { exact: true }).click();
  const field = page.getByLabel("A new note");
  const { held, release } = hold();
  await page.route("**/notes", async (route) => {
    if (route.request().method() === "POST") await held;
    return route.continue();
  });
  await field.fill("first");
  await page.getByRole("button", { name: "Keep the note" }).click();
  await field.fill("first and more");
  release();
  await expect(page.getByRole("list", { name: "Notes" })).toContainText(
    "first",
  );
  await expect(field).toHaveValue("and more");
  await page.reload();
  await expect(field).toHaveValue("and more");
  expect(await notesOf(page, made.id)).toEqual(["first"]);
});

test("corrected details that this browser cannot keep hold the sheet open", async ({
  page,
}) => {
  const made = await job(page, unique("No room"));
  await open(page, made.id);
  await fillStore(page);
  await more(page, "Correct details");
  await sheet(page).getByLabel("Job title").fill("My own title");
  await page.keyboard.press("Escape");
  await expect(sheet(page).getByRole("alert")).toContainText(
    "This browser has no room for your draft.",
  );
  await expect(sheet(page).getByLabel("Job title")).toHaveValue("My own title");
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(title(page)).toHaveText("My own title");
});

test("going back loses nothing that this browser cannot keep", async ({
  page,
}) => {
  const made = await job(page, unique("Back"));
  await go(page, "settings");
  await open(page, made.id);
  const here = page.url();
  await fillStore(page);
  await more(page, "Correct details");
  const name = sheet(page).getByLabel("Job title");
  await name.fill("My own title");
  await page.goBack();
  await expect(sheet(page).getByRole("alert")).toContainText(
    "This browser has no room for your draft.",
  );
  await expect(name).toHaveValue("My own title");
  expect(page.url()).toBe(here);
  await sheet(page).getByRole("button", { name: "Throw it away" }).click();
  await expect(sheet(page)).toHaveCount(0);

  // Without a sheet the page holds it: it is there after coming back.
  const note = page.getByLabel("A new note");
  await page.getByText("Notes", { exact: true }).click();
  await note.fill("Ask about the team.");
  await page.goBack();
  await expect(page).toHaveURL(/#settings/);
  await page.goForward();
  await expect(note).toHaveValue("Ask about the team.");
});

test("a correction that is closed gives the focus back", async ({ page }) => {
  const made = await job(page, unique("Focus"));
  await open(page, made.id);
  await title(page).focus();
  await page.keyboard.press("e");
  const name = sheet(page).getByLabel("Job title");
  await expect(name).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(sheet(page)).toHaveCount(0);
  await expect(title(page)).toBeFocused();
  // Also after a second sheet took the place of the first.
  await page.keyboard.press("e");
  await name.fill("My own title");
  await call(page, `/jobs/${made.id}`, "PATCH", {
    expected_version: made.version,
    title: "Their title",
  });
  await name.press("Enter");
  await expect(sheet(page)).toContainText("changed in another window");
  await page.keyboard.press("Escape");
  await expect(sheet(page)).toHaveCount(0);
  await expect(title(page)).toBeFocused();
});

test("corrected details outlive the session, and Cancel throws them away", async ({
  page,
}) => {
  const made = await job(page, unique("Outlive"));
  await open(page, made.id);
  const name = sheet(page).getByLabel("Job title");
  await more(page, "Correct details");
  await name.fill("My own title");
  await signInAgain(page);
  await more(page, "Correct details");
  await expect(name).toHaveValue("My own title");
  // A change made meanwhile is still compared first.
  await page.keyboard.press("Escape");
  await expect(slip(page)).toContainText("Your draft stays in this browser.");
  await call(page, `/jobs/${made.id}`, "PATCH", {
    expected_version: made.version,
    title: "Their title",
  });
  await page.reload();
  await more(page, "Correct details");
  await expect(name).toHaveValue("My own title");
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(sheet(page)).toContainText("changed in another window");
  await sheet(page).getByRole("button", { name: "Take the other one" }).click();
  await expect(name).toHaveValue("Their title");
  await sheet(page).getByRole("button", { name: "Cancel" }).click();
  await more(page, "Correct details");
  await expect(name).toHaveValue("Their title");
});

test("details are corrected, and a change made elsewhere is compared first", async ({
  page,
}) => {
  const made = await job(page, unique("Correct"));
  await open(page, made.id);
  await more(page, "Correct details");
  await expect(sheet(page).getByLabel("Job title")).toHaveValue(made.title);
  await sheet(page).getByLabel("Job title").fill("My own title");
  // Another window is quicker.
  await call(page, `/jobs/${made.id}`, "PATCH", {
    expected_version: made.version,
    title: "Their title",
  });
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(sheet(page)).toContainText("changed in another window");
  await expect(sheet(page)).toContainText("My own title");
  await expect(sheet(page)).toContainText("Their title");
  await sheet(page).getByRole("button", { name: "Keep mine" }).click();
  await expect(sheet(page)).toHaveCount(0);
  await expect(title(page)).toHaveText("My own title");
  expect((await call(page, `/jobs/${made.id}`)).title).toBe("My own title");
});

test("an address is taken away, and one of another job is refused at its field", async ({
  page,
}) => {
  const url = `https://jobs.example.test/address/${Date.now()}`;
  const other = await job(page, unique("Other"), { url });
  const made = await job(page, unique("Address"), { url: `${url}/2` });
  await open(page, made.id);
  await more(page, "Correct details");
  const address = sheet(page).getByLabel("Address of the ad");
  await address.fill(other.url);
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(sheet(page)).toContainText("Another job has this address.");
  await expect(address).toHaveAttribute("aria-invalid", "true");
  expect((await call(page, `/jobs/${made.id}`)).url).toBe(made.url);
  await address.fill("");
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(sheet(page)).toHaveCount(0);
  await expect(page.getByRole("link", { name: /^Open the ad/ })).toHaveCount(0);
  expect((await call(page, `/jobs/${made.id}`)).url).toBe("");
});

test("beside the decision a link names the site of the ad", async ({
  page,
}) => {
  const url = `https://careers.a-very-long-name-of-a-company.example.test/${Date.now()}`;
  const made = await job(page, unique("Linked"), { url });
  await open(page, made.id);
  const link = page.getByRole("link", { name: /^Open the ad/ });
  await expect(link).toHaveText(
    "Open the ad on careers.a-very-long-name-of-a-company.example.test",
  );
  await expect(link).toHaveAttribute("href", url);
  await expect(link).toHaveAttribute("rel", "noreferrer noopener");
  await fitsViewport(page);
  // It is on the screen together with the buttons, before the ad is read.
  await settled(page);
  await expect(link).toBeInViewport();
  await expect(decide(page, "Circle it")).toBeInViewport();
});

test("the job and the desk name the other site without visiting it", async ({
  page,
}) => {
  const host = "careers.a-very-long-company-name.xn--bcher-kva.example.org";
  const link = page.getByRole("link", { name: /^See this job on/ });
  const visits: string[] = [];
  await page.route("https://*.example.org/**", async (route) => {
    visits.push(route.request().url());
    await route.abort();
  });
  for (const direct of [
    "https://careers.a-very-long-company-name.bücher.example.org/apply",
    "",
  ]) {
    const made = await job(page, unique("Baker"), {
      url: `https://board.example.org/${Date.now()}`,
      raw: { job_url_direct: direct },
    });
    await open(page, made.id);
    for (const place of ["job", "desk"]) {
      if (place === "desk") {
        const started = await call(page, "/applications/batch", "POST", {
          items: [{ job_id: made.id }],
        });
        await go(page, `applications/${started.items[0].result.id}`);
        await showControls(page);
      }
      await settled(page);
      await expect(
        page.getByRole("link", { name: "Open the ad on board.example.org" }),
      ).toBeVisible();
      if (direct) {
        await expect(link).toHaveText(`See this job on ${host}`);
        await expect(link).toHaveAttribute("href", direct);
        await expect(link).toHaveAttribute("rel", "noreferrer noopener");
        await fitsViewport(page);
      } else {
        await expect(link).toHaveCount(0);
      }
    }
  }
  expect(visits).toEqual([]);
});

test("where an ad was found is named, with a link to it there", async ({
  page,
}) => {
  const made = await job(page, unique("Site"), {
    url: `https://jobs.example.test/site/${Date.now()}`,
  });
  const recorded = `${made.url}/as-found`;
  let source: object = { source: "linkedin", site_url: recorded };
  await page.route(`**/api/v1/jobs/${made.id}`, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, ...source } });
  });
  await open(page, made.id);
  const facts = page.getByRole("complementary", { name: "What to make of it" });
  await expect(facts.getByRole("link", { name: "LinkedIn" })).toHaveAttribute(
    "href",
    recorded,
  );
  // Without an address of its own record chai names the site and links nowhere.
  source = { source: "linkedin", site_url: "" };
  await page.reload();
  await expect(facts).toContainText("LinkedIn");
  await expect(facts.getByRole("link", { name: "LinkedIn" })).toHaveCount(0);
});

test("a possible duplicate is kept as two jobs or merged into one", async ({
  page,
}) => {
  const name = `${unique("Twice")} Data Engineer`;
  const url = `https://jobs.example.test/twice/${Date.now()}`;
  /** One more record of the same vacancy. */
  const copy = (end: string) =>
    call(page, "/jobs", "POST", {
      title: name,
      company: "Northwind Data",
      location: "Zurich",
      posting: LONG,
      url: url + end,
    });
  const earlier = await copy("/a");
  const second = await copy("/b");
  await open(page, second.id);
  const callout = page.locator(".ch-trouble");
  await expect(callout).toContainText("This may be the same job as");
  await expect(callout).toContainText("Both have the same company");
  await callout.getByRole("button", { name: "Keep both" }).click();
  await expect(slip(page)).toContainText("Both stay, as two jobs.");
  await expect(callout).toHaveCount(0);
  const third = await copy("/c");
  await open(page, third.id);
  await callout.getByRole("button", { name: "Merge into one job" }).click();
  await expect(slip(page)).toContainText("is part of");
  expect((await call(page, `/jobs/${earlier.id}`)).postings).toHaveLength(2);

  // Each ad says who added it, also when a program did.
  const program = await connected(page);
  const theirs = await program("/jobs", "POST", {
    title: name,
    posting: LONG,
    url: `${url}/d`,
  });
  const { version } = await call(page, `/jobs/${earlier.id}`);
  await call(page, `/jobs/${theirs.id}/merge`, "POST", {
    target_id: earlier.id,
    target_version: version,
    expected_version: theirs.version,
  });
  await open(page, earlier.id);
  await more(page, "Where this job was found");
  await expect(sheet(page).getByText("You added it")).toHaveCount(2);
  await expect(sheet(page).getByText("Claude laptop added it")).toHaveCount(1);
});

test("the open sources sheet follows a job that gained another ad", async ({
  page,
}) => {
  await page.clock.install();
  const title = unique("Workshop planner");
  const address = `https://jobs.example.test/${Date.now()}`;
  const target = await call(page, "/jobs", "POST", {
    title,
    url: address + "/original",
    posting: LONG,
  });
  const program = await connected(page);
  const extra = await program("/jobs", "POST", {
    title,
    url: address + "/another",
    posting: LONG,
  });
  await open(page, target.id);
  await more(page, "Where this job was found");
  const found = sheet(page);
  await expect(found.getByText("You added it")).toHaveCount(1);
  await expect(found.getByText("Claude laptop added it")).toHaveCount(0);

  const { version } = await call(page, `/jobs/${target.id}`);
  const merged = await call(page, `/jobs/${extra.id}/merge`, "POST", {
    target_id: target.id,
    target_version: version,
    expected_version: extra.version,
  });
  expect(merged.postings).toHaveLength(2);
  const refreshed = page.waitForResponse(
    async (response) =>
      response.url().endsWith(`/api/v1/jobs/${target.id}`) &&
      response.request().method() === "GET" &&
      response.ok() &&
      (await response.json()).version === merged.version,
  );
  await page.clock.fastForward(30_001);
  await refreshed;
  await expect(found.getByText("You added it")).toHaveCount(1);
  await expect(found.getByText("Claude laptop added it")).toHaveCount(1);
});

/** Which address the key "o" opens in a new tab. */
async function openedByKey(page: Page) {
  await page.evaluate(() => {
    document.body.dataset.opened = "none";
    window.open = (to) => {
      document.body.dataset.opened = String(to);
      return null;
    };
  });
  await page.keyboard.press("o");
  return page.evaluate(() => document.body.dataset.opened);
}

for (const late of [false, true])
  test(`an ad that a program added is opened only by a press, below its address${late ? ", also when it is drawn late" : ""}`, async ({
    page,
  }) => {
    if (late) await drawLate(page);
    const program = await connected(page);
    // The first letter of the host is Cyrillic.
    const url = `https://\u0430ds.example.test/jobs/${Date.now()}?name=Alex+Example`;
    // What it says of the ad's site and of chai's own reading counts for nothing.
    const metadata = { source: "linkedin", extraction: "needs_text" };
    const added = await program("/jobs", "POST", {
      url,
      title: unique("Baker"),
      metadata,
    });
    expect(added.needs_text).toBe(true);
    /** The person's press, answered as if the ad had no text or was read. */
    let posting = "";
    let silent = true;
    await page.route("**/api/v1/jobs", async (route) => {
      if (route.request().method() !== "POST") return route.fallback();
      const body = route.request().postDataJSON();
      expect(body.url).toBe(added.url);
      if (posting) await route.fetch({ postData: { ...body, posting } });
      // An answer that is lost, before anything was read or after it.
      if (silent) return route.abort();
      return route.fulfill({ json: { ...added, created: false } });
    });
    await open(page, added.id);
    const main = page.getByRole("main");
    await expect(main).toContainText("Chai has not opened this ad yet.");
    await expect(main.locator("p strong")).toHaveText(
      /^xn--.+\.example\.test$/,
    );
    await expect(main).toContainText("?name=Alex+Example");
    await expect(main).toContainText("letters outside a to z");
    await fitsViewport(page);
    for (const theme of themes()) {
      await useTheme(page, theme);
      await page.reload();
      await expect(main).toContainText("letters outside a to z");
      expect(await findings(page)).toEqual([]);
    }

    await expect(main).toContainText("Claude laptop added it");
    await expect(main).not.toContainText("LinkedIn");
    await expect(main.getByRole("link", { name: /^Open the ad/ })).toHaveCount(
      1,
    );
    expect(await openedByKey(page)).toBe(added.url);
    await more(page, "Where this job was found");
    await expect(sheet(page)).toContainText("Claude laptop added it");
    await page.keyboard.press("Escape");

    // Without an answer nobody knows whether the ad was read.
    const load = main.getByRole("button", { name: "Load the ad" });
    await load.click();
    await expect(main.getByRole("alert")).toContainText(
      "Chai did not answer. The ad may still come.",
    );
    await expect(main).not.toContainText("It is not loaded.");
    silent = false;
    await load.click();
    const unread = main
      .locator(".ch-trouble")
      .filter({ hasText: "Chai could not read this ad." });
    await expect(unread).toContainText("Open it on their site");
    await expect(
      unread.getByRole("link", { name: /^Open the ad/ }),
    ).toHaveCount(1);
    await expect(main.getByRole("alert")).toHaveCount(0);
    posting = LONG;
    silent = true;
    await main.getByRole("button", { name: "Try again" }).click();
    await expect(main).toContainText("You build pipelines in Python and SQL");
    await expect(title(page)).toBeFocused();
    await expect(main).not.toContainText("Chai could not read this ad.");
  });

test("an address that can be read in two ways is text without a way to open it", async ({
  page,
}) => {
  const program = await connected(page);
  const url = `https://good.example.test/${Date.now()}`;
  const added = await program("/jobs", "POST", { url, title: unique("Baker") });
  const odd = "https://good.example.test\\.other.example.test/";
  await page.route("**/api/v1/jobs?*", async (route) => {
    const response = await route.fetch();
    const list = await response.json();
    for (const item of list.items) if (item.id === added.id) item.url = odd;
    await route.fulfill({ response, json: list });
  });
  await page.route(`**/api/v1/jobs/${added.id}*`, async (route) => {
    const response = await route.fetch();
    const job = await response.json();
    const found = { source_name: "An old feed", source_kind: "rss", url: odd };
    const seen = {
      first_seen_at: job.created_at,
      last_seen_at: job.created_at,
    };
    await route.fulfill({
      response,
      json: { ...job, url: odd, postings: [{ id: "old", ...found, ...seen }] },
    });
  });
  await open(page, added.id);
  const main = page.getByRole("main");
  await expect(main).toContainText("it can be read in two ways");
  await expect(main.getByText(odd)).toBeVisible();
  await expect(main.locator("p strong")).toHaveCount(0);
  await expect(main.getByRole("button", { name: "Load the ad" })).toHaveCount(
    0,
  );
  await expect(main.getByRole("link", { name: /^Open the ad/ })).toHaveCount(0);
  await expect(
    main.getByRole("button", { name: "Paste the full text" }),
  ).toBeVisible();
  expect(await openedByKey(page)).toBe("none");
  await more(page, "Where this job was found");
  await expect(sheet(page)).toBeVisible();
  await expect(sheet(page).getByRole("link")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.unrouteAll({ behavior: "wait" });
});

test("an ad that is stored in part is whole once the person says so", async ({
  page,
}) => {
  const program = await connected(page);
  const made = await program("/jobs", "POST", {
    title: unique("Baker"),
    url: `https://jobs.example.test/part/${Date.now()}`,
    posting: LONG,
    metadata: { description_complete: false },
  });
  await open(page, made.id);
  const notice = page.getByText("Only the first part of this ad could be read");
  await expect(notice).toBeVisible();
  // The rest of the text is there, so this is where the one link stands.
  const link = page.getByRole("link", {
    name: "Open the ad on jobs.example.test",
  });
  await expect(link).toHaveCount(1);
  await expect(page.locator(".ch-trouble").filter({ has: link })).toContainText(
    "Only the first part of this ad could be read",
  );
  await fitsViewport(page);
  // Another detail put right says nothing about the text.
  await more(page, "Correct details");
  await sheet(page).getByLabel("Place").fill("Basel");
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(slip(page)).toContainText("are kept");
  await expect(page.getByRole("main")).toContainText("Basel");
  await expect(notice).toBeVisible();
  await page.getByRole("button", { name: "Paste the full text" }).click();
  await sheet(page).getByLabel("Text of the ad").fill(LONG);
  await sheet(page).getByRole("button", { name: "Keep it" }).click();
  await expect(notice).toHaveCount(0);
  expect((await call(page, `/jobs/${made.id}`)).complete).toBe(true);
  await expect(link).toHaveCount(1);
});

test("a job is merged with one that is looked for", async ({ page }) => {
  const tag = unique("Merge");
  const [made, other] = await jobs(page, tag, 2);
  await open(page, made.id);
  await more(page, "Merge with another job");
  const merge = sheet(page).getByRole("button", { name: "Merge them" });
  await expect(merge).toBeDisabled();
  await sheet(page).getByLabel("Find it").fill(tag);
  await sheet(page).getByRole("radio", { name: other.title }).check();
  await merge.click();
  await expect(slip(page)).toContainText("is part of");
  const left = await call(page, `/jobs?q=${encodeURIComponent(tag)}`);
  expect(left.items.map((item: { id: string }) => item.id)).toEqual([other.id]);
});

test("two jobs with an open application each are not merged, and it says why", async ({
  page,
}) => {
  const tag = unique("Both open");
  const [made, other] = await jobs(page, tag, 2);
  await page.route("**/api/v1/jobs/*/merge", (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "application_in_progress",
          status: 409,
          message: "Close one active application before merging these jobs.",
        },
      },
    }),
  );
  await open(page, made.id);
  await more(page, "Merge with another job");
  await sheet(page).getByLabel("Find it").fill(tag);
  await sheet(page).getByRole("radio", { name: other.title }).check();
  await sheet(page).getByRole("button", { name: "Merge them" }).click();
  await expect(slip(page)).toContainText(
    "Both jobs have an open application. Close one of them, then merge.",
  );
});

test("forgetting asks first, says what goes, and offers to put aside", async ({
  page,
}) => {
  const tag = unique("Forget");
  const [made, other] = await jobs(page, tag, 2);
  await call(page, `/jobs/${made.id}/notes`, "POST", { body: "Synthetic." });
  await open(page, made.id);
  await more(page, "Forget for good");
  await expect(sheet(page)).toContainText("Its 1 note");
  await sheet(page)
    .getByRole("button", { name: "Put it aside instead" })
    .click();
  await expect.poll(() => triageOf(page, made.id)).toBe("dismissed");
  await open(page, other.id);
  await more(page, "Forget for good");
  await sheet(page).getByRole("button", { name: "Forget it for good" }).click();
  await expect(slip(page)).toContainText("Forgotten");
  await expect
    .poll(async () => (await call(page, `/jobs?q=${other.title}`)).total)
    .toBe(0);
});

test("a job that is gone says so and leads back", async ({ page }) => {
  await page.goto("/#jobs?job=0000");
  await expect(title(page)).toHaveText("This job is no longer here");
  await page.getByRole("link", { name: "Back to Jobs" }).click();
  await expect(title(page)).toHaveText("Jobs");
});

test("a job deleted in another window says so, and nothing more is decided about it", async ({
  page,
}) => {
  const tag = unique("Deleted");
  const [made, other] = await jobs(page, tag, 2);
  await go(page, search(tag));
  await titleOf(page, made.title).click();
  await expect(page.getByText("A new note")).toBeAttached();
  await call(page, "/jobs/bulk", "POST", {
    action: "forget",
    items: [{ id: made.id, expected_version: made.version }],
  });
  await decide(page, "Circle it").click();
  await expect(slip(page)).toContainText(
    `${made.title} was not circled. It is no longer here.`,
  );
  await expect(title(page)).toHaveText("This job is no longer here");
  await expect(title(page)).toBeFocused();
  await expect(decide(page, "Circle it")).toHaveCount(0);
  const sent = decisionsOf(page);
  await page.keyboard.press("d");
  await page.getByRole("button", { name: "Back to the jobs" }).click();
  await expect(ad(page, made.title)).toContainText("No longer here");
  await expect(ad(page, other.title)).toBeVisible();
  expect(sent).toEqual([]);
});

test("a job that cannot be read is an error with a way to try again", async ({
  page,
}) => {
  const made = await job(page, unique("Unread"));
  await page.route(`**/api/v1/jobs/${made.id}`, (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  await page.goto(`/#jobs?section=all&q=nothing&job=${made.id}`);
  await expect(page.getByText("Could not open this job")).toBeVisible();
  await page.unroute(`**/api/v1/jobs/${made.id}`);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(title(page)).toHaveText(made.title);
});

test("a phone decides at the thumb, above the places", async ({ page }) => {
  test.skip(!isPhone(page), "The phone's layout.");
  const tag = unique("Thumb");
  const [made] = await jobs(page, tag, 2);
  await open(page, made.id, `&q=${encodeURIComponent(tag)}`);
  const circle = decide(page, "Circle it");
  await settled(page);
  await expect(circle).toBeInViewport();
  const button = (await circle.boundingBox())!;
  const dock = (await page.locator(".ch-dock").boundingBox())!;
  expect(button.y + button.height).toBeLessThanOrEqual(dock.y);
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await expect(circle).toBeInViewport();
});

for (const theme of ["light", "dark"])
  test(`an opened job, its sheets and the other lists have no serious accessibility finding (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme as "light" | "dark"),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await page.reload();
    test.setTimeout(120_000);
    const tag = unique("Reachable");
    const [made, other] = await jobs(page, tag, 2);
    await rule(page, [made.id], "fits");
    await call(page, "/jobs/bulk", "POST", {
      action: "dismissed",
      items: [{ id: other.id, expected_version: 1 }],
    });
    for (const list of ["dismissed", "all"]) {
      await go(page, `jobs?section=${list}`);
      await settled(page);
      expect(await findings(page), list).toEqual([]);
      await fitsViewport(page);
    }
    await open(page, made.id);
    await page.getByText("Notes", { exact: true }).click();
    await page.getByText("History", { exact: true }).click();
    expect(await findings(page), "the job").toEqual([]);
    await fitsViewport(page);
    for (const name of [
      "Correct details",
      "Merge with another job",
      "Where this job was found",
      "Forget for good",
    ]) {
      await more(page, name);
      await expect(sheet(page)).toBeVisible();
      expect(await findings(page), name).toEqual([]);
      await page.keyboard.press("Escape");
      await expect(sheet(page)).toHaveCount(0);
    }
  });
