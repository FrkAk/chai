import { test, expect, type Page } from "./fixtures";
import { hold } from "./ads";
import { choosePhoto } from "./areas/profile";
import {
  JUNIOR,
  SENIOR,
  changeEntry,
  editEntry,
  entryByTitle,
  keep,
  lineMenu,
  linesOf,
  oneJob,
  review,
  sheet,
  slip,
  told,
  typeTwice,
} from "./cv";
import { call, findings, fitsViewport, go, isPhone, upload } from "./session";

// The sheets of Profile (#profile): about me, an entry with its lines and
// files, and the skills. Each test starts from the seeded workspace
// (fixtures.ts).

test("Profile opens while the photo is still loading", async ({ page }) => {
  const photo = hold();
  await page.route("**/api/v1/career/photo", async (route) => {
    await photo.held;
    await route.continue();
  });
  await go(page, "profile");
  try {
    await expect(
      page.getByRole("button", { name: "Edit about me" }),
    ).toBeVisible();
  } finally {
    photo.release();
  }
  await expect(page.getByRole("button", { name: "Add a photo" })).toBeVisible();
});

test("a failed photo read can be retried from Profile", async ({ page }) => {
  await page.route(
    "**/api/v1/career/photo",
    (route) => route.fulfill({ status: 422, json: {} }),
    { times: 1 },
  );
  await go(page, "profile");
  const error = page
    .getByRole("alert")
    .filter({ hasText: "Could not read the photo" });
  await expect(error).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Edit about me" }),
  ).toBeVisible();
  const retry = error.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(page.getByRole("button", { name: "Add a photo" })).toBeVisible();
});

test("the portrait leaves room for a long name and email", async ({ page }) => {
  await page.goto("/");
  const { version } = await call(page, "/career/profile");
  const name = "Alexandra Dominique Montgomery-Winterbourne";
  const email = "alexandra.dominique.montgomery-winterbourne@example.org";
  await call(page, "/career/profile", "PATCH", {
    expected_version: version,
    name,
    email,
  });
  await go(page, "profile");
  await choosePhoto(page);
  await page.getByRole("button", { name: "Keep photo" }).click();
  const change = page.getByRole("button", { name: "Change photo" });
  await expect(change).toBeVisible();
  const portrait = (await change.locator("img").boundingBox())!;
  const heading = (await page.getByRole("heading", { name }).boundingBox())!;
  const contact = (await page.getByText(email).boundingBox())!;
  const edit = (await page
    .getByRole("button", { name: "Edit about me" })
    .boundingBox())!;
  expect(edit.x + edit.width).toBeLessThanOrEqual(portrait.x);
  if (isPhone(page)) {
    expect(portrait.y).toBeGreaterThanOrEqual(heading.y + heading.height);
    expect(portrait.y).toBeGreaterThanOrEqual(contact.y + contact.height);
    expect(portrait.width).toBeGreaterThanOrEqual(96);
  } else {
    expect(portrait.x).toBeGreaterThanOrEqual(heading.x + heading.width);
    expect(portrait.x).toBeGreaterThanOrEqual(contact.x + contact.width);
    expect(portrait.y).toBeCloseTo(heading.y, 0);
    expect(portrait.width).toBeGreaterThanOrEqual(120);
  }
  await fitsViewport(page);
});

test("a photo is cropped locally, saved and removed from Profile", async ({
  page,
}) => {
  await go(page, "profile");
  await choosePhoto(page);
  await page.getByLabel("Zoom").press("ArrowRight");
  await page.getByLabel("Left to right").press("Home");
  const expected = await page
    .locator("canvas.cv-photo")
    .evaluate((node: HTMLCanvasElement) => node.toDataURL().split(",")[1]);
  await fitsViewport(page);
  await page.getByRole("button", { name: "Keep photo" }).click();
  const change = page.getByRole("button", { name: "Change photo" });
  await expect.soft(change).toBeFocused();
  await change.click();
  const saved = await call(page, "/career/photo");
  const rendered = await page.evaluate(async (png) => {
    const image = new Image();
    image.src = "data:image/png;base64," + png;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    canvas.getContext("2d")!.drawImage(image, 0, 0);
    return canvas.toDataURL().split(",")[1];
  }, saved.png);
  expect(rendered).toBe(expected);
  await expect(page.getByAltText("Current CV photo")).toBeVisible();
  await page.getByRole("button", { name: "Remove photo" }).click();
  await page.getByRole("button", { name: "Remove for good" }).click();
  await expect(page.getByRole("button", { name: "Add a photo" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add a photo" })).toBeFocused();
  expect((await call(page, "/career/photo")).png).toBeNull();
});

test("a saved photo removal can still be waiting for disk cleanup", async ({
  page,
}) => {
  await go(page, "profile");
  await choosePhoto(page);
  await page.getByRole("button", { name: "Keep photo" }).click();
  await page.getByRole("button", { name: "Change photo" }).click();
  await page.route("**/api/v1/career/photo?*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), cleanup_pending: true },
    });
  });
  await page.getByRole("button", { name: "Remove photo" }).click();
  await page.getByRole("button", { name: "Remove for good" }).click();
  await expect(page.getByRole("button", { name: "Add a photo" })).toBeVisible();
  await expect(slip(page)).toContainText("will clear the old photo from disk");
});

const line = (page: Page, number: number) =>
  page.getByRole("textbox", { name: `Line ${number}`, exact: true });
const aboutMe = async (page: Page) => {
  await page.getByRole("button", { name: "Edit about me" }).click();
  return sheet(page, "Edit about me");
};

test("about me is edited; leaving keeps a draft, Cancel throws it away", async ({
  page,
}) => {
  await go(page, "profile");
  const before = await call(page, "/career/profile");
  const about = await aboutMe(page);
  const what = about.getByLabel("What I am");
  await what.fill("Changed words");
  // Closing asks nothing: the draft stays, and the page says so.
  await page.keyboard.press("Escape");
  await expect(about).toHaveCount(0);
  await told(page, "1 change not kept yet. Your draft stays in this browser.");
  await page.reload();
  await page.getByRole("button", { name: "Go on editing about me" }).click();
  await expect(what).toHaveValue("Changed words");
  // Cancel throws it away, with one way back.
  await about.getByRole("button", { name: "Cancel" }).click();
  await told(page, "Threw away 1 change.");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(what).toHaveValue("Changed words");
  await about.getByRole("button", { name: "Cancel" }).click();
  expect(await call(page, "/career/profile")).toEqual(before);

  await aboutMe(page);
  await expect(what).toHaveValue(before.headline);
  await about.getByLabel("Phone").fill("+41 00 000 00 00");
  await keep(page);
  await told(page, "Kept.");
  const stored = await call(page, "/career/profile");
  expect(stored.phone).toBe("+41 00 000 00 00");
  // What the page does not show is kept as well.
  expect(stored.metadata).toEqual(before.metadata);
  await expect(page.getByText("+41 00 000 00 00")).toBeVisible();
});

test("an email that is not whole is said at its field, a link is added", async ({
  page,
}) => {
  await go(page, "profile");
  const about = await aboutMe(page);
  const email = about.getByLabel("Email");
  await email.fill("alex@");
  await keep(page);
  await expect(about.getByRole("alert")).toContainText("the whole address");
  await expect(email).toBeFocused();
  await email.fill("alex@example.org");
  await about.getByRole("button", { name: "Add a link" }).click();
  const links = about.getByRole("textbox", { name: /^Address of link/ });
  await links.last().fill("https://example.org/alex");
  await keep(page);
  await told(page, "Kept.");
  expect((await call(page, "/career/profile")).links.at(-1).url).toBe(
    "https://example.org/alex",
  );
});

test("an entry is kept with its place and dates, by the shortcut too", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByLabel("Employer").fill("Example Energy");
  await edit.getByLabel("Place").fill("Basel");
  await edit.getByRole("checkbox", { name: "Until now" }).uncheck();
  await edit.getByLabel("End year").fill("21");
  await edit.getByLabel("End year").blur();
  await expect(edit.getByRole("alert")).toContainText("four digits");
  // Only what is wrong is marked: the month is not.
  await expect(edit.getByLabel("End year")).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await expect(edit.getByLabel("End month")).not.toHaveAttribute(
    "aria-invalid",
  );
  await edit.getByLabel("End year").fill("2025");
  await edit.getByLabel("End month").selectOption({ label: "June" });
  await edit.getByLabel("In short").press("ControlOrMeta+Enter");
  await told(page, "Kept Example Energy.");
  const stored = await entryByTitle(page, SENIOR);
  expect(stored).toMatchObject({
    organization: "Example Energy",
    dates: { kind: "period", start: "2022-02", end: "2025-06" },
    metadata: { location: "Basel", team_size: 6 },
  });
  await expect(page.getByText("Example Energy, Basel")).toBeVisible();
  await expect(page.getByText("February 2022 to June 2025")).toBeVisible();
});

test("a job that was a student job says so and counts as one", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  const was = edit.getByLabel("What it was");
  await expect(was).toHaveValue("");
  await was.selectOption({ label: "Student job" });
  await edit.getByLabel("Level").selectOption({ label: "Mid-level" });
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect(await entryByTitle(page, SENIOR)).toMatchObject({
    employment: "student_job",
    metadata: {
      employment_kind: "student_job",
      job_level: "mid",
      team_size: 6,
    },
  });
  await expect(page.getByText("Student job, Example Labs")).toBeVisible();
  // The title says again what it was.
  await editEntry(page, SENIOR);
  await was.selectOption({ label: "As the title says" });
  await keep(page);
  await expect(page.getByText("Student job, ")).toHaveCount(0);
  const { metadata } = await entryByTitle(page, SENIOR);
  expect(metadata.employment_kind).toBeUndefined();
});

test("the ground of a long sheet goes as far as its fields", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await expect(edit.getByRole("button", { name: "Keep it" })).toBeVisible();
  expect(
    await edit.locator(".ch-sheet").evaluate((sheet) => {
      const last = sheet.querySelector(".in")!.getBoundingClientRect();
      return sheet.getBoundingClientRect().bottom - last.bottom;
    }),
  ).toBeGreaterThanOrEqual(0);
});

test("lines are added, checked, always used, moved and taken out", async ({
  page,
}) => {
  await go(page, "profile");
  await editEntry(page, SENIOR);
  await lineMenu(page, 4, "Yes, it is true");
  // Enter begins the next line.
  await line(page, 4).press("Enter");
  await expect(line(page, 5)).toBeFocused();
  await line(page, 5).fill("Mentored two junior engineers.");
  await lineMenu(page, 5, "Always in my CV");
  await lineMenu(page, 1, "Move down");
  // The keyboard moves the line it is in.
  await line(page, 5).press("Alt+ArrowUp");
  await lineMenu(page, 3, "Take it out");
  await keep(page);
  await told(page, "Kept Example Labs.");
  const items = await linesOf(page, SENIOR);
  expect(items.map((item) => item.text)).toEqual([
    "Moved reporting queries to PostgreSQL and cut their time by 70%.",
    "Built Python pipelines that process 40 million measurements a day.",
    "Mentored two junior engineers.",
    "Led the migration of 14 pipelines to a new scheduler.",
  ]);
  expect(items[2]).toMatchObject({ approved: true, always_include: true });
  expect(items.every((item) => item.approved)).toBe(true);
});

test("a line that is too long is said, and nothing of it is cut off", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await line(page, 1).fill("a".repeat(5010));
  const said = edit.getByRole("alert");
  await expect(said).toHaveText(
    "This is 10 characters too long. It has 5,010, and 5,000 fit.",
  );
  await expect(line(page, 1)).toHaveValue("a".repeat(5010));
  await keep(page);
  await expect(line(page, 1)).toBeFocused();
  // It stands below the line and leaves the line its width.
  const [words, below, next] = await Promise.all(
    [line(page, 1), said, line(page, 2)].map((part) => part.boundingBox()),
  );
  expect(below!.y).toBeGreaterThanOrEqual(words!.y + words!.height);
  expect(words!.width).toBe(next!.width);
  await line(page, 1).fill("Short again.");
  await expect(said).toHaveCount(0);
  await keep(page);
  await expect(edit).toHaveCount(0);
});

test("a line is moved by dragging its handle", async ({ page }) => {
  test.skip(isPhone(page), "Touch moves it the same way.");
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  const row = (number: number) =>
    edit.locator(".cv-line").filter({ has: line(page, number) });
  await line(page, 1).scrollIntoViewIfNeeded();
  const words = await line(page, 1).inputValue();
  const grip = (await row(1).locator(".ch-grip").boundingBox())!;
  const to = (await row(2).boundingBox())!;
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(grip.x, to.y + to.height - 2, { steps: 6 });
  await page.mouse.up();
  await expect(line(page, 2)).toHaveValue(words);
});

test("an entry is added where its dates put it", async ({ page }) => {
  await go(page, "profile");
  const before = await entryByTitle(page, SENIOR);
  await page.getByRole("button", { name: "Add work" }).click();
  const add = sheet(page, "Add work");
  await add.getByLabel("Employer").fill("Example Fusion");
  // A name is needed; its field says so and has the focus.
  await keep(page);
  await expect(add.getByRole("alert")).toHaveText("This cannot be empty.");
  await expect(add.getByLabel("Job title")).toBeFocused();
  await add.getByLabel("Job title").fill("Staff engineer");
  await add.getByLabel("Start year").fill("2024");
  await add.getByRole("checkbox", { name: "Until now" }).check();
  await add.getByRole("button", { name: "Add a line" }).click();
  await line(page, 1).fill("Set up the data platform.");
  await keep(page);
  await told(page, "Kept Example Fusion.");
  await expect(
    page
      .getByRole("region", { name: "Work" })
      .getByRole("heading", {
        level: 3,
      })
      .first(),
  ).toHaveText("Staff engineer");
  expect(await entryByTitle(page, SENIOR)).toEqual(before);
  expect(await entryByTitle(page, "Staff engineer")).toMatchObject({
    kind: "experience",
    organization: "Example Fusion",
    verified: true,
  });
  expect(await linesOf(page, "Staff engineer")).toMatchObject([
    { approved: true },
  ]);
});

test("a language is a name and how well it is spoken", async ({ page }) => {
  await go(page, "profile");
  await page.getByRole("button", { name: "Add something else" }).click();
  const add = sheet(page, /^Add (something else|a language)$/);
  await add.getByLabel("Kind").selectOption({ label: "Language" });
  await expect(add.getByLabel("Start year")).toHaveCount(0);
  await add.getByRole("textbox", { name: "Language" }).fill("Italian");
  await add.getByLabel("How well").fill("B1");
  await keep(page);
  await told(page, "Kept Italian.");
  expect(await entryByTitle(page, "Italian")).toMatchObject({
    kind: "language",
    narrative: "B1",
  });
});

test("files are added and taken out when the entry is kept", async ({
  page,
}) => {
  await go(page, "profile");
  const { id } = await entryByTitle(page, SENIOR);
  await upload(page, "career", id, "old.pdf", Buffer.from("%PDF-1.4\n"));
  await page.reload();
  const edit = await editEntry(page, SENIOR);
  const chooser = page.waitForEvent("filechooser");
  await edit.getByRole("button", { name: "Add a file" }).click();
  await (
    await chooser
  ).setFiles({
    name: "reference.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Synthetic reference"),
  });
  await edit.getByRole("button", { name: "Take out old.pdf" }).click();
  const names = async () =>
    (await call(page, `/files?owner_type=career&owner_id=${id}`)).items.map(
      (file: { name: string }) => file.name,
    );
  expect(await names()).toEqual(["old.pdf"]);
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect(await names()).toEqual(["reference.txt"]);
  await expect(page.getByRole("link", { name: "reference.txt" })).toBeVisible();
});

test("an entry is deleted after the sheet says what goes and what stays", async ({
  page,
}) => {
  await go(page, "profile");
  const title = "Synthetic project 03";
  const { id } = await entryByTitle(page, title);
  await upload(
    page,
    "career",
    id,
    "note.txt",
    Buffer.from("Ref"),
    "text/plain",
  );
  await page.reload();
  const edit = await editEntry(page, title);
  await edit.getByRole("button", { name: "Delete this entry" }).click();
  const ask = sheet(page, "Delete an entry");
  await expect(ask).toContainText(`Delete ${title}, Example Labs?`);
  await expect(ask).toContainText("The entry and its 1 line");
  await expect(ask).toContainText("1 file");
  await expect(ask).toContainText("CVs you already made keep their copy");
  await ask.getByRole("button", { name: "Keep it" }).click();
  expect(await entryByTitle(page, title)).toBeDefined();
  await edit.getByRole("button", { name: "Delete this entry" }).click();
  await ask.getByRole("button", { name: "Delete it" }).click();
  await told(page, `Deleted: ${title}, Example Labs.`);
  await expect(edit).toHaveCount(0);
  expect(await entryByTitle(page, title)).toBeUndefined();
});

test("a skill is taken out of every entry and comes back with Undo", async ({
  page,
}) => {
  await go(page, "profile");
  const skillsOf = async (title: string) =>
    (await entryByTitle(page, title)).skills;
  const [senior, junior] = [await skillsOf(SENIOR), await skillsOf(JUNIOR)];
  await page.getByRole("button", { name: "Edit skills" }).click();
  const edit = sheet(page, "Edit skills");
  // Each skill says where it stands.
  const docker = edit.locator(".ch-row").filter({ hasText: "Docker" });
  await expect(docker).toContainText(JUNIOR);
  await docker.getByRole("button", { name: "Take out Docker" }).click();
  await edit.getByLabel("Add a skill").fill("Rust");
  await keep(page);
  await told(page, "Took out Docker.");
  expect(await skillsOf(JUNIOR)).toEqual(
    junior.filter((skill: string) => skill !== "Docker"),
  );
  // Without an entry for skills the first new one makes it.
  expect(await entryByTitle(page, "Skills")).toMatchObject({
    kind: "skill",
    skills: ["Rust"],
  });
  await slip(page, "Took out").getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => skillsOf(JUNIOR)).toEqual(junior);
  expect(await skillsOf(SENIOR)).toEqual(senior);
});

test("a skill that stops half way says where, and is not sent twice", async ({
  page,
}) => {
  await go(page, "profile");
  const { id } = await entryByTitle(page, JUNIOR);
  await page.getByRole("button", { name: "Edit skills" }).click();
  const edit = sheet(page, "Edit skills");
  await edit.getByRole("button", { name: "Take out Python" }).click();
  await page.route(
    `**/api/v1/career/entries/${id}`,
    (route) => route.fulfill({ status: 422, json: {} }),
    { times: 1 },
  );
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    `A part is kept, the rest is not. It stopped at ${JUNIOR}.`,
  );
  await keep(page);
  await told(page, "Took out Python.");
  expect((await entryByTitle(page, SENIOR)).skills).not.toContain("Python");
  expect((await entryByTitle(page, JUNIOR)).skills).not.toContain("Python");
});

test("a change in another window goes together with mine by itself", async ({
  page,
}) => {
  await go(page, "profile");
  const about = await aboutMe(page);
  await about.getByLabel("What I am").fill("My own words");
  const { version } = await call(page, "/career/profile");
  await call(page, "/career/profile", "PATCH", {
    expected_version: version,
    location: "Geneva",
  });
  await keep(page);
  await told(page, "Kept.");
  expect(await call(page, "/career/profile")).toMatchObject({
    headline: "My own words",
    location: "Geneva",
  });
});

for (const mine of [true, false])
  test(`the same field changed twice is shown twice, and ${mine ? "mine" : "the other one"} is taken`, async ({
    page,
  }) => {
    await go(page, "profile");
    const edit = await editEntry(page, SENIOR);
    const title = edit.getByLabel("Job title");
    await title.fill("Platform engineer");
    // The other window also hides a line.
    const [bullet] = await linesOf(page, SENIOR);
    await review(page, "highlight", bullet, { visibility: "hidden" });
    await changeEntry(page, SENIOR, { title: "Data engineer" });
    await keep(page);
    const both = sheet(page, "Changed somewhere else");
    await expect(both).toContainText("Platform engineer");
    await expect(both).toContainText("Data engineer");
    // It can wait: the sheet below still has what was typed.
    await both.getByRole("button", { name: "Close" }).click();
    await expect(title).toHaveValue("Platform engineer");
    await changeEntry(page, "Data engineer", { title: "Lead engineer" });
    await keep(page);
    await expect(both).toContainText("Lead engineer");
    expect(await findings(page)).toEqual([]);
    if (mine) {
      await both.getByRole("button", { name: "Keep mine" }).click();
      await told(page, "Kept Example Labs.");
    } else {
      await both.getByRole("button", { name: "Take the other one" }).click();
      await expect(title).toHaveValue("Lead engineer");
      await edit.getByRole("button", { name: "Cancel" }).click();
    }
    const now = mine ? "Platform engineer" : "Lead engineer";
    expect((await linesOf(page, now))[0].visibility).toBe("hidden");
  });

for (const { what, title, yes, change, found } of [
  {
    what: "an entry",
    title: JUNIOR,
    yes: async (page: Page) => {
      await page.getByText("More choices").click();
      await page.getByLabel("I have read this, and it is true").check();
    },
    change: (page: Page) =>
      changeEntry(page, JUNIOR, { narrative: "Led forty people." }),
    found: async (page: Page) => {
      const { narrative, verified } = await entryByTitle(page, JUNIOR);
      return { text: narrative, checked: verified };
    },
  },
  {
    what: "a line",
    title: SENIOR,
    yes: (page: Page) => lineMenu(page, 4, "Yes, it is true"),
    change: async (page: Page) => {
      const { id, version } = (await linesOf(page, SENIOR))[3];
      await call(page, `/career/highlights/${id}`, "PATCH", {
        expected_version: version,
        text: "Led forty people.",
      });
    },
    found: async (page: Page) => {
      const { text, approved } = (await linesOf(page, SENIOR))[3];
      return { text, checked: approved };
    },
  },
])
  for (const mine of [true, false])
    test(`a yes to ${what} is not kept for words from another window (${mine ? "mine" : "theirs"})`, async ({
      page,
    }) => {
      await go(page, "profile");
      const { text } = await found(page);
      const edit = await editEntry(page, title);
      await yes(page);
      await change(page);
      await keep(page);
      const both = sheet(page, "Changed somewhere else");
      await expect(both).toContainText("Led forty people.");
      expect(await found(page)).toEqual({
        text: "Led forty people.",
        checked: false,
      });
      if (mine) {
        await both.getByRole("button", { name: "Keep mine" }).click();
        await told(page, /^Kept /);
        expect(await found(page)).toEqual({ text, checked: true });
        return;
      }
      await both.getByRole("button", { name: "Take the other one" }).click();
      await expect(both).toHaveCount(0);
      await keep(page);
      await expect(edit).toHaveCount(0);
      expect(await found(page)).toEqual({
        text: "Led forty people.",
        checked: false,
      });
    });

/** The names under which this browser keeps drafts. */
const drafts = (page: Page) =>
  page.evaluate(() =>
    Object.keys(localStorage).filter((key) => key.startsWith("chai-draft:")),
  );
/** Type something into my profile and leave it as a draft. */
async function leaveDraft(page: Page) {
  await go(page, "profile");
  const about = await aboutMe(page);
  await about.getByLabel("What I am").fill("Words nobody else may read");
  await page.keyboard.press("Escape");
  await expect(about).toHaveCount(0);
  expect(await drafts(page)).toHaveLength(1);
}
const password = (page: Page) => page.locator("input[name=password]");

test("signing out leaves nothing of the CV, in any window", async ({
  page,
  context,
}) => {
  await leaveDraft(page);
  const second = await context.newPage();
  await go(second, "profile");
  await second.getByRole("button", { name: "Go on editing about me" }).click();
  await sheet(second, "Edit about me")
    .getByLabel("What I am")
    .fill("Words that are still being typed");
  await go(page, "more");
  await page
    .getByRole("main")
    .getByRole("button", { name: "Sign out" })
    .click();
  for (const window of [page, second]) {
    await expect(password(window)).toBeVisible();
    expect(await drafts(window)).toEqual([]);
  }
});

test("a session that ran out keeps the drafts for its own workspace only", async ({
  page,
  context,
}) => {
  await leaveDraft(page);
  /** Sign in after the session ran out. */
  const again = async () => {
    await context.clearCookies();
    await page.reload();
    await password(page).fill("synthetic-browser-password");
    await page.getByRole("button", { name: "Open the door" }).click();
  };
  const goOn = page.getByRole("button", { name: "Go on editing about me" });
  await again();
  await expect(goOn).toBeVisible();
  // Another workspace answers at this address now.
  await page.evaluate(() => localStorage.setItem("chai-drafts-of", "other"));
  await again();
  await expect(
    page.getByRole("button", { name: "Edit about me" }),
  ).toBeVisible();
  await expect(goOn).toHaveCount(0);
  expect(await drafts(page)).toEqual([]);
});

test("the shortcut closes an unchanged sheet without a write or a word", async ({
  page,
}) => {
  await go(page, "profile");
  let writes = 0;
  await page.route("**/api/v1/career/profile", (route) => {
    if (route.request().method() === "PATCH") writes++;
    return route.continue();
  });
  const about = await aboutMe(page);
  await about.getByLabel("What I am").press("ControlOrMeta+Enter");
  await expect(about).toHaveCount(0);
  expect(writes).toBe(0);
  await expect(slip(page, "Kept")).toHaveCount(0);
});

test("a slow save locks the sheet; a refusal gives it back with the draft", async ({
  page,
}) => {
  await go(page, "profile");
  const about = await aboutMe(page);
  const what = about.getByLabel("What I am");
  await what.fill("Platform engineer");
  let release = () => {};
  const wait = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    "**/api/v1/career/profile",
    async (route) => {
      await wait;
      await route.fulfill({ status: 422, json: {} });
    },
    { times: 1 },
  );
  await what.press("ControlOrMeta+Enter");
  await expect(about.getByRole("button", { name: /^Keeping/ })).toBeVisible();
  await expect(what).toBeDisabled();
  await expect(
    about.getByRole("button", { name: "Add a link" }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(about).toBeVisible();
  release();
  await expect(about.getByRole("alert")).toContainText("This was not kept.");
  await expect(what).toBeEditable();
  await expect(what).toHaveValue("Platform engineer");
  await keep(page);
  await told(page, "Kept.");
  expect((await call(page, "/career/profile")).headline).toBe(
    "Platform engineer",
  );
});

test("an answer that is lost is not called unkept", async ({ page }) => {
  await go(page, "profile");
  const edit = await editEntry(page, JUNIOR);
  await edit.getByLabel("Job title").fill("Platform engineer");
  await page.route("**/api/v1/career/entries/*", (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    "Chai could not confirm that this was kept.",
  );
});

test("a new entry whose answer was lost is created once", async ({ page }) => {
  await go(page, "profile");
  await page.getByRole("button", { name: "Add a project" }).click();
  const add = sheet(page, "Add a project");
  await add.getByLabel("What it is called").fill("Repair map");
  await page.route(
    "**/api/v1/career/entries",
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await keep(page);
  await expect(add.getByRole("alert")).toBeVisible();
  await keep(page);
  await told(page, "Kept Repair map.");
  const { items } = await call(page, "/career/entries?q=Repair%20map");
  expect(items).toHaveLength(1);
});

test("a new entry whose answer was lost is kept after a reload, as it reads then", async ({
  page,
}) => {
  await go(page, "profile");
  await page.getByRole("button", { name: "Add a project" }).click();
  const add = sheet(page, "Add a project");
  await add.getByLabel("What it is called").fill("Repair map");
  // It is stored, but chai cannot be reached to say so.
  await page.route("**/api/v1/career/**", async (route) => {
    if (route.request().method() === "POST") await route.fetch();
    await route.abort();
  });
  await keep(page);
  await expect(add.getByRole("alert")).toContainText(
    "Chai could not confirm that this was kept.",
  );
  await page.unroute("**/api/v1/career/**");
  await page.reload();
  await page.getByRole("button", { name: "Add a project" }).click();
  await expect(add.getByLabel("What it is called")).toHaveValue("Repair map");
  await add.getByLabel("What it is called").fill("Repair map of Porto");
  await keep(page);
  await told(page, "Kept Repair map of Porto.");
  const { items } = await call(page, "/career/entries?q=Repair%20map");
  expect(items.map((item: { title: string }) => item.title)).toEqual([
    "Repair map of Porto",
  ]);
});

test("a refusal half way says so, and the rest is still there", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByLabel("Employer").fill("Example Energy");
  await line(page, 1).fill("Ran a workshop.");
  await page.route(
    "**/api/v1/career/highlights/*",
    (route) => route.fulfill({ status: 422, json: {} }),
    { times: 1 },
  );
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    "A part is kept, the rest is not.",
  );
  expect((await entryByTitle(page, SENIOR)).organization).toBe(
    "Example Energy",
  );
  const texts = async () =>
    (await linesOf(page, SENIOR)).map((item) => item.text);
  expect(await texts()).not.toContain("Ran a workshop.");
  await expect(line(page, 1)).toHaveValue("Ran a workshop.");
  await keep(page);
  await told(page, "Kept Example Energy.");
  expect(await texts()).toContain("Ran a workshop.");
});

test("a line that was deleted is not deleted again after a failed read", async ({
  page,
}) => {
  await go(page, "profile");
  const [first, second] = await linesOf(page, SENIOR);
  const edit = await editEntry(page, SENIOR);
  await lineMenu(page, 1, "Take it out");
  await line(page, 1).fill("Ran a workshop.");
  await call(page, `/career/highlights/${second.id}`, "PATCH", {
    expected_version: second.version,
    text: "Edited elsewhere.",
  });
  let deletions = 0;
  await page.route("**/api/v1/career/highlights/*", (route) => {
    if (route.request().method() === "DELETE") deletions++;
    return route.continue();
  });
  const lists = /\/api\/v1\/career\/highlights\?/;
  await page.route(lists, (route) => route.fulfill({ status: 400, json: {} }));
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    "Chai could not read it again. What you typed is still here.",
  );
  await expect(line(page, 1)).toHaveValue("Ran a workshop.");
  await page.unroute(lists);
  await keep(page);
  // Both windows changed the line, so it is shown before it is written over.
  const both = sheet(page, "Changed somewhere else");
  await expect(both).toContainText("Edited elsewhere.");
  await both.getByRole("button", { name: "Keep mine" }).click();
  await told(page, "Kept Example Labs.");
  expect(deletions).toBe(1);
  const stored = await linesOf(page, SENIOR);
  expect(stored.map(({ id }) => id)).not.toContain(first.id);
  expect(stored).toContainEqual(
    expect.objectContaining({ id: second.id, text: "Ran a workshop." }),
  );
});

test("a line can follow the last database position", async ({ page }) => {
  await go(page, "profile");
  const last = (await linesOf(page, SENIOR))[3];
  // Send the stored integer without rounding it in JavaScript.
  await page.route(
    `**/career/highlights/${last.id}`,
    (route) =>
      route.continue({
        postData: `{"expected_version":${last.version},"position":9223372036854775807}`,
      }),
    { times: 1 },
  );
  await call(page, `/career/highlights/${last.id}`, "PATCH", {
    expected_version: last.version,
  });
  await page.reload();
  const edit = await editEntry(page, SENIOR);
  await line(page, 4).fill("Led a workshop.");
  await edit.getByRole("button", { name: "Add a line" }).click();
  await line(page, 5).fill("Led another workshop.");
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect((await linesOf(page, SENIOR)).slice(-2)).toMatchObject([
    { id: last.id, text: "Led a workshop.", position: 2 ** 63 },
    { text: "Led another workshop.", position: 2 ** 63 },
  ]);
});

test("a line whose review was refused is stored once, and can go again", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByRole("button", { name: "Add a line" }).click();
  await line(page, 5).fill("Ran a workshop.");
  const refuse = () =>
    page.route(
      "**/api/v1/career/review",
      (route) => route.fulfill({ status: 422, json: {} }),
      { times: 1 },
    );
  await refuse();
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    "A part is kept, the rest is not.",
  );
  await keep(page);
  await told(page, "Kept Example Labs.");
  const added = async () =>
    (await linesOf(page, SENIOR)).filter(
      (item) => item.text === "Ran a workshop.",
    );
  expect(await added()).toMatchObject([{ approved: true }]);

  // Refused and then taken out: the stored line goes.
  await editEntry(page, SENIOR);
  await edit.getByRole("button", { name: "Add a line" }).click();
  await line(page, 6).fill("Ran two workshops.");
  await refuse();
  await keep(page);
  await expect(edit.getByRole("alert")).toBeVisible();
  // The answer to the save before is not taken for one to this.
  await expect(slip(page, "Kept Example Labs.")).toHaveCount(0);
  await lineMenu(page, 6, "Take it out");
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect((await linesOf(page, SENIOR)).map((item) => item.text)).not.toContain(
    "Ran two workshops.",
  );
});

test("an entry deleted in another window leaves what was typed", async ({
  page,
}) => {
  await go(page, "profile");
  const title = "Synthetic project 04";
  const edit = await editEntry(page, title);
  await edit.getByLabel("In short").fill("Words that took long to write.");
  const { id, version } = await entryByTitle(page, title);
  await call(
    page,
    `/career/entries/${id}?expected_version=${version}`,
    "DELETE",
  );
  await keep(page);
  await expect(edit.getByRole("alert")).toContainText(
    "This was deleted in another window.",
  );
  await expect(edit.getByLabel("In short")).toHaveValue(
    "Words that took long to write.",
  );
});

test("the sheet fits a narrow window and passes axe", async ({ page }) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByText("More choices").click();
  expect(await findings(page)).toEqual([]);
  await page.setViewportSize({ width: 320, height: 640 });
  await fitsViewport(page);
  expect(
    await edit.evaluate((box) => box.scrollWidth - box.clientWidth),
  ).toBeLessThanOrEqual(0);
  await page.keyboard.press("Escape");
  await expect(edit).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: `Edit ${SENIOR}`, exact: true }),
  ).toBeFocused();
});

test("titles at one employer can stand apart and come back together", async ({
  page,
}) => {
  await page.goto("/");
  for (const [title, start, end] of [
    ["Planner", "2020", "2021"],
    ["Lead planner", "2022", "2025"],
  ]) {
    await call(page, "/career/entries", "POST", {
      title,
      organization: "Elm Works",
      dates: { kind: "period", start, end },
    });
  }
  await go(page, "profile");
  const heading = page.getByRole("heading", { name: "Elm Works" });
  await expect(heading).toBeVisible();
  for (const separate of [true, false]) {
    const form = await editEntry(page, "Lead planner");
    await form
      .getByRole("checkbox", { name: /Show this title separately/ })
      .setChecked(separate);
    await keep(page);
    await expect(form).toBeHidden();
    await expect(heading).toHaveCount(separate ? 0 : 1);
  }
  await fitsViewport(page);
});

test("a project moves under its job and back without changing its facts", async ({
  page,
}) => {
  await page.goto("/");
  const job = await entryByTitle(page, SENIOR);
  await call(page, "/career/entries", "POST", {
    kind: "project",
    title: "Rail map",
    dates: { kind: "period", start: "2025", current: true },
    narrative: "Mapped four routes.",
  });
  await go(page, "profile");
  for (const id of [job.id, ""]) {
    const form = await editEntry(page, "Rail map");
    await form.getByLabel("Job for this project").selectOption(id);
    await keep(page);
    await expect(form).toBeHidden();
    const area = page.getByRole("region", {
      name: id ? "Work" : "Projects",
      exact: true,
    });
    await expect(area.getByRole("article", { name: "Rail map" })).toContainText(
      "Mapped four routes.",
    );
    await expect
      .poll(async () => (await entryByTitle(page, "Rail map")).job_id ?? null)
      .toBe(id || null);
    await fitsViewport(page);
  }
});

/** The two fields for the names of the projects, the newer period first. */
const projectNames = (page: Page) =>
  page
    .getByRole("form", { name: "What did you work on?" })
    .getByRole("textbox");

test("one job typed twice becomes one job with two projects, and Undo splits it", async ({
  page,
}) => {
  await page.goto("/");
  await typeTwice(page);
  await go(page, "profile");
  await expect(oneJob(page)).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await page.getByRole("button", { name: "Yes, one job" }).press("Enter");
  const newer = page.getByLabel("September 2022 to December 2024");
  const older = page.getByLabel("March 2021 to August 2022");
  await expect(newer).toBeFocused();
  await expect(newer).toHaveValue("");
  await newer.fill("One control system");
  await newer.press("Enter");
  await expect(older).toBeFocused();
  await expect(older).toHaveAccessibleDescription("This cannot be empty.");
  expect(await findings(page)).toEqual([]);
  if (isPhone(page)) await page.setViewportSize({ width: 360, height: 740 });
  await fitsViewport(page);

  // Cancel keeps what was typed.
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(
    page.getByRole("button", { name: "Yes, one job" }),
  ).toBeFocused();
  await page.getByRole("button", { name: "Yes, one job" }).click();
  await expect(newer).toHaveValue("One control system");
  await older.fill("New bottling line");
  await older.press("Enter");

  const made = slip(page, "Made it one job.");
  await expect(made).toBeVisible();
  const jobs = page.getByRole("article", { name: "Automation engineer" });
  await expect(jobs).toHaveCount(1);
  await expect(jobs).toContainText("Elm Works");
  await expect(jobs).toContainText("March 2021 to December 2024");
  for (const [name, line] of [
    ["One control system", "Put six packing lines on one control system."],
    ["New bottling line", "Brought a new bottling line into service."],
  ]) {
    const project = page.getByRole("article", { name, exact: true });
    await expect(project).toContainText("Project");
    await expect(project).toContainText(line);
  }
  await expect(oneJob(page)).toBeHidden();
  await fitsViewport(page);

  await made.getByRole("button", { name: "Undo" }).click();
  await expect(oneJob(page)).toBeVisible();
  await expect(jobs).toHaveCount(2);
  await expect(
    page.getByRole("article", { name: "One control system" }),
  ).toHaveCount(0);
});

test("jobs that were kept apart are not asked about again, and Undo asks", async ({
  page,
}) => {
  await page.goto("/");
  await typeTwice(page);
  await go(page, "profile");
  const jobs = page.getByRole("article", { name: "Automation engineer" });
  await page.getByRole("button", { name: "No, keep them apart" }).click();
  const apart = slip(page, "Kept them apart.");
  await expect(apart).toBeVisible();
  await expect(oneJob(page)).toBeHidden();
  await expect(jobs).toHaveCount(2);
  await expect(jobs.filter({ hasText: "Elm Works" })).toHaveCount(2);
  await apart.getByRole("button", { name: "Undo" }).click();
  await expect(oneJob(page)).toBeVisible();
  await page.getByRole("button", { name: "No, keep them apart" }).click();
  await expect(apart).toBeVisible();
  await page.reload();
  await expect(jobs).toHaveCount(2);
  await expect(oneJob(page)).toBeHidden();
});

test("the names stay when a job was changed in another window", async ({
  page,
}) => {
  await page.goto("/");
  await typeTwice(page);
  await go(page, "profile");
  await page.getByRole("button", { name: "Yes, one job" }).click();
  const names = projectNames(page);
  await names.first().fill("One control system");
  await names.last().fill("New bottling line");
  await changeEntry(page, "Automation engineer", { narrative: "Night shift." });
  const make = page.getByRole("button", { name: "Make it one job" });
  await make.click();
  await expect(
    page.getByText("A job was changed in another window. Try again."),
  ).toBeVisible();
  await expect(names.first()).toHaveValue("One control system");
  await expect(names.last()).toHaveValue("New bottling line");
  await make.click();
  await told(page, "Made it one job.");
  await expect(page.getByText("Night shift.")).toBeVisible();
});

test("the question stands at its two jobs and nowhere else", async ({
  page,
}) => {
  await page.goto("/");
  for (const [title, organization, start, end] of [
    ["Planner", "Birch Works", "2018", "2019"],
    ["Planner", "Birch Works", "2021", "2022"],
    ["Shift lead", "Elm Works", "2025", "2025"],
  ]) {
    await call(page, "/career/entries", "POST", {
      title,
      organization,
      dates: { kind: "period", start, end },
    });
  }
  await go(page, "profile");
  await expect(page.getByRole("article", { name: "Planner" })).toHaveCount(2);
  await expect(oneJob(page)).toHaveCount(0);
  await typeTwice(page);
  await page.reload();
  await expect(oneJob(page)).toHaveCount(1);
  const places = await Promise.all(
    [
      page.getByRole("article", { name: "Shift lead" }),
      oneJob(page),
      page.getByRole("article", { name: "Automation engineer" }).first(),
    ].map(async (part) => (await part.boundingBox())!.y),
  );
  expect(places).toEqual([...places].sort((a, b) => a - b));
});
