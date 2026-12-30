import { test, expect, type Page } from "./fixtures";
import {
  JUNIOR,
  SENIOR,
  alarm,
  changeEntry,
  editEntry,
  entryByTitle,
  facts,
  keep,
  lineMenu,
  linesOf,
  review,
  sheet,
  slip,
  told,
} from "./cv";
import {
  call,
  findings,
  fitsViewport,
  go,
  isPhone,
  settled,
  tabKey,
  themes,
  useTheme,
} from "./session";

// "Is this true?" (#profile/facts): the owner's answers, one fact at a time:
// yes, change it, take it out, ask first, hide. The
// seeded current job is checked but for its last line; the one
// before it is as an import leaves it (backend/tests/dashboard_server.py).

const NEW = "Wording nobody has read yet.";
const yes = (page: Page) =>
  page.getByRole("button", { name: "Yes, it is true" });
/** The fact that is asked about. */
const fact = (page: Page, text: string) =>
  page.getByRole("heading", { level: 2, name: text, exact: true });
/** A press right after a new fact came is not taken. */
const read = (page: Page) => page.waitForTimeout(450);

/** Open the facts of one entry. */
async function check(page: Page, title: string) {
  const { id } = await entryByTitle(page, title);
  await go(page, `profile/facts?entry=${id}`);
}
/** Bring in a job as an import does. */
const bringIn = (page: Page, title: string, highlights: string[]) =>
  call(page, "/career/import", "POST", {
    entries: [{ kind: "experience", title, highlights }],
  });

test("an entry that was brought in is checked fact by fact, without asking for a language", async ({
  page,
}) => {
  await page.goto("/");
  const lines = [
    "Acht neue Kolleginnen in der Medikamentenrunde angelernt.",
    "Die Übergabe der Nachtschicht um zehn Minuten verkürzt.",
  ];
  await bringIn(page, "Pflegefachfrau", lines);
  await check(page, "Pflegefachfrau");
  await expect(page.getByText("Fact 1 of 3")).toBeVisible();
  for (const text of ["Pflegefachfrau", ...lines]) {
    await expect(fact(page, text)).toBeVisible();
    await read(page);
    await yes(page).click();
  }
  await expect(
    page.getByText("You have checked everything about Pflegefachfrau."),
  ).toBeVisible();
  await expect(page.locator("#content")).toBeFocused();
  // What the preparation of a CV asks of an entry and of its lines.
  expect(await entryByTitle(page, "Pflegefachfrau")).toMatchObject({
    verified: true,
    visibility: "visible",
  });
  expect(await linesOf(page, "Pflegefachfrau")).toMatchObject(
    lines.map((text) => ({
      text,
      approved: true,
      visibility: "visible",
    })),
  );
});

test("confirming a line needs no language and can be undone", async ({
  page,
}) => {
  await page.goto("/");
  await check(page, SENIOR);
  await expect(yes(page)).toBeVisible();
  await expect(page.getByText("Written in", { exact: false })).toHaveCount(0);
  await yes(page).click();
  await told(page, "Checked.");
  expect((await linesOf(page, SENIOR))[3]).toMatchObject({
    approved: true,
  });
  // Undo takes the yes back.
  await page.getByRole("button", { name: "Undo" }).click();
  await expect
    .poll(async () => (await linesOf(page, SENIOR))[3].approved)
    .toBe(false);
});

test("yes to all checks everything but what is hidden", async ({ page }) => {
  await page.goto("/");
  const hidden = await entryByTitle(page, "Synthetic project 03");
  await review(page, "entry", hidden, { visibility: "hidden" });
  await go(page, "profile/facts");
  await page.getByRole("button", { name: /^Say yes to all \d+/ }).click();
  const all = sheet(page, /^Check all \d+$/);
  await all.getByRole("button", { name: /^Yes, all \d+$/ }).click();
  await told(page, /^Checked \d+ facts\./);
  await expect(page.getByText("You have checked every fact.")).toBeVisible();
  const { entries, lines } = await facts(page);
  for (const item of entries) expect(item.verified).toBe(item.id !== hidden.id);
  for (const item of lines)
    if (item.career_id !== hidden.id) expect(item.approved).toBe(true);
});

test("a line is changed, taken out, hidden or put off", async ({ page }) => {
  await page.goto("/");
  const texts = ["Alpha for the ward.", "Beta for the ward.", "Gamma for it."];
  await bringIn(page, "Ward nurse", texts);
  await check(page, "Ward nurse");
  await read(page);
  // Put off, the entry comes last.
  await page.getByText("More choices").click();
  await page.getByRole("button", { name: "Skip it for now" }).click();
  await expect(fact(page, texts[0])).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "Change it" }).click();
  const words = page.getByLabel("The right words");
  await expect(words).toHaveValue(texts[0]);
  await words.fill("Trained eight colleagues.");
  await words.press("ControlOrMeta+Enter");
  await told(page, "Changed and checked.");

  await expect(fact(page, texts[1])).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "No, take it out" }).click();
  await told(page, "Took it out.");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect
    .poll(async () => (await linesOf(page, "Ward nurse")).length)
    .toBe(3);

  await expect(fact(page, texts[1])).toBeVisible();
  await read(page);
  await page.getByText("More choices").click();
  // The service asks first only for a whole entry.
  await expect(
    page.getByRole("button", { name: "Ask me before it is used" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Hide it. Never use it" }).click();
  await told(page, "Hidden. It is never used.");
  await expect(fact(page, texts[2])).toBeVisible();
  const [first, second] = await linesOf(page, "Ward nurse");
  expect(first).toMatchObject({
    text: "Trained eight colleagues.",
    approved: true,
  });
  expect(second).toMatchObject({ approved: false, visibility: "hidden" });
});

test("a sentence that is typed stays, whatever happens to the page", async ({
  page,
}) => {
  await page.goto("/");
  await check(page, SENIOR);
  const line = (await linesOf(page, SENIOR))[3];
  await read(page);
  await page.getByRole("button", { name: "Change it" }).click();
  const words = page.getByLabel("The right words");
  await words.fill("Trained eight colleagues.");
  // The answer does not arrive, and the CV cannot be read again.
  const career = "**/api/v1/career/{entries,highlights}**";
  await page.route(career, (route) => route.fulfill({ status: 400, json: {} }));
  await page.getByRole("button", { name: "Keep it" }).click();
  await expect(
    alarm(page).filter({ hasText: "Chai could not read your facts again" }),
  ).toBeVisible();
  await expect(page.getByText("Your answers are kept")).toHaveCount(0);
  await expect(words).toHaveValue("Trained eight colleagues.");
  await page.unroute(career);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Chai could not read your facts")).toHaveCount(0);

  await page.getByRole("button", { name: "Stop for now" }).click();
  await expect(page).toHaveURL(/#profile$/);
  // Reworded elsewhere meanwhile, its new words stand above the typed ones.
  await call(page, `/career/highlights/${line.id}`, "PATCH", {
    expected_version: line.version,
    text: NEW,
  });
  await check(page, SENIOR);
  await page.reload();
  await expect(words).toHaveValue("Trained eight colleagues.");
  await expect(fact(page, NEW)).toBeVisible();
  await page.getByRole("button", { name: "Keep it" }).click();
  await told(page, "Changed and checked.");
  expect((await linesOf(page, SENIOR))[3]).toMatchObject({
    text: "Trained eight colleagues.",
    approved: true,
  });
});

test("an Undo that fails says so, also after the last fact", async ({
  page,
}) => {
  await page.goto("/");
  await bringIn(page, "Ward nurse", ["Trained eight colleagues."]);
  await review(page, "entry", await entryByTitle(page, "Ward nurse"), {
    verified: true,
  });
  const [line] = await linesOf(page, "Ward nurse");
  await check(page, "Ward nurse");
  await read(page);
  await page.getByRole("button", { name: "No, take it out" }).click();
  await expect(page.getByText("You have checked everything")).toBeVisible();
  await page.route(
    "**/api/v1/career/highlights",
    (route) => route.fulfill({ status: 503, json: {} }),
    { times: 1 },
  );
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(alarm(page)).toContainText(
    "Chai could not confirm that this was taken back.",
  );
  expect(await linesOf(page, "Ward nurse")).toEqual([]);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(fact(page, "Trained eight colleagues.")).toBeVisible();
  expect(await linesOf(page, "Ward nurse")).toMatchObject([
    { text: line.text, approved: false },
  ]);
});

test("a whole entry is changed, asked for first or deleted from here", async ({
  page,
}) => {
  await page.goto("/");
  await bringIn(page, "Ward nurse", []);
  await check(page, "Ward nurse");
  await read(page);
  await page.getByRole("button", { name: "Change it" }).click();
  const edit = sheet(page, "Edit work");
  await edit.getByLabel("Employer").fill("Fern Clinic");
  await keep(page);
  // The message that it is kept says the name too.
  await expect(page.getByRole("main").getByText("Fern Clinic")).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "No, take it out" }).click();
  const ask = sheet(page, "Delete an entry");
  await expect(ask).toContainText("Delete Ward nurse, Fern Clinic?");
  await ask.getByRole("button", { name: "Keep it" }).click();
  await page.getByText("More choices").click();
  await page.getByRole("button", { name: "Ask me before it is used" }).click();
  await told(page, "Chai asks you before it is used.");
  expect(await entryByTitle(page, "Ward nurse")).toMatchObject({
    verified: true,
    visibility: "ask",
  });
});

test("in the sheet a checked line is doubted or hidden", async ({ page }) => {
  await go(page, "profile");
  await editEntry(page, SENIOR);
  await lineMenu(page, 1, "I am not sure it is true");
  await lineMenu(page, 3, "Hide it. Never use it");
  await lineMenu(page, 4, "Yes, it is true");
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect(await linesOf(page, SENIOR)).toMatchObject([
    { approved: false, visibility: "visible" },
    { approved: true, visibility: "visible" },
    { approved: true, visibility: "hidden" },
    { approved: true, visibility: "visible" },
  ]);
});

test("in the sheet an entry is asked for first and stays checked", async ({
  page,
}) => {
  await go(page, "profile");
  const edit = await editEntry(page, SENIOR);
  await edit.getByText("More choices").click();
  await edit.getByRole("radio", { name: "Ask me first" }).click();
  await keep(page);
  await told(page, "Kept Example Labs.");
  await expect(
    page
      .getByRole("article", { name: SENIOR, exact: true })
      .getByText("Ask first"),
  ).toBeVisible();
  expect(await entryByTitle(page, SENIOR)).toMatchObject({
    verified: true,
    visibility: "ask",
  });
});

test("typed lines keep their own words without labels", async ({ page }) => {
  await go(page, "profile");
  await editEntry(page, SENIOR);
  for (const [at, text] of [
    [5, "Führte zwei neue Kollegen ein."],
    [6, "Kubernetes"],
  ] as const) {
    await page.getByRole("button", { name: "Add a line" }).click();
    await page.getByRole("textbox", { name: `Line ${at}` }).fill(text);
  }
  await keep(page);
  await told(page, "Kept Example Labs.");
  expect((await linesOf(page, SENIOR)).slice(4)).toMatchObject([
    { text: "Führte zwei neue Kollegen ein.", approved: true },
    { text: "Kubernetes", approved: true },
  ]);
});

test("201 lines added at once are checked without labels", async ({ page }) => {
  test.skip(isPhone(page), "The sheet sends the same requests on a phone.");
  test.slow();
  await go(page, "profile");
  await editEntry(page, SENIOR);
  await page
    .getByRole("button", { name: "Add a line" })
    .evaluate(async (add: HTMLElement) => {
      const rows = () =>
        document.querySelectorAll<HTMLTextAreaElement>(".cv-line textarea");
      const set = Object.getOwnPropertyDescriptor(
        HTMLTextAreaElement.prototype,
        "value",
      )!.set!;
      for (let at = 0; at < 201; at += 1) {
        const before = rows().length;
        add.click();
        while (rows().length === before)
          await new Promise((resolve) => setTimeout(resolve));
        const field = [...rows()].at(-1)!;
        set.call(field, `Synthetic result ${at}.`);
        field.dispatchEvent(new Event("input", { bubbles: true }));
        while (field.value === "")
          await new Promise((resolve) => setTimeout(resolve));
      }
    });
  await keep(page);
  await expect(slip(page, "Kept Example Labs.")).toBeVisible({
    timeout: 60_000,
  });
  const { lines } = await facts(page);
  const added = lines.filter((item) =>
    item.text.startsWith("Synthetic result"),
  );
  expect(added).toHaveLength(201);
  expect(added.filter((item) => !item.approved)).toEqual([]);
});

for (const { what, change } of [
  {
    what: "a line reworded",
    change: async (page: Page) => {
      const line = (await linesOf(page, SENIOR))[3];
      await call(page, `/career/highlights/${line.id}`, "PATCH", {
        expected_version: line.version,
        text: NEW,
      });
    },
  },
  {
    what: "a line added",
    change: async (page: Page) =>
      call(page, "/career/highlights", "POST", {
        career_id: (await entryByTitle(page, SENIOR)).id,
        text: NEW,
      }),
  },
  {
    what: "an entry reworded",
    change: (page: Page) => changeEntry(page, JUNIOR, { title: NEW }),
  },
])
  test(`${what} in another window is not confirmed unseen`, async ({
    page,
  }) => {
    await page.goto("/");
    const before = (await facts(page)).entries.filter((item) => item.verified);
    await go(page, "profile/facts");
    await page.getByRole("button", { name: /^Say yes to all/ }).click();
    const all = sheet(page, /^Check all \d+$/);
    await change(page);
    await all.getByRole("button", { name: /^Yes, all/ }).click();
    await expect(all).toHaveCount(0);
    const after = await facts(page);
    const unseen = [...after.entries, ...after.lines].find(
      (item) => (item.text ?? item.title) === NEW,
    );
    expect(unseen.verified ?? unseen.approved).toBe(false);
    if (what === "a line added") return;
    // It was read before it changed, so nothing of that answer holds.
    await expect(alarm(page)).toContainText(
      "This was changed in another window.",
    );
    expect(after.entries.filter((item) => item.verified)).toEqual(before);
  });

test("a line reworded behind its question is read again first", async ({
  page,
}) => {
  await page.goto("/");
  await check(page, SENIOR);
  const line = (await linesOf(page, SENIOR))[3];
  await expect(fact(page, line.text)).toBeVisible();
  await call(page, `/career/highlights/${line.id}`, "PATCH", {
    expected_version: line.version,
    text: NEW,
  });
  await read(page);
  await yes(page).click();
  await expect(alarm(page)).toContainText(
    "This was changed in another window.",
  );
  await expect(fact(page, NEW)).toBeVisible();
  expect((await linesOf(page, SENIOR))[3].approved).toBe(false);
});

test("a lost answer is called unknown, and the page shows what was kept", async ({
  page,
}) => {
  await page.goto("/");
  await check(page, JUNIOR);
  await page.route(
    "**/api/v1/career/review",
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await read(page);
  await yes(page).click();
  await expect(fact(page, (await linesOf(page, JUNIOR))[3].text)).toBeVisible();
  await expect(alarm(page)).toContainText("Chai could not confirm");
});

test("a failure in a later part says how many facts are checked", async ({
  page,
}) => {
  await page.goto("/");
  const before = await facts(page);
  const checked = [...before.entries, ...before.lines].filter(
    (item) => item.verified ?? item.approved,
  ).length;
  await call(page, "/career/import", "POST", {
    entries: Array.from({ length: 200 }, (_, at) => ({
      kind: "project",
      title: `Synthetic shift plan ${at}`,
    })),
  });
  await go(page, "profile/facts");
  let requests = 0;
  await page.route("**/api/v1/career/review", (route) => {
    requests += 1;
    return requests === 2
      ? route.fulfill({ status: 503, json: {} })
      : route.continue();
  });
  await page.getByRole("button", { name: /^Say yes to all/ }).click();
  await page.getByRole("button", { name: /^Yes, all/ }).click();
  await expect(alarm(page)).toContainText(
    /200 of \d+ facts are checked\. Chai could not confirm the rest\./,
  );
  expect(requests).toBe(2);
  const { entries, lines } = await facts(page);
  expect(
    [...entries, ...lines].filter((item) => item.verified ?? item.approved),
  ).toHaveLength(checked + 200);
  await expect(page.getByRole("button", { name: /^Say yes/ })).toBeVisible();
});

test("a job is checked with the keyboard alone, fact after fact", async ({
  page,
}) => {
  await page.goto("/");
  await bringIn(page, "Ward nurse", ["Trained eight colleagues."]);
  await check(page, "Ward nurse");
  await settled(page);
  const button = yes(page);
  for (const text of ["Ward nurse", "Trained eight colleagues."]) {
    await expect(fact(page, text)).toBeVisible();
    for (let at = 0; at < 30; at += 1) {
      if (await button.evaluate((el) => el === document.activeElement)) break;
      await page.keyboard.press(tabKey(page));
    }
    await expect(button).toBeFocused();
    await read(page);
    await page.keyboard.press("Enter");
  }
  await expect(page.getByText("You have checked everything")).toBeVisible();
  expect(await linesOf(page, "Ward nurse")).toMatchObject([{ approved: true }]);
});

test("facts that cannot be read are there after Try again", async ({
  page,
}) => {
  await page.route(
    /\/api\/v1\/career\/highlights\?/,
    (route) => route.fulfill({ status: 400, json: {} }),
    { times: 1 },
  );
  await go(page, "profile/facts");
  await expect(page.getByText("Chai could not read your facts")).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Fact 1 of")).toBeVisible();
});

for (const theme of ["light", "dark"] as const)
  test(`checking has no serious accessibility finding and fits (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await go(page, "profile/facts");
    await settled(page);
    expect(await findings(page)).toEqual([]);
    await page.getByRole("button", { name: /^Say yes to all/ }).click();
    expect(await findings(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await check(page, SENIOR);
    await page.getByText("More choices").click();
    await read(page);
    expect(await findings(page)).toEqual([]);
    await page.setViewportSize({ width: 320, height: 640 });
    await fitsViewport(page);
  });
