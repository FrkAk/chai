import { test, expect, type Page } from "./fixtures";
import { hold } from "./ads";
import { first } from "./areas/screen";
import { program, showAi } from "./matching";
import { more, PREVIEW, proposal, run, showWriting } from "./desk";
import { call, go, fitsViewport, findings, isPhone, settled } from "./session";

/** A proposed PDF on the Desk, without starting a writer. */
async function setup(page: Page) {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const draft = await proposal(page, id);
  await showWriting(page, id, draft);
  await go(page, `applications/${id}?look=writing`);
  await expect(
    page.getByText(/wrote this draft from your facts/),
  ).toBeVisible();
  return { draft, line: draft.page.jobs[0].lines[0], id };
}

test("the new CV names its headline and summary before their lines", async ({
  page,
}) => {
  await setup(page);
  await expect(
    page.locator(".desk-marked").getByRole("heading").first(),
  ).toHaveText("What I am");
  await expect(
    page.getByRole("heading", { name: "Who I am, in a few words" }),
  ).toBeVisible();
});

test("the new CV has one download without a PDF viewer and leads to Changes on a phone", async ({
  page,
}) => {
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "pdfViewerEnabled", { value: false }),
  );
  await setup(page);
  const cv = page.getByRole("tab", { name: "CV", exact: true });
  if (isPhone(page)) await cv.click();
  const preview = page.getByRole("region", { name: "As it will look" });
  await expect(preview.getByRole("button", { name: /^Download/ })).toHaveCount(
    1,
  );
  if (!isPhone(page)) return;
  await preview.getByRole("button", { name: "Go to Changes" }).press("Enter");
  await expect(page.getByRole("tab", { name: "Changes" })).toBeFocused();
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
});

test("edit a fresh line, reopen the saved PDF, put it back and use the CV", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const use = page.getByRole("button", { name: "Use this CV" });
  const field = page.getByRole("textbox", { name: "Change this line" });
  const edit = "Planned deliveries around the city.";
  const from = page.getByText(draft.cited["1.1"]);
  await expect(from).toHaveCount(0);
  await expect(field).toHaveCount(0);
  await page.getByText(line.words, { exact: true }).click();
  await expect(from).toBeVisible();
  await expect(page.getByText(/They need help with last-mile/)).toBeVisible();
  await expect(field).toHaveValue(line.text);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  const writes: unknown[] = [];
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    const body = route.request().postDataJSON();
    writes.push(body);
    draft.draft_version++;
    line.edited = body.words !== null;
    line.words = body.words ?? line.text;
    return route.fulfill({ json: draft });
  });
  await field.fill(edit);
  await expect(use).toBeDisabled();
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(
    page.locator("summary").getByText(edit, { exact: true }),
  ).toBeVisible();
  await page.reload();
  await page.getByText(edit, { exact: true }).click();
  await expect(field).toHaveValue(edit);
  await page.getByRole("button", { name: "Put it back" }).click();
  await expect(
    page.locator("summary").getByText(line.text, { exact: true }),
  ).toBeVisible();
  expect(writes).toEqual(
    [edit, null].map((words, i) => ({
      run_id: draft.id,
      action: "edit",
      line_id: line.id,
      words,
      expected_version: i + 1,
    })),
  );
  await page.getByText("What was left out").click();
  await expect(
    page.getByText("Tutor, Northridge College", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Add facts in Profile" }),
  ).toBeVisible();
  await expect(page.getByText(/a cover letter/).first()).toBeVisible();
  await page.route("**/documents/*/use", (route) =>
    route.fulfill({ json: { id: draft.document_id } }),
  );
  await use.click();
  await expect(page).toHaveURL(new RegExp(`#applications/${id}$`));
});

for (const language of ["en", "de"] as const) {
  test(`volunteering follows projects in the ${language} draft`, async ({
    page,
  }, testInfo) => {
    const width = testInfo.project.name.endsWith("mobile") ? 360 : 1280;
    await page.setViewportSize({ width, height: width === 360 ? 844 : 1000 });
    await page.goto("/");
    const id = await first(page, "/applications?stage=ready&limit=1");
    const draft = await proposal(page, id);
    const job = draft.page.jobs[0];
    const heading = language === "en" ? "Volunteering" : "Ehrenamt";
    const role = language === "en" ? "Repair Helper" : "Reparaturhelferin";
    const words =
      language === "en" ? "Fixed six lamps." : "Sechs Lampen repariert.";
    draft.language = language;
    draft.page.jobs.unshift({
      entry: "3",
      lines: [
        { ...job.lines[0], id: "line:" + "5".repeat(32), words, text: words },
      ],
    });
    draft.page.projects = [{ entry: "4", lines: [] }];
    draft.cited = {
      ...draft.cited,
      "3": `${role}, Wrenwheel Repair Club, 2024`,
      "4": "Timetable Checker",
      "5": "Tool selection, Thistlebit Meetup, September 2025",
    };
    const de = language === "de";
    await showWriting(page, id, {
      ...draft,
      competencies_heading: de ? "Kernkompetenzen" : "Core competencies",
      skills_heading: de ? "Kenntnisse" : "Skills",
      sections: [
        { heading: de ? "Berufserfahrung" : "Work experience", entries: ["1"] },
        { heading: de ? "Projekte" : "Projects", entries: ["4"] },
        { heading, entries: ["3"] },
        {
          heading: de ? "Weitere Angaben" : "Additional information",
          entries: ["5"],
          lines: { "5": ["Tested A < B."] },
        },
      ],
    });
    await go(page, `applications/${id}?look=writing`);

    await expect(page.locator(".desk-marked h2")).toHaveText([
      "What I am",
      "Who I am, in a few words",
      de ? "Kernkompetenzen" : "Core competencies",
      de ? "Berufserfahrung" : "Work experience",
      de ? "Projekte" : "Projects",
      heading,
      de ? "Weitere Angaben" : "Additional information",
      de ? "Kenntnisse" : "Skills",
    ]);
    await expect(
      page.getByRole("heading", { name: draft.cited["3"], level: 3 }),
    ).toBeVisible();
    await expect(page.getByText(words, { exact: true })).toBeVisible();
    await expect(
      page.getByText("Tested A < B.", { exact: true }),
    ).toBeVisible();
    await fitsViewport(page);
    for (const look of ["light", "dark"]) {
      await page.evaluate(
        (value) => localStorage.setItem("chai-look", value),
        look,
      );
      await page.reload();
      const section = page.getByRole("heading", { name: heading });
      await expect(section).toBeVisible();
      await section.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: testInfo.outputPath(`desk-${language}-${width}-${look}.png`),
        animations: "disabled",
      });
    }
  });
}

test("the line under the name stands first and can be changed", async ({
  page,
}) => {
  const { draft, id } = await setup(page);
  const headline = draft.page.headline!;
  const lines = page.locator(".desk-marked summary");
  await expect(lines.first()).toHaveText(headline.words);
  await lines.first().click();
  await expect(page.getByText(draft.cited["1"]).first()).toBeVisible();
  const words = "Route planner";
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    expect(route.request().postDataJSON()).toMatchObject({
      line_id: headline.id,
      words,
    });
    draft.draft_version++;
    headline.words = words;
    headline.edited = true;
    return route.fulfill({ json: draft });
  });
  await page.getByRole("textbox", { name: "Change this line" }).fill(words);
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(lines.first()).toHaveText(words);
  await page.reload();
  await expect(lines.first()).toHaveText(words);
});

test("a double press saves or puts back a CV line only once", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const field = page.getByRole("textbox", { name: "Change this line" });
  const words = "Planned deliveries around the city.";
  const writes: unknown[] = [];
  for (const [action, saved] of [
    ["Save line", words],
    ["Put it back", null],
  ] as const) {
    const begun = hold();
    const finish = hold();
    let writing = false;
    await page.route(`**/applications/${id}/cv/line`, async (route) => {
      const body = route.request().postDataJSON();
      writes.push(body);
      if (writing)
        return route.fulfill({
          status: 409,
          json: {
            error: { code: "busy", message: "Save this line when it is done." },
          },
        });
      writing = true;
      begun.release();
      await finish.held;
      draft.draft_version++;
      line.edited = saved !== null;
      line.words = saved ?? line.text;
      return route.fulfill({ json: draft });
    });
    try {
      if (saved !== null) {
        await page
          .locator("summary")
          .getByText(line.words, { exact: true })
          .click();
        await field.fill(saved);
      }
      await page.getByRole("button", { name: action }).dblclick();
      await begun.held;
      await expect(field).toBeDisabled();
    } finally {
      finish.release();
    }
    await expect(field).toBeEnabled();
    await expect(field).toHaveValue(saved ?? line.text);
  }
  expect(writes).toEqual(
    [words, null].map((words, i) => ({
      run_id: draft.id,
      action: "edit",
      line_id: line.id,
      words,
      expected_version: i + 1,
    })),
  );
});

test("the fold opens when a line restore finishes during a press", async ({
  page,
}) => {
  test.skip(
    isPhone(page),
    "The desktop pointer stays down across the refresh.",
  );
  const { draft, line, id } = await setup(page);
  const summary = page.locator("summary");
  const field = page.getByRole("textbox", { name: "Change this line" });
  const putBack = page.getByRole("button", { name: "Put it back" });
  const use = page.getByRole("button", { name: "Use this CV" });
  const fold = summary.getByText("What was left out", { exact: true });
  const refreshing = hold();
  const finish = hold();
  await page.route(`**/applications/${id}/cv/line`, async (route) => {
    const { words } = route.request().postDataJSON();
    line.edited = words !== null;
    line.words = words ?? line.text;
    draft.draft_version++;
    if (words === null) {
      await page.route(`**/api/v1/applications/${id}`, async (read) => {
        refreshing.release();
        await finish.held;
        return read.continue();
      });
    }
    return route.fulfill({ json: draft });
  });
  await summary.getByText(line.words, { exact: true }).click();
  await field.fill("Planned deliveries around the city.");
  await page.getByRole("button", { name: "Save line", exact: true }).click();
  await putBack.click();
  try {
    await refreshing.held;
    await expect(summary.getByText(line.text, { exact: true })).toBeVisible();
    await expect(use).toBeDisabled();
    await fold.evaluate((part) => part.scrollIntoView({ block: "center" }));
    const box = (await fold.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    finish.release();
    await expect(use).toBeEnabled();
  } finally {
    finish.release();
    await page.mouse.up();
  }
  await expect(fold.locator("..")).toHaveAttribute("open", "");
});

test("returning to the Desk shows the line save still in progress", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const summary = page.locator("summary");
  const firstLine = summary.getByText(line.words, { exact: true });
  const otherLine = summary.getByText(draft.page.summary.words, {
    exact: true,
  });
  const field = page.getByRole("textbox", { name: "Change this line" });
  const save = page.getByRole("button", { name: "Save line", exact: true });
  const putBack = page.getByRole("button", { name: "Put it back" });
  const saving = page.getByRole("button", { name: "Saving", exact: true });
  const begun = hold();
  const finish = hold();
  const words = "I planned the drivers’ routes.";
  await page.route(`**/applications/${id}/cv/line`, async (route) => {
    const body = route.request().postDataJSON();
    if (body.words === null) {
      begun.release();
      await finish.held;
    }
    const target = body.line_id === line.id ? line : draft.page.summary;
    target.words = body.words ?? target.text;
    target.edited = body.words !== null;
    draft.draft_version++;
    return route.fulfill({ json: draft });
  });
  const firstWords = "Planned deliveries around the city.";
  await firstLine.click();
  await field.fill(firstWords);
  await save.click();
  await putBack.click();
  await begun.held;
  try {
    await go(page, "jobs");
    await expect(field).toHaveCount(0);
    await go(page, `applications/${id}?look=writing`);
    await summary.getByText(firstWords, { exact: true }).click();
    await expect(saving).toBeDisabled();
    await expect(
      page.getByRole("button", { name: "Take out this line" }),
    ).toBeDisabled();
    await otherLine.click();
    await field.fill(words);
    await expect(saving).toBeDisabled();
  } finally {
    finish.release();
  }
  await expect(save).toBeEnabled();
  await expect(field).toHaveValue(words);
  await save.click();
  await expect(summary.getByText(words, { exact: true })).toBeVisible();
});

test("a saved line shows its new words until a newer edit is read", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const [saved, newer] = await Promise.all(
    ["saved", "newer"].map((revision) => proposal(page, id, revision)),
  );
  const words = "Planned deliveries around the city.";
  const elsewhere = "Planned routes for five drivers.";
  const summary = page.locator("summary");
  const field = page.getByRole("textbox", { name: "Change this line" });
  const asked = hold();
  const refresh = hold();
  await page.route(`**/applications/${id}/cv/line`, async (route) => {
    line.edited = true;
    line.words = words;
    draft.draft_version++;
    draft.document_id = saved.document_id;
    await page.route(`**/applications/${id}/cv`, async (read) => {
      asked.release();
      await refresh.held;
      return read.fulfill({ json: draft });
    });
    return route.fulfill({ json: draft });
  });
  await summary.getByText(line.words, { exact: true }).click();
  await field.fill(words);
  try {
    await page.getByRole("button", { name: "Save line" }).click();
    await asked.held;
    await expect(field).toBeDisabled();
    await expect(field).toHaveValue(words);
    await expect(summary.getByText(words, { exact: true })).toBeVisible();
    line.words = elsewhere;
    draft.draft_version++;
    draft.document_id = newer.document_id;
  } finally {
    refresh.release();
  }
  await expect(field).toBeEnabled();
  await expect(field).toHaveValue(elsewhere);
  await expect(summary.getByText(elsewhere, { exact: true })).toBeVisible();
});

test("reloading keeps an edit in sight and a save on another line does not block it", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const use = page.getByRole("button", { name: "Use this CV" });
  const field = page.getByRole("textbox", { name: "Change this line" });
  // The starting words may themselves be a saved edit.
  line.words = "Planned routes for five drivers.";
  line.edited = true;
  draft.draft_version++;
  await page.reload();
  const summary = page.locator("summary").getByText(line.words);
  const words = "I planned the drivers’ routes.";
  await summary.click();
  await field.fill(words);
  draft.page.summary.words = "Worked in logistics.";
  draft.page.summary.edited = true;
  draft.draft_version++;
  await page.reload();
  await expect(field).toHaveValue(words);
  await summary.click();
  await expect(field).toBeVisible();
  await expect(use).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Throw it away" }),
  ).toBeDisabled();
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    expect(route.request().postDataJSON()).toEqual({
      run_id: draft.id,
      action: "edit",
      line_id: line.id,
      expected_version: 3,
      words,
    });
    draft.draft_version++;
    line.words = words;
    line.edited = true;
    return route.fulfill({ json: draft });
  });
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(page.locator("summary").getByText(words)).toBeVisible();
  await expect(use).toBeEnabled();
  await field.fill("Other words.");
  await field.fill(words);
  await expect(use).toBeEnabled();
  await expect(page.getByRole("button", { name: "Save line" })).toHaveCount(0);
});

test("a kept edit already saved elsewhere counts as saved", async ({
  page,
}) => {
  const { draft, line } = await setup(page);
  await page.getByText(line.words, { exact: true }).click();
  const field = page.getByRole("textbox", { name: "Change this line" });
  await field.fill("Changed in both windows.");
  draft.draft_version++;
  line.words = "Changed in both windows.";
  line.edited = true;
  await page.reload();
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
  await expect(field).toHaveCount(0);
  await page.getByText(line.words, { exact: true }).click();
  await expect(field).toHaveValue(line.words);
  await expect(page.getByRole("button", { name: "Save line" })).toHaveCount(0);
});

test("Use opens the line that lost a fact and a stale save keeps what was typed", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  const message =
    "Fact 1.1 is no longer shared. Check Profile and start again.";
  await page.route("**/documents/*/use", (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "facts_changed",
          message,
          details: { fact: "1.1", line_id: line.id },
        },
      },
    }),
  );
  await page.getByRole("button", { name: "Use this CV" }).click();
  const alert = page.getByRole("alert").filter({ hasText: draft.cited["1.1"] });
  await expect(alert).toContainText("Throw it away");
  await expect(alert).not.toContainText(/Fact 1.1|start again/i);
  await expect(
    page.getByText(draft.cited["1.1"], { exact: true }),
  ).toBeVisible();
  const field = page.getByRole("textbox", { name: "Change this line" });
  await field.fill("My unsaved work.");
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    draft.draft_version++;
    line.words = "Saved in another window.";
    return route.fulfill({
      status: 409,
      json: {
        error: {
          code: "conflict",
          message: "This record changed.",
          details: { current_version: 2 },
        },
      },
    });
  });
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(
    page.getByText(
      "This line changed since you typed this. Copy your words first.",
    ),
  ).toBeVisible();
  await expect(field).toHaveValue("My unsaved work.");
  await expect(page.getByRole("button", { name: "Save line" })).toBeDisabled();
  await page.getByRole("button", { name: "Discard edit" }).click();
  await expect(field).toHaveValue(line.words);
  await expect(page.getByText("This record changed.")).toHaveCount(0);
});

test("a refused save leads to another line without hiding the edit", async ({
  page,
}) => {
  const { draft, line, id } = await setup(page);
  await page.getByText(line.words, { exact: true }).click();
  const field = page.getByRole("textbox", { name: "Change this line" });
  await field.fill("My unsaved work.");
  const other = draft.page.competencies[0];
  await page.route(`**/applications/${id}/cv/line`, (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "facts_changed",
          message: "Fact 1.1 changed. Check Profile and start again.",
          details: { fact: "1.1", line_id: other.id },
        },
      },
    }),
  );
  await page.getByRole("button", { name: "Save line" }).click();
  const target = page.locator("summary").filter({ hasText: other.words });
  await expect(target).toBeFocused();
  const alert = page.getByRole("alert").filter({ hasText: draft.cited["1.1"] });
  await expect(alert).toBeVisible();
  await expect(field).toHaveValue("My unsaved work.");
  await page.getByRole("button", { name: "Discard edit" }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
});

test("the permission sheet leads back to what goes when the list is out of sight", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const shown = await showWriting(page, id);
  shown.photo = true;
  await showAi(page, { claude: program("signed_in") });
  await go(page, `applications/${id}`);
  await more(page, "Let chai put a CV together");
  const may = page.getByRole("dialog");
  const see = may.getByRole("button", { name: "See what goes" });
  await expect(see).toHaveCount(0);
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(
    may.getByRole("button", { name: "Allow and make it" }),
  ).toBeEnabled();
  if (isPhone(page)) {
    await expect(see).toBeInViewport();
    expect(await findings(page)).toEqual([]);
    await see.press("Enter");
  } else {
    await expect(see).toHaveCount(0);
  }
  const goes = may.getByRole("list", { name: "Goes to Anthropic" });
  await expect(goes).toBeInViewport();
  if (isPhone(page)) await expect(goes).toBeFocused();
  await expect(see).toHaveCount(0);
  await page.setViewportSize({
    width: page.viewportSize()!.width,
    height: 480,
  });
  await may.evaluate((dialog) => (dialog.scrollTop = dialog.scrollHeight));
  await expect(goes).not.toBeInViewport();
  await expect(see).toBeInViewport();
  await see.press("Enter");
  await expect(goes).toBeFocused();
  await expect(goes).toBeInViewport();
  await expect(see).toHaveCount(0);
  expect(shown.started).toBeNull();
});

test("trying CV looks never orders one or changes the wish", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const shown = await showWriting(page, id);
  shown.photo = true;
  await showAi(page, { claude: program("signed_in") });
  const pages: string[] = [];
  page.on("request", (request) => {
    if (/cv-\w+-(large|photo)\.webp$/.test(request.url()))
      pages.push(request.url());
  });
  await go(page, `applications/${id}`);
  await more(page, "Let chai put a CV together");
  const may = page.getByRole("dialog", {
    name: "Let chai put the CV together",
  });
  await may.getByRole("button", { name: "English", exact: true }).click();
  await may.getByRole("button", { name: "Modern" }).click();
  await may.getByText("A wish for this CV").click();
  const wish = may.getByLabel(/bring forward/);
  await wish.fill("My work with customers.");
  expect(pages).toHaveLength(0);
  const open = may.getByRole("button", { name: "See it large" });
  await open.press("Enter");
  const example = page.getByRole("dialog", { name: /Example CV/ });
  await expect(example.getByRole("button", { name: "Modern" })).toBeFocused();
  const image = example.getByRole("img");
  await expect(image).toHaveAttribute("src", "/assets/cv-modern-large.webp");
  await expect(image).toHaveJSProperty("naturalWidth", 1131);
  expect(pages).toHaveLength(1);
  await example.getByRole("button", { name: "Compact" }).press("Enter");
  await expect(image).toHaveAttribute("src", "/assets/cv-compact-large.webp");
  await example.getByRole("button", { name: "Zoom in" }).click();
  await expect(image).toHaveJSProperty("clientWidth", 1131);
  await fitsViewport(page);
  await example.getByRole("button", { name: "Fit to width" }).click();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  await expect(may.getByRole("button", { name: "Modern" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(wish).toHaveValue("My work with customers.");
  expect(shown.started).toBeNull();
});

test("one yes, one question, and the draft waits to be read and used", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const draft = await proposal(page, id);
  const shown = await showWriting(page, id);
  shown.photo = true;
  const login_version = "a".repeat(64);
  await showAi(page, { claude: program("signed_in", { login_version }) });
  await go(page, `applications/${id}`);
  await more(page, "Let chai put a CV together");
  const may = page.locator("dialog[open]");
  await may.getByRole("button", { name: "English", exact: true }).click();
  await expect(may).toContainText("gets one question and writes the whole CV");
  await expect(may.locator(".ch-goes")).toContainText("Your Writing rules");
  await expect(may.locator(".ch-goes")).toContainText("“What I am”");
  await expect(may.getByLabel("The first lines of your CV")).toHaveCount(0);
  await expect(may.getByRole("button", { name: "Classic" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await may.getByRole("button", { name: "With photo", exact: true }).click();
  await may.getByRole("button", { name: "See it large" }).click();
  const example = page.getByRole("dialog", { name: /Example CV/ });
  await example.getByRole("button", { name: "Executive" }).click();
  await expect(example.getByRole("img")).toHaveAttribute(
    "src",
    "/assets/cv-executive-photo.webp",
  );
  await example.getByRole("button", { name: "Use this look" }).press("Enter");
  await expect(may.getByRole("button", { name: "Executive" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(shown.started).toBeNull();
  await expect(may.locator(".ch-stay")).toContainText("Your photo");
  await fitsViewport(page);
  await may.getByRole("button", { name: "Allow and make it" }).click();
  await expect(page.locator(".ch-steps li")).toHaveText([
    "Checking the sign-in",
    "Writing the CV",
    "Making the PDF",
  ]);
  await expect(page.locator("[aria-current=step]")).toHaveText(
    "Writing the CV",
  );
  expect(shown.started?.login_version).toBe(login_version);
  expect(shown.started?.look).toBe("executive");
  expect(shown.started?.with_photo).toBe(true);
  await fitsViewport(page);
  shown.now = draft;
  await expect(
    page.getByText(/wrote this draft from your facts/),
  ).toBeVisible();
  await page.route("**/documents/*/use", (route) =>
    route.fulfill({ json: { id: draft.document_id } }),
  );
  await page.getByRole("button", { name: "Use this CV" }).click();
  await expect(page).toHaveURL(new RegExp(`#applications/${id}$`));
});

test("the German CV can use English facts and the person can switch to English", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const shown = await showWriting(page, id);
  await showAi(page, { codex: program("signed_in") });
  const englishPreview = hold();
  await page.route(`**/applications/${id}/cv/preview*`, async (route) => {
    const language = route.request().postDataJSON().language;
    if (language === "English") await englishPreview.held;
    return route.fulfill({
      json: {
        ...PREVIEW,
        ask: [],
        language,
        sent: "Language of the CV: " + language,
      },
    });
  });
  await go(page, `applications/${id}`);
  await more(page, "Let chai put a CV together");
  const may = page.getByRole("dialog");
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await may.getByRole("button", { name: "German", exact: true }).click();
  await expect(may).not.toContainText("Your checked facts in German");
  await expect(allow).toBeEnabled();
  await may.getByText("Show the text chai sends").click();
  const sent = may.getByRole("group", { name: "The text chai sends" });
  await expect(sent).toHaveText("Language of the CV: German");
  await may.getByRole("button", { name: "English" }).click();
  await expect(
    may.getByRole("button", { name: "Getting it ready" }),
  ).toBeDisabled();
  await expect(sent).toHaveText("Getting it ready");
  englishPreview.release();
  await expect(sent).toHaveText("Language of the CV: English");
  await expect(may).not.toContainText("Some facts are in English.");
  await allow.click();
  await expect(page).toHaveURL(/look=writing$/);
  expect(shown.started?.language).toBe("English");
});

for (const choice of ["Ask first", "Profile"] as const) {
  test(`a CV with no job, project or degree can recover through ${choice}`, async ({
    page,
  }) => {
    await page.goto("/");
    const id = await first(page, "/applications?stage=ready&limit=1");
    const shown = await showWriting(page, id);
    await showAi(page, { claude: program("signed_in") });
    await page.route(`**/applications/${id}/cv/preview*`, (route) => {
      const { language, ask } = route.request().postDataJSON();
      const ready = ask.includes("ask-1");
      return route.fulfill({
        json: {
          ...PREVIEW,
          language,
          ask: choice === "Ask first" ? PREVIEW.ask : [],
          blocked:
            choice === "Profile"
              ? "no_facts"
              : ready
                ? null
                : "no_selected_heading",
        },
      });
    });
    await go(page, `applications/${id}`);
    await more(page, "Let chai put a CV together");
    const may = page.getByRole("dialog");
    const allow = may.getByRole("button", { name: "Allow and make it" });
    const profile = may.getByRole("link", { name: "Open Profile" });
    await may.getByRole("button", { name: "English", exact: true }).click();
    await expect(may).toContainText(
      "The CV needs a checked job, project or degree.",
    );
    await fitsViewport(page);
    if (choice === "Profile") {
      await expect(profile).toBeVisible();
      await expect(allow).toHaveCount(0);
    } else {
      await expect(profile).toHaveCount(0);
      await expect(allow).toBeDisabled();
      await expect(
        may.getByRole("button", { name: "English" }),
      ).toHaveAttribute("aria-pressed", "true");
      const job = may.getByRole("checkbox", { name: /Platform engineer/ });
      await job.check();
      await expect(allow).toBeEnabled();
      await job.uncheck();
      await expect(allow).toBeDisabled();
    }
    expect(shown.started).toBeNull();
  });
}

test("the same address in a different workspace needs another choice", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const shown = await showWriting(page, id);
  const ai = await showAi(page, {
    codex: program("signed_in", { login_version: "a".repeat(64) }),
  });
  await page.reload();
  await go(page, `applications/${id}`);
  await more(page, "Let chai put a CV together");
  const may = page.locator("dialog[open]");
  await may.getByRole("button", { name: "English", exact: true }).click();
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await expect(may).toContainText("May chai send this to OpenAI?");
  await page.route(/\/api\/v1\/ai\?refresh=true$/, (route) => {
    ai.codex.login_version = "b".repeat(64);
    return route.fallback();
  });
  await page.route(`**/applications/${id}/cv`, (route) => {
    if (
      route.request().method() !== "POST" ||
      ai.codex.login_version === "b".repeat(64)
    )
      return route.fallback();
    return route.fulfill({
      status: 409,
      json: { error: { code: "account_changed", message: "" } },
    });
  });
  await allow.click();
  await expect(may).toContainText("Pick it again");
  await expect(allow).toHaveCount(0);
  expect(shown.started).toBeNull();
  await may.getByRole("radio", { name: /^Codex/ }).click();
  await allow.click();
  await expect.poll(() => shown.started?.login_version).toBe("b".repeat(64));
});

test("a CV that is too long says so, and one without its PDF is printed again", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const draft = await proposal(page, id);
  const failed = { state: "failed", step: null, page: draft.page } as const;
  const shown = await showWriting(
    page,
    id,
    run(id, { ...draft, ...failed, document_id: null, code: "too_long" }),
  );
  await go(page, `applications/${id}?look=writing`);
  await expect(
    page.getByText("The CV is longer than two pages."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start again" })).toBeVisible();
  const print = page.getByRole("button", { name: "Make the PDF again" });
  await expect(print).toHaveCount(0);
  await expect(page.getByText("Next: take out some lines")).toBeVisible();
  const cut = draft.page.jobs[0].lines[0];
  const use = page.getByRole("button", { name: "Use this CV" });
  await expect(use).toHaveCount(0);
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    expect(route.request().postDataJSON()).toMatchObject({
      action: "remove",
      line_id: cut.id,
    });
    cut.out = true;
    draft.draft_version++;
    shown.now = draft;
    return route.fulfill({ json: draft });
  });
  await page.getByText(cut.words).click();
  await page.getByRole("button", { name: "Take out this line" }).click();
  await expect(use).toBeEnabled();
  await expect(page.getByText("Taken out:")).toBeVisible();
  await page.route(`**/applications/${id}/cv/line`, (route) =>
    route.fulfill({
      status: 409,
      json: {
        error: {
          code: "pdf_text_mismatch",
          message:
            "The PDF does not match the text of your CV. Your previous PDF is kept.",
        },
      },
    }),
  );
  await page.getByText(draft.page.summary.words, { exact: true }).click();
  const field = page.getByRole("textbox", { name: "Change this line" });
  const words = "I planned the drivers’ routes.";
  await field.fill(words);
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(
    page.getByText(
      "The PDF does not match the text of your CV. Your previous PDF is kept.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(field).toHaveValue(words);
  shown.now = run(id, { ...failed, code: "no_heading" });
  await page.reload();
  await expect(page.getByText(/no job, project or degree/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Start again" })).toBeVisible();
  await expect(print).toHaveCount(0);
  await page.route(`**/applications/${id}/cv/change`, (route) =>
    route.fulfill({ json: run(id, { step: "making_pdf", uses_ai: false }) }),
  );
  /** Both failures can retry the saved draft without another question. */
  async function retry() {
    const sent = page.waitForRequest(/\/cv\/change$/);
    await print.click();
    expect((await sent).postDataJSON()).toMatchObject({ run_id: "run-1" });
  }
  shown.now = run(id, { ...failed, code: "pdf_failed", can_make_pdf: true });
  await page.reload();
  await expect(page.getByText(/Try the small browser/)).toBeVisible();
  await retry();
  shown.now = run(id, {
    ...failed,
    code: "pdf_text_mismatch",
    can_make_pdf: true,
  });
  await page.reload();
  await expect(
    page.getByText("The PDF does not match the text of your CV."),
  ).toBeVisible();
  await expect(
    page.getByText("The text is kept. Start again, or add your own PDF."),
  ).toBeVisible();
  await expect(page.getByText(/Try the small browser/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Start again" })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Add my own PDF" }),
  ).toBeVisible();
  await retry();
});

/** Show a stored CV with the page needed to edit it. */
async function editableCV(page: Page) {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const draft = await proposal(page, id);
  const { items } = await call(
    page,
    `/documents?application_id=${id}&kind=cv&current=true`,
  );
  const paper = await call(page, `/documents/${items[0].id}`);
  await page.route(`**/api/v1/documents/${paper.id}`, (route) =>
    route.fulfill({
      json: {
        ...paper,
        written_by: "claude",
        editable_cv: true,
        look: "classic",
        with_photo: false,
        can_change_look: true,
        look_blocked: null,
        copy_text: "Mara Grünwald\n\nProjekte\n• Fahrplan-Prüfer",
      },
    }),
  );
  return { id, draft, paper };
}

test("a new look prints once and waits beside the saved CV", async ({
  page,
}) => {
  const { id, draft, paper } = await editableCV(page);
  const shown = await showWriting(page, id, {
    ...draft,
    state: "used",
    document_id: paper.id,
  });
  await page.route("**/api/v1/career/photo", (route) =>
    route.fulfill({ json: { version: 1, png: "portrait" } }),
  );
  const wait = hold();
  const requests: unknown[] = [];
  await page.route(`**/documents/${paper.id}/look`, async (route) => {
    requests.push(route.request().postDataJSON());
    await wait.held;
    shown.now = { ...draft, uses_ai: false, reopened: true };
    await route.fulfill({
      status: 201,
      json: { id: draft.document_id, proposed: true },
    });
  });
  await go(page, `applications/${id}?look=cv`);
  const open = page.getByRole("button", { name: "Change the look" });
  const sheet = page.getByRole("dialog", { name: "Change the look" });
  const use = sheet.getByRole("button", { name: "Use this look" });
  await open.press("Enter");
  await expect(
    sheet.getByRole("button", { name: "Classic (current)" }),
  ).toBeFocused();
  await sheet.getByRole("button", { name: "Compact" }).click();
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  expect(requests).toEqual([]);
  await open.click();
  await expect(use).toBeDisabled();
  await sheet.getByRole("button", { name: "Modern" }).click();
  await sheet.getByRole("button", { name: "With photo", exact: true }).click();
  await expect(sheet.getByRole("img")).toHaveAttribute(
    "src",
    "/assets/cv-modern-photo.webp",
  );
  await fitsViewport(page);
  await use.press("Enter");
  const printing = sheet.getByRole("button", { name: "Printing" });
  await expect(printing).toHaveAttribute("aria-busy", "true");
  await printing.press("Enter");
  wait.release();
  await expect(sheet).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
  await expect(
    page.getByText(`Version ${paper.revision_number} is kept`).first(),
  ).toBeVisible();
  expect(requests).toEqual([
    {
      expected_version: paper.version,
      look: "modern",
      with_photo: true,
      idempotency_key: expect.stringMatching(/.+/),
    },
  ]);
});

test("a refused print keeps the chosen look and the retry key", async ({
  page,
}) => {
  const { id, paper } = await editableCV(page);
  const errors = [
    [
      "too_long",
      "The CV ran over two pages. Try another look or print without a photo.",
    ],
    ["busy", "Chai is putting another CV together. Wait for it to finish."],
    [
      "facts_changed",
      "Fact 1 is no longer shared. Check Profile and start again.",
    ],
  ];
  const keys: string[] = [];
  await page.route(`**/documents/${paper.id}/look`, (route) => {
    const [code, message] = errors[keys.length];
    keys.push(route.request().postDataJSON().idempotency_key);
    return route.fulfill({ status: 409, json: { error: { code, message } } });
  });
  await go(page, `applications/${id}?look=cv`);
  const open = page.getByRole("button", { name: "Change the look" });
  await open.click();
  const sheet = page.getByRole("dialog", { name: "Change the look" });
  const look = sheet.getByRole("button", { name: "Leadership" });
  await look.click();
  for (const [, message] of errors) {
    await sheet.getByRole("button", { name: "Use this look" }).click();
    await expect(sheet.getByRole("alert")).toHaveText(message);
    await expect(look).toHaveAttribute("aria-pressed", "true");
  }
  expect(new Set(keys).size).toBe(1);
  await sheet.getByRole("button", { name: "Close" }).click();
  await expect(open).toBeFocused();
});

test("after a lost print answer another look leads to the CV already waiting", async ({
  page,
}) => {
  const { id, draft, paper } = await editableCV(page);
  const shown = await showWriting(page, id, {
    ...draft,
    state: "used",
    document_id: paper.id,
  });
  const reason = "Use or discard the CV waiting for review first.";
  const keys = new Set<string>();
  await page.route("**/api/v1/career/photo", (route) =>
    route.fulfill({ json: { version: 1, png: "portrait" } }),
  );
  await page.route(`**/documents/${paper.id}/look`, (route) => {
    const { idempotency_key } = route.request().postDataJSON();
    const reused = keys.has(idempotency_key);
    keys.add(idempotency_key);
    if (shown.now?.state === "used") {
      shown.now = { ...draft, uses_ai: false, reopened: true };
      return route.abort();
    }
    const error = reused
      ? {
          code: "conflict",
          message: "This idempotency key was used for another request.",
        }
      : { code: "look_blocked", message: reason };
    return route.fulfill({ status: 409, json: { error } });
  });
  await go(page, `applications/${id}?look=cv`);
  await page.getByRole("button", { name: "Change the look" }).click();
  const sheet = page.getByRole("dialog", { name: "Change the look" });
  const use = sheet.getByRole("button", { name: "Use this look" });
  await sheet.getByRole("button", { name: "Modern" }).click();
  await use.click();
  await expect(sheet.getByRole("alert")).toContainText("Chai did not answer");
  await sheet.getByRole("button", { name: "Compact" }).click();
  await use.click();
  await expect(sheet.getByRole("alert")).toHaveText(reason);
  await sheet.getByRole("button", { name: "With photo", exact: true }).click();
  await use.click();
  await expect.poll(() => keys.size).toBe(3);
  await expect(sheet.getByRole("alert")).toHaveText(reason);
  await sheet.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
  await expect(
    page.getByText(`Version ${paper.revision_number} is kept`).first(),
  ).toBeVisible();
});

test("only a CV that chai wrote explains why its look cannot change", async ({
  page,
}) => {
  const { id, paper } = await editableCV(page);
  const reason = "Use or discard the CV waiting for review first.";
  await page.route(`**/api/v1/documents/${paper.id}`, (route) =>
    route.fulfill({
      json: {
        ...paper,
        editable_cv: true,
        look: "classic",
        can_change_look: false,
        look_blocked: reason,
      },
    }),
  );
  await go(page, `applications/${id}?look=cv`);
  const open = page.getByRole("button", { name: "Change the look" });
  await expect(page.getByText(reason)).toBeVisible();
  await expect(open).toHaveCount(0);
  await page.unroute(`**/api/v1/documents/${paper.id}`);
  await page.reload();
  await settled(page);
  await expect(
    page.getByText(/Chai cannot change the look of a file/),
  ).toHaveCount(0);
  await expect(open).toHaveCount(0);
});

test("Copy as text takes the finished CV without the PDF line breaks", async ({
  page,
}) => {
  const { id } = await editableCV(page);
  await go(page, `applications/${id}?look=cv`);
  const copy = page.getByRole("button", { name: "Copy as text" });
  await expect(copy).toBeVisible();
  const views = copy
    .locator("..")
    .getByRole("group", { name: "Show the CV as" });
  await expect(views).toBeVisible();
  if (!isPhone(page)) {
    const row = (await views.boundingBox())!;
    const button = (await copy.boundingBox())!;
    expect(button.x).toBeGreaterThanOrEqual(row.x + row.width);
    expect(button.y).toBeLessThan(row.y + row.height);
  }
  await fitsViewport(page);
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (value: string) => {
          document.body.dataset.copied = value;
        },
      },
    });
  });
  await copy.click();
  await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => document.body.dataset.copied)).toBe(
    "Mara Grünwald\n\nProjekte\n• Fahrplan-Prüfer",
  );
});

test("only an unfinished draft takes the place of Edit this CV", async ({
  page,
}) => {
  const { id, draft } = await editableCV(page);
  const app = await call(page, `/applications/${id}`);
  await showWriting(page, id, {
    ...draft,
    state: "failed",
    code: "too_long",
    document_id: null,
  });
  app.cv_writing = "failed";
  await page.route(`**/api/v1/applications/${id}`, (route) =>
    route.fulfill({ json: app }),
  );
  await go(page, `applications/${id}?look=cv`);
  await expect(
    page.getByRole("button", { name: "Open the draft" }),
  ).toBeVisible();
  app.cv_writing = null;
  await page.reload();
  await settled(page);
  await expect(
    page.getByRole("button", { name: "Edit this CV" }),
  ).toBeVisible();
});

for (const look of ["light", "dark"]) {
  test(`a used CV opens as a draft for cuts and new lines in ${look}`, async ({
    page,
  }, testInfo) => {
    const width = isPhone(page) ? 390 : 1280;
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.addInitScript(
      (value) => localStorage.setItem("chai-look", value),
      look,
    );
    /** Keep each state beside the other Desk pictures. */
    async function picture(name: string) {
      await settled(page);
      await fitsViewport(page);
      await page.screenshot({
        path: testInfo.outputPath(`${name}-${width}-${look}.png`),
        animations: "disabled",
      });
    }
    const { id, draft, paper } = await editableCV(page);
    const read = page.waitForResponse(`**/api/v1/applications/${id}/cv`);
    const shown = await showWriting(page, id, {
      ...draft,
      state: "used",
      document_id: paper.id,
    });
    await go(page, `applications/${id}?look=cv`);
    await read;
    const views = page.getByRole("group", { name: "Show the CV as" });
    await expect(views.getByRole("button", { name: "Text" })).toBeVisible();
    await expect(
      views.getByRole("button", { name: "What changed" }),
    ).toHaveCount(0);

    await page.route(`**/applications/${id}/cv/reopen`, (route) => {
      expect(route.request().postDataJSON()).toEqual({
        document_id: paper.id,
        expected_version: paper.version,
      });
      draft.uses_ai = false;
      draft.reopened = true;
      shown.now = draft;
      return route.fulfill({ json: draft });
    });
    await page.getByRole("button", { name: "Edit this CV" }).click();
    const use = page.getByRole("button", { name: "Use this CV" });
    await expect(use).toBeEnabled();
    await expect(page.getByText(/Version .* is kept/).first()).toBeVisible();
    if (!isPhone(page)) await page.getByRole("tab", { name: "Job ad" }).click();
    await expect(page.getByText(/a copy of the CV you kept/)).toBeVisible();
    await expect(page.getByText(/wrote this draft/)).toHaveCount(0);
    await picture("reopened");
    const lines = draft.page.jobs[0].lines;
    const firstLine = lines[0];
    const own = "I planned an extra route for market days.";
    const actions: string[] = [];
    await page.route(`**/applications/${id}/cv/line`, (route) => {
      const { action, line_id, words, expected_version } = route
        .request()
        .postDataJSON();
      expect(expected_version).toBe(draft.draft_version++);
      actions.push(action);
      if (action === "add") {
        expect(line_id).toBe("1");
        expect(words).toBe(own);
        lines.push({
          ...firstLine,
          id: "line:" + "6".repeat(32),
          own: true,
          words,
          text: words,
          facts: [],
          why: "",
        });
      } else {
        expect(line_id).toBe(firstLine.id);
        firstLine.out = action === "remove";
      }
      return route.fulfill({ json: draft });
    });
    await page.getByText(firstLine.words, { exact: true }).click();
    const take = page.getByRole("button", { name: "Take out this line" });
    await expect(take).toBeEnabled();
    await page
      .getByRole("textbox", { name: "Change this line" })
      .evaluate((el) => el.scrollIntoView({ block: "center" }));
    await picture("open");
    await take.click();
    const back = page.getByRole("button", { name: "Put it back" });
    await expect(back).toBeEnabled();
    await expect(page.getByText("Taken out:")).toBeVisible();
    await back.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await picture("out");
    await back.click();
    await expect(take).toBeEnabled();
    await page.getByText("Add a line", { exact: true }).click();
    const field = page.getByRole("textbox", { name: "Your own words" });
    await field.fill(own);
    await expect(use).toBeDisabled();
    await page.reload();
    await expect(field).toHaveValue(own);
    await page.getByRole("button", { name: "Save line" }).click();
    await expect(use).toBeEnabled();
    await page.getByText(own, { exact: true }).click();
    const attribution = page.getByText("You wrote this line.");
    await expect(attribution).toBeVisible();
    await attribution.evaluate((el) => el.scrollIntoView({ block: "center" }));
    if (!isPhone(page)) await page.getByRole("tab", { name: "Job ad" }).click();
    await picture("added");
    await expect(page.getByText("From your profile")).toHaveCount(0);
    expect(actions).toEqual(["remove", "restore", "add"]);
  });
}

test("typing after a refused save keeps the cursor in the field", async ({
  page,
}) => {
  const { line, id } = await setup(page);
  const refuse = (url: string) =>
    page.route(url, (route) =>
      route.fulfill({
        status: 409,
        json: {
          error: {
            code: "facts_changed",
            message: "Fact 1.1 changed.",
            details: { fact: "1.1", line_id: line.id },
          },
        },
      }),
    );
  await refuse("**/documents/*/use");
  await refuse(`**/applications/${id}/cv/line`);
  const summary = page.locator("summary").filter({ hasText: line.words });
  await page.getByRole("button", { name: "Use this CV" }).click();
  await expect(summary).toBeFocused();
  const field = page.getByRole("textbox", { name: "Change this line" });
  await field.fill("My unsaved work.");
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(summary).toBeFocused();
  await expect(field).toBeEnabled();
  await field.press("x");
  await expect(field).toBeFocused();
  await expect(
    page.getByRole("alert").filter({ hasText: "Check Profile" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Discard edit" }).click();
  await expect(field).toHaveValue(line.words);
  await expect(summary).not.toBeFocused();
});

test("an edit saved here is done although another window still keeps one", async ({
  page,
  context,
}) => {
  const { draft, line, id } = await setup(page);
  const field = page.getByRole("textbox", { name: "Change this line" });
  await page.getByText(line.words, { exact: true }).click();
  await expect(field).toBeVisible();
  const other = await context.newPage();
  await showWriting(other, id, draft);
  await go(other, `applications/${id}?look=writing`);
  await other.getByText(line.words, { exact: true }).click();
  await other
    .getByRole("textbox", { name: "Change this line" })
    .fill("Words of the second window.");
  const words = "Words of the first window.";
  await page.route(`**/applications/${id}/cv/line`, (route) => {
    draft.draft_version++;
    line.words = words;
    line.edited = true;
    return route.fulfill({ json: draft });
  });
  await field.fill(words);
  await page.getByRole("button", { name: "Save line" }).click();
  await expect(page.locator("summary").getByText(words)).toBeVisible();
  await expect(page.getByRole("button", { name: "Use this CV" })).toBeEnabled();
  await expect(
    page.getByRole("button", { name: "Throw it away" }),
  ).toBeEnabled();
});

test("the sheet starts empty and follows Profile when it opens again", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const shown = await showWriting(page, id);
  await showAi(page, { codex: program("signed_in") });
  const items: { id: string; title: string; narrative: string }[] = [];
  await page.route("**/api/v1/career/entries?*kind=language*", (route) =>
    route.fulfill({ json: { items, total: items.length } }),
  );
  await go(page, "applications/" + id);
  await more(page, "Let chai put a CV together");
  const may = page.getByRole("dialog");
  const input = may.getByRole("textbox", { name: "Language of the CV" });
  await expect(input).toHaveValue("");
  await expect(
    may.getByText("You can add languages in Profile."),
  ).toBeVisible();
  await input.fill("   ");
  const allow = may.getByRole("button", { name: "Allow and make it" });
  await expect(allow).toBeDisabled();
  await may.getByText("Not now").click();
  items.push(
    { id: "a", title: "Türkçe", narrative: "A1" },
    { id: "b", title: "español", narrative: "" },
  );
  await more(page, "Let chai put a CV together");
  const options = may.locator("button[aria-pressed]");
  await expect(options).toHaveText(["Türkçe", "Español", "Another language"]);
  await expect(allow).toBeDisabled();
  const selected = page.waitForRequest(
    (request) =>
      request.url().includes("/cv/preview") &&
      request.postDataJSON().language === "español",
  );
  await may.getByText("Español").click();
  await selected;
  await expect(allow).toBeEnabled();
  await may.getByText("Another language").click();
  await expect(allow).toBeDisabled();
  await input.fill("Brazilian Portuguese");
  await allow.click();
  await expect.poll(() => shown.started?.language).toBe("Brazilian Portuguese");
});

test("a new title and its source stay together while the notes keep their own language", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const heading = "Geliştirici, Windmill Freight, Mart 2021 – bugün";
  const draft = {
    ...(await proposal(page, id)),
    entry_headings: { "1": heading },
  };
  const title = {
    ...draft.page.summary,
    id: "line:" + "6".repeat(32),
    words: "Geliştirici",
    text: "Geliştirici",
  };
  draft.page.titles = { "1": title };
  draft.page.labels = {
    language: {
      ...title,
      id: "line:" + "7".repeat(32),
      words: "tr",
      facts: [],
    },
  };
  draft.language = "Türkçe";
  await showWriting(page, id, draft);
  await go(page, "applications/" + id + "?look=writing");
  const changed = page.getByText(heading, { exact: true });
  await expect(changed).toHaveAttribute("lang", "tr");
  await expect(page.getByText(draft.cited["1"], { exact: true })).toBeVisible();
  await changed.click();
  await expect(
    page.getByRole("textbox", { name: "Change this line" }),
  ).toHaveValue(title.words);
  const note = page.getByText(draft.page.questions[0]);
  await expect(note).toHaveAttribute("dir", "auto");
  await expect(note).toHaveAttribute("lang", "");
});

test("one employer stands above its titles and the projects of a job have one heading", async ({
  page,
}) => {
  await page.goto("/");
  const id = await first(page, "/applications?stage=ready&limit=1");
  const draft = {
    ...(await proposal(page, id)),
    sections: [{ heading: "Work experience", entries: ["1", "3", "4", "2"] }],
    group_headings: { "1": "Elm Works, Munich", "3": "Projects" },
    under_jobs: ["3", "4"],
    entry_headings: {
      "1": "Team lead, 2021 to now",
      "2": "Operator, 2018 to 2020",
      "3": "New packing line, 2022",
      "4": "Spare parts store, 2023",
    },
  };
  await showWriting(page, id, draft);
  await go(page, `applications/${id}?look=writing`);
  const marked = page.locator(".desk-marked");
  await expect(marked.getByText("Operator, 2018 to 2020")).toBeVisible();
  const text = await marked.innerText();
  const order = [
    "Elm Works, Munich",
    "Team lead, 2021 to now",
    "Projects",
    "New packing line, 2022",
    "Spare parts store, 2023",
    "Operator, 2018 to 2020",
  ].map((part) => text.split("\n").indexOf(part));
  expect(order).not.toContain(-1);
  expect(order).toEqual([...order].sort((a, b) => a - b));
  await expect(marked.getByRole("heading", { name: "Projects" })).toHaveCount(
    1,
  );
});
