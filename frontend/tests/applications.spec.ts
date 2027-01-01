import { test, expect, type Locator, type Page } from "./fixtures";
import {
  call,
  findings,
  fitsViewport,
  go,
  heading,
  isPhone,
  settled,
  themes,
  useTheme,
  poll,
} from "./session";

// All applications as a list, on the synthetic workspace of
// backend/tests/street_fixtures.py. Each test starts from the seeded workspace
// (fixtures.ts), and what a change left behind is read back from the server.

type Row = {
  id: string;
  version: number;
  applied_at: string | null;
  job: { company: string; title: string };
};

const table = (page: Page) => page.getByRole("table", { name: "Applications" });
/** The links of the rows, in their order: one stands for its row. */
const links = (page: Page) => table(page).locator("th a");
const rowOf = (page: Page, { id }: Row) => page.locator(`tr[data-id="${id}"]`);
const linkOf = (page: Page, row: Row) => rowOf(page, row).locator("th a");
const slip = (page: Page) => page.locator(".ch-slip.at");
/** The words of a slip, without its buttons. */
const told = (page: Page) => slip(page).locator("> span");
const dialog = (page: Page) => page.getByRole("dialog");

/** Open the list and wait until all of it is there. */
async function open(page: Page, query = "") {
  await go(page, "applications" + query);
  await expect(table(page)).toBeVisible();
  await settled(page);
}

/** The applications of a stage, as the list has them. */
const inStage = async (page: Page, query: string): Promise<Row[]> =>
  (await call(page, `/applications?limit=200&${query}`)).items;

/** What a person decided about an application, as the server keeps it. */
async function kept(page: Page, { id }: Row) {
  const app = await call(page, `/applications/${id}`);
  return Object.fromEntries(
    [
      "stage",
      "outcome",
      "applied_at",
      "closed_on",
      "concluded_on",
      "closing_note",
      "asked_again_on",
      "snoozed_until",
      "deadline",
      "priority",
      "required_documents",
      "replies",
    ].map((key) => [key, app[key]]),
  );
}

/** Open the menu of a row. */
async function openMenu(row: Locator) {
  const button = row.getByRole("button", { name: /^More for/ });
  // A menu closes when the page scrolls: bring its button into sight before.
  await button.scrollIntoViewIfNeeded();
  await button.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => setTimeout(done))),
  );
  await button.click();
}

/** Choose something in the menu of a row. */
async function more(page: Page, row: Row, item: string) {
  await openMenu(rowOf(page, row));
  await page.getByRole("menuitem", { name: item }).click();
}

/** Take the last change back, and compare with what was there before. */
async function undone(page: Page, row: Row, before: unknown) {
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(told(page)).toHaveText(`${row.job.company} is as it was.`);
  expect(await kept(page, row)).toEqual(before);
}

/** Pick a row with the pointer, beside its link. */
const pick = (row: Locator, modifier: "ControlOrMeta" | "Shift") =>
  row
    .locator("td")
    .nth(1)
    .click({ modifiers: [modifier] });

test("the list starts with what is to be sent, opens an application and says how it is going", async ({
  page,
}) => {
  await open(page);
  await expect(page).toHaveTitle("Applications · Chai");
  const groups = table(page).locator(".grp");
  await expect(groups).toHaveText([
    "Ready to send",
    "Not finished",
    "Quiet for a long time",
    "Everything else",
  ]);
  const { stage_counts: counts } = await call(page, "/applications?limit=1");
  if (isPhone(page))
    await page
      .getByRole("combobox", { name: "Status" })
      .selectOption({ label: `Applied (${counts.applied})` });
  else
    await page
      .getByRole("tablist", { name: "Status" })
      .getByRole("tab", { name: `${counts.applied} Applied` })
      .click();
  await expect(page).toHaveURL(/#applications\?stage=applied$/);
  await expect(links(page)).toHaveCount(counts.applied);
  await links(page).first().click();
  await expect(page).toHaveURL(/#applications\/[^?]+$/);
  await page.goBack();
  await expect(links(page)).toHaveCount(counts.applied);
  // A press beside the link opens it too.
  await table(page).locator("tr[data-id] td").nth(1).click();
  await expect(page).toHaveURL(/#applications\/[^?]+$/);

  const going = page.getByRole("region", { name: "How it is going" });
  // From the list that is open already, and from another page.
  for (const before of ["applications?stage=applied", "today"]) {
    await go(page, before);
    await expect(going).toHaveCount(0);
    await go(page, "applications?section=stats");
    await settled(page);
    await expect(going).toBeInViewport();
  }
  const stats = await call(page, "/stats?period=90d");
  await expect(going).toContainText(`You sent ${stats.applied} applications.`);
  await expect(going).toContainText(`${stats.replied} of them got an answer`);
  await expect(going).toContainText(
    /for jobs added one by one, \d+ were answered/,
  );
  await going.getByRole("button", { name: "All time" }).click();
  await expect(page).toHaveURL(/period=all/);
  await expect(going.getByRole("button", { name: "All time" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await fitsViewport(page);
});

test("a phone shows the first application above the dock without repeating its group", async ({
  page,
}) => {
  test.skip(!isPhone(page), "A wide list has column headings.");
  await page.goto("/");
  const [app] = await inStage(page, "stage=ready");
  await call(page, `/applications/${app.id}`, "PATCH", {
    expected_version: app.version,
    priority: 3,
  });
  await open(page);
  const row = rowOf(page, app);
  const status = row.getByRole("cell", { name: "Ready to send" });
  const priority = row.getByRole("cell", { name: "Medium priority" });
  for (const [width, height] of [
    [390, 844],
    [360, 640],
  ]) {
    await page.setViewportSize({ width, height });
    await settled(page);
    await expect(page.getByRole("combobox", { name: "Status" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Find one" })).toBeVisible();
    const title = (await links(page).first().boundingBox())!;
    expect(title.y + title.height).toBeLessThanOrEqual(
      (await page.locator(".ch-dock").boundingBox())!.y,
    );
    await expect(status).toHaveCSS("position", "absolute");
    await expect(priority).toHaveCSS("position", "absolute");
    await expect(
      table(page).getByRole("cell", { name: "High priority" }).first(),
    ).toHaveCSS("position", "static");
  }
  await page.getByRole("combobox", { name: "Status" }).selectOption("ready");
  await expect(table(page).locator(".grp")).toHaveCount(0);
  await expect(status).toHaveCSS("position", "static");
  // One long press reveals even a lower priority before changing it.
  await row.dispatchEvent("pointerdown", {
    pointerType: "touch",
    isPrimary: true,
  });
  await expect(row.getByRole("checkbox")).toBeChecked();
  await expect(priority).toHaveCSS("position", "static");
});

test("every status of the list is in sight at tablet widths", async ({
  page,
}) => {
  test.skip(
    test.info().project.name !== "chromium",
    "Widths are set by the test; one project is enough.",
  );
  for (const width of [768, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    await open(page);
    const hidden = await page
      .getByRole("tablist", { name: "Status" })
      .evaluate((list) => {
        const edge = list.getBoundingClientRect();
        return [...list.querySelectorAll("[role=tab]")]
          .filter((tab) => {
            const box = tab.getBoundingClientRect();
            return box.left < edge.left - 1 || box.right > edge.right + 1;
          })
          .map((tab) => tab.textContent);
      });
    expect(hidden, `hidden at ${width}px`).toEqual([]);
    await fitsViewport(page);
  }
});

test("the keys work without a row in focus first: j, k, x, Shift J, Escape, / and Enter", async ({
  page,
}) => {
  test.skip(isPhone(page), "A phone has no keyboard.");
  await open(page);
  await expect(heading(page)).toHaveText("Applications");
  await page.keyboard.press("j");
  await expect(links(page).first()).toBeFocused();
  const first = await links(page).first().boundingBox();
  await page.keyboard.press("x");
  const bar = page.getByRole("group", { name: "With what is picked" });
  await expect(bar).toContainText("1 picked");
  expect(await links(page).first().boundingBox()).toEqual(first);
  await page.keyboard.press("Shift+J");
  await page.keyboard.press("Shift+J");
  await expect(bar).toContainText("3 picked");
  await expect(links(page).nth(2)).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(bar).toHaveCount(0);
  await page.keyboard.press("End");
  await expect(links(page).last()).toBeFocused();
  await page.keyboard.press("k");
  await page.keyboard.press("ArrowUp");
  await expect(links(page).nth((await links(page).count()) - 3)).toBeFocused();
  await page.keyboard.press("Home");
  await page.keyboard.press("j");
  await page.keyboard.press("/");
  await expect(page.getByLabel("Find one")).toBeFocused();
  // In a field the keys are letters.
  await page.keyboard.type("jx");
  await expect(bar).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Nothing matches “jx”" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Clear the search" }).click();
  await expect(page.getByLabel("Find one")).toBeFocused();
  const second = links(page).nth(1);
  const target = await second.getAttribute("href");
  await second.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`${target}$`));
});

test("a long list is worked off with one key: closed as no reply, and the next one is in focus", async ({
  page,
}) => {
  test.skip(isPhone(page), "A phone has no keyboard.");
  await open(page, "?stage=applied");
  const sent = links(page);
  const count = await sent.count();
  expect(count).toBeGreaterThan(3);
  const [first, second, third] = await sent.evaluateAll((all) =>
    all.map((link) => link.getAttribute("href")),
  );
  await page.keyboard.press("j");
  await page.keyboard.press("j");
  await page.keyboard.press("c");
  await expect(sent).toHaveCount(count - 1);
  await expect(told(page)).toHaveText(/^Closed .+ as no reply\.$/);
  // The row that moved up has the focus: the same key closes it too.
  await expect(page.locator(":focus")).toHaveAttribute("href", third!);
  await page.keyboard.press("c");
  await expect(sent).toHaveCount(count - 2);
  await page.keyboard.press("ControlOrMeta+z");
  await expect(sent).toHaveCount(count - 1);
  await page.keyboard.press("Home");
  await expect(page.locator(":focus")).toHaveAttribute("href", first!);
  await expect(page.locator(`a[href="${second}"]`)).toHaveCount(0);
  await expect(page.locator(`a[href="${third}"]`)).toHaveCount(1);

  // In the whole list a closed row only moves to the end.
  await open(page);
  const applied = (await inStage(page, "stage=applied"))[0];
  const link = linkOf(page, applied);
  const next = await sent.evaluateAll(
    (all, id) =>
      all[
        all.findIndex((one) => one.getAttribute("href")!.endsWith(id)) + 1
      ].getAttribute("href"),
    applied.id,
  );
  await link.focus();
  await page.keyboard.press("c");
  await expect(rowOf(page, applied)).toContainText("No reply. Closed today");
  await expect(page.locator(":focus")).toHaveAttribute("href", next!);
});

for (const [answer, label, after] of [
  ["They want to talk", "Day of the interview", "interview"],
  ["They made an offer", "Answer by", "offer"],
  ["They said no", "", "closed"],
  ["Something else", "", "applied"],
])
  test(`an answer, “${answer}”, is kept with its days, and Undo brings everything back`, async ({
    page,
  }) => {
    await open(page, "?stage=applied");
    const [row] = await inStage(page, "stage=applied");
    const before = await kept(page, row);
    if (isPhone(page)) await more(page, row, "They answered");
    else {
      await linkOf(page, row).focus();
      await page.keyboard.press("r");
    }
    const ask = dialog(page);
    await expect(ask).toContainText("What did they write?");
    await ask.getByRole("button", { name: answer }).click();
    // The slip of that answer has taken its place.
    await expect(ask.getByRole("button", { name: answer })).toHaveCount(0);
    if (label) {
      await ask.getByRole("textbox", { name: label }).fill("7 January 2031");
      if (after === "interview") await ask.getByLabel("Time").fill("9.30");
    }
    await ask.getByRole("textbox").last().fill("Sam wrote, very kind.");
    await ask
      .getByRole("button", { name: /^(Stamp it|Close it|Keep it)$/ })
      .click();
    await expect(ask).toHaveCount(0);
    await expect(told(page)).toContainText(row.job.company);
    const now = await kept(page, row);
    expect(now.stage).toBe(after);
    const added = now.replies.find(
      ({ id }: { id: string }) =>
        !before.replies.some((old: { id: string }) => old.id === id),
    );
    expect(added.note).toBe("Sam wrote, very kind.");
    if (after === "interview")
      expect(added.interview).toMatchObject({
        day: "2031-01-07",
        time: "09:30",
      });
    if (after === "offer") expect(added.answer_by).toBe("2031-01-07");
    if (after === "closed") expect(now.outcome).toBe("rejected");
    await undone(page, row, before);
  });

for (const filter of ["", "?stage=applied"])
  for (const action of ["Fix the status", "Close it", "They answered"])
    test(`a refused ${action} keeps the newer decision in ${filter || "the whole list"}`, async ({
      page,
    }) => {
      await open(page, filter);
      const [row] = await inStage(page, "stage=applied");
      await more(page, row, action);
      const ask = dialog(page);
      if (action === "They answered") {
        await ask.getByRole("button", { name: "They made an offer" }).click();
        await ask.getByLabel("What they offer").fill("Start in May.");
      } else {
        const name = action === "Close it" ? "I stopped" : "Interview";
        await ask.getByRole("radio", { name }).check();
      }
      const saved = await call(page, `/applications/${row.id}`, "PATCH", {
        expected_version: row.version,
        stage: "closed",
        outcome: "no_response",
        closing_note: "I waited a month.",
      });
      const submit = ask.getByRole("button", {
        name: /^(Change it|Close it|Stamp it)$/,
      });
      if (action === "They answered" && filter)
        await ask.getByRole("textbox", { name: "Answer by" }).press("Enter");
      else await submit.click();
      await expect(ask.getByRole("alert")).toContainText(
        "changed somewhere else",
      );
      await ask.locator("form").dispatchEvent("submit");
      await settled(page);
      expect(await call(page, `/applications/${row.id}`)).toMatchObject({
        version: saved.version,
        stage: "closed",
        outcome: "no_response",
        closing_note: "I waited a month.",
      });
      await expect(submit).toBeDisabled();
      await expect(ask.getByRole("button", { name: "Back" })).toBeFocused();
      if (action === "They answered")
        await expect(ask.getByLabel("What they offer")).toHaveValue(
          "Start in May.",
        );
    });

test("a second stamp in the list cannot reopen an application closed elsewhere", async ({
  page,
}) => {
  await open(page, "?stage=ready");
  const [row] = await inStage(page, "stage=ready");
  await more(page, row, "Stamp “Applied”");
  await call(page, `/applications/${row.id}`, "PATCH", {
    expected_version: row.version,
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  const stamp = dialog(page).getByRole("button", { name: "Stamp it" });
  await stamp.click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  await expect(stamp).toBeDisabled();
  await dialog(page).locator("form").dispatchEvent("submit");
  await settled(page);
  expect(await kept(page, row)).toMatchObject({
    stage: "closed",
    closing_note: "Too far away.",
  });
});

test("everything else a row can do, each with its way back", async ({
  page,
}) => {
  test.slow();
  await open(page);
  const [ready] = await inStage(page, "stage=ready");
  const applied = (await inStage(page, "stage=applied")).at(-1)!;
  const [closed] = await inStage(page, "stage=closed");

  let before = await kept(page, ready);
  await more(page, ready, "Stamp “Applied”");
  await dialog(page)
    .getByRole("textbox", { name: "Sent on" })
    .fill("yesterday");
  await dialog(page).getByRole("button", { name: "Stamp it" }).click();
  await expect(told(page)).toContainText("Stamped “Applied” on");
  expect((await kept(page, ready)).stage).toBe("applied");
  await undone(page, ready, before);

  await more(page, ready, "Deadline and priority");
  await dialog(page)
    .getByRole("textbox", { name: "They close on" })
    .fill("3 February 2031");
  await dialog(page)
    .getByLabel(/How important/)
    .selectOption("Low");
  // Enter reads the day that was just typed, and saves.
  await dialog(page)
    .getByRole("textbox", { name: "They close on" })
    .press("Enter");
  await expect(told(page)).toContainText("Kept the deadline and priority for");
  expect(await kept(page, ready)).toMatchObject({
    deadline: "2031-02-03",
    priority: 4,
  });
  await undone(page, ready, before);

  await more(page, ready, "Which papers they want");
  await dialog(page).getByLabel("A letter").check();
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(told(page)).toContainText("Kept the papers for");
  expect((await kept(page, ready)).required_documents).toEqual([
    "cv",
    "letter",
  ]);
  await undone(page, ready, before);

  before = await kept(page, applied);
  await more(page, applied, "I asked again today");
  await expect(told(page)).toContainText("again today.");
  expect((await kept(page, applied)).asked_again_on).toBeTruthy();
  await undone(page, applied, before);

  await more(page, applied, "Fix the status");
  await dialog(page).getByRole("radio", { name: "Interview" }).check();
  await dialog(page).getByRole("button", { name: "Change it" }).click();
  await expect(told(page)).toContainText("is now Interview.");
  await undone(page, applied, before);

  // A status of Closed asks how it ended.
  await more(page, applied, "Fix the status");
  await dialog(page).getByRole("radio", { name: "Closed" }).check();
  await dialog(page).getByRole("button", { name: "Change it" }).click();
  await expect(dialog(page)).toContainText("How did it end?");
  await expect(
    dialog(page).getByRole("radio", { name: "I took the job" }),
  ).toBeDisabled();
  await dialog(page).getByRole("radio", { name: "I stopped" }).check();
  await dialog(page).getByLabel("Your reason").fill("Too far away.");
  await dialog(page).getByRole("button", { name: "Close it" }).click();
  await expect(told(page)).toContainText("Closed ");
  expect(await kept(page, applied)).toMatchObject({
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
  await undone(page, applied, before);

  before = await kept(page, closed);
  await more(page, closed, "Open it again");
  await expect(told(page)).toContainText("again.");
  expect((await kept(page, closed)).stage).not.toBe("closed");
  await undone(page, closed, before);

  await more(page, ready, "Delete for good");
  await expect(dialog(page)).toContainText("This cannot be undone.");
  await dialog(page).getByRole("button", { name: "Delete for good" }).click();
  await expect(told(page)).toContainText("The ad stays in Jobs.");
  await expect(rowOf(page, ready)).toHaveCount(0);
  await expect(slip(page).getByRole("button", { name: "Undo" })).toHaveCount(0);
});

test("a change that is refused keeps the slip and what was typed; a second press sends nothing", async ({
  page,
}) => {
  await open(page, "?stage=applied");
  const [row] = await inStage(page, "stage=applied");
  let sent = 0;
  await page.route(`**/api/v1/applications/${row.id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    sent += 1;
    // Slow enough for a second press, then no answer.
    await new Promise((done) => setTimeout(done, 300));
    return route.abort();
  });
  await more(page, row, "They answered");
  await dialog(page).getByRole("button", { name: "Something else" }).click();
  await dialog(page)
    .getByLabel("In a few words")
    .fill("Two references, please.");
  await dialog(page).getByRole("button", { name: "Keep it" }).dblclick();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "It may have happened anyway",
  );
  expect(sent).toBe(1);
  // Nothing can be typed while it is on its way, and then it goes on there.
  const words = dialog(page).getByLabel("In a few words");
  const day = dialog(page).getByRole("textbox", { name: "When?" });
  await words.focus();
  await day.press("Enter");
  await expect(dialog(page).getByText("Keeping it")).toBeVisible();
  await page.keyboard.type("lost");
  // A save still on its way would be stored once its route is gone.
  await expect(dialog(page).getByText("Keeping it")).toHaveCount(0);
  expect(sent).toBe(2);
  await expect(day).toBeFocused();
  await expect(words).toHaveValue("Two references, please.");
  await page.unroute(`**/api/v1/applications/${row.id}`);

  // Somebody changed it meanwhile: it says so, and the next try is kept.
  await call(page, `/applications/${row.id}`, "PATCH", {
    expected_version: row.version,
    priority: 5,
  });
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(dialog(page).getByRole("alert")).toContainText(
    "changed somewhere else",
  );
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(dialog(page)).toHaveCount(0);
  expect((await kept(page, row)).replies.at(-1).note).toBe(
    "Two references, please.",
  );

  // A day that is still to come, or cannot be read, is refused in its place.
  await more(page, row, "They answered");
  await dialog(page).getByRole("button", { name: "They want to talk" }).click();
  const wrote = dialog(page).getByRole("textbox", {
    name: "When did they write?",
  });
  await wrote.fill("1 January 2031");
  await wrote.press("Tab");
  await expect(dialog(page)).toContainText("This day is still to come.");
  await expect(
    dialog(page).getByRole("button", { name: "Stamp it" }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
});

test("an open slip writes over nothing that changed meanwhile, unless it is told to", async ({
  page,
}) => {
  await page.clock.install();
  await open(page);
  const [row] = await inStage(page, "stage=ready");
  /** Change it somewhere else, and let the page read it. */
  const elsewhere = async (patch: object) => {
    const { version } = await call(page, `/applications/${row.id}`);
    await call(page, `/applications/${row.id}`, "PATCH", {
      expected_version: version,
      ...patch,
    });
    const read = page.waitForResponse(/applications\?/);
    await poll(page);
    await read;
    await settled(page);
  };
  const keep = dialog(page).getByRole("button", { name: "Keep it" });

  // Only the priority is changed here: the new deadline stays.
  await more(page, row, "Deadline and priority");
  await elsewhere({ deadline: "2031-02-03" });
  await dialog(page)
    .getByLabel(/How important/)
    .selectOption("Low");
  await keep.click();
  await expect(told(page)).toContainText("Kept");
  expect(await kept(page, row)).toMatchObject({
    deadline: "2031-02-03",
    priority: 4,
  });

  // The papers were changed in both places: refused, shown, then decided.
  await more(page, row, "Which papers they want");
  await elsewhere({ required_documents: ["letter"] });
  await dialog(page).getByLabel("A letter").check();
  await keep.click();
  const both = page.getByRole("dialog", { name: "Changed somewhere else" });
  await expect(both).toContainText("The list of papers was changed");
  await expect(both).toContainText("Letter");
  expect((await kept(page, row)).required_documents).toEqual(["letter"]);
  await both.getByRole("button", { name: "Keep mine" }).click();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  expect((await kept(page, row)).required_documents).toEqual(["cv", "letter"]);
});

test.describe("in the evening in New York", () => {
  test.use({ timezoneId: "America/New_York" });

  test("no reply is closed on the day it is there", async ({ page }) => {
    // Half past eight in the evening, which is the next day in UTC.
    const now = new Date();
    now.setUTCHours(1, 30, 0, 0);
    await page.clock.setFixedTime(now);
    const day = new Date(+now - 86_400_000).toISOString().slice(0, 10);
    await open(page, "?waiting=1");
    const quiet = await inStage(page, "needs=close");
    await more(page, quiet[0], "Close as no reply");
    await expect(told(page)).toContainText("as no reply.");
    expect((await kept(page, quiet[0])).closed_on).toBe(day);
    await page.getByRole("button", { name: /^Close .*as no reply$/ }).click();
    await expect(told(page)).toContainText(/^Closed \d+ application/);
    expect((await kept(page, quiet[1])).closed_on).toBe(day);
  });
});

test("everyone who is quiet for long is closed together, and Undo opens them again", async ({
  page,
}) => {
  await go(page, "today");
  const quiet = await inStage(page, "needs=close");
  expect(quiet.length).toBeGreaterThan(1);
  const before = await Promise.all(quiet.map((row) => kept(page, row)));
  await page.getByRole("link", { name: /^Go through them: .+quiet/ }).click();
  await expect(links(page)).toHaveCount(quiet.length);
  const { no_reply } = await call(page, "/applications?limit=1");
  await expect(page.locator("#content")).toContainText(
    `${quiet.length} applications without an answer for ${no_reply.days} days or more.`,
  );
  await page
    .getByRole("button", { name: `Close all ${quiet.length} as no reply` })
    .click();
  await expect(told(page)).toHaveText(`Closed ${quiet.length} applications.`);
  await expect(
    page.getByRole("heading", { name: "You went through them all" }),
  ).toBeVisible();
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(told(page)).toHaveText("All are as they were.");
  await expect(links(page)).toHaveCount(quiet.length);
  expect(await Promise.all(quiet.map((row) => kept(page, row)))).toEqual(
    before,
  );
  await page.getByRole("button", { name: "Show all applications" }).click();
  await expect(page).toHaveURL(/#applications$/);
});

test("several at once: only what fits all of them, and the one that failed is named", async ({
  page,
}) => {
  await open(page, "?stage=applied");
  const rows = table(page).locator("tr[data-id]");
  const bar = page.getByRole("group", { name: "With what is picked" });
  if (isPhone(page)) {
    // Without a keyboard: the menu begins, then a press on the row picks it.
    await rows
      .first()
      .getByRole("button", { name: /^More for/ })
      .click();
    await page.getByRole("menuitem", { name: "Pick several" }).click();
    await rows.nth(1).locator("td").nth(1).click();
    await page.getByRole("checkbox").nth(2).check();
  } else {
    await pick(rows.first(), "ControlOrMeta");
    await pick(rows.nth(2), "Shift");
  }
  await expect(bar).toContainText("3 picked");
  await expect(bar.getByRole("button")).toHaveText([
    "Close as no reply",
    "Close",
    "Set priority",
    "Clear",
  ]);
  const ids = await rows.evaluateAll((all) =>
    all.slice(0, 3).map((row) => (row as HTMLElement).dataset.id!),
  );
  const three = (await inStage(page, "stage=applied")).filter(({ id }) =>
    ids.includes(id),
  );
  const before = await Promise.all(three.map((row) => kept(page, row)));

  // One of them changes elsewhere: it stays picked and can be tried again.
  const late = three.find(({ id }) => id === ids[1])!;
  await call(page, `/applications/${late.id}`, "PATCH", {
    expected_version: late.version,
    salary: "EUR 70,000",
  });
  await bar.getByRole("button", { name: "Close as no reply" }).click();
  await expect(told(page)).toHaveText(
    `Closed 2 applications. ${late.job.company} could not be changed.`,
  );
  await expect(bar).toContainText("1 picked");
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(told(page)).toHaveText("All are as they were.");
  expect(await Promise.all(three.map((row) => kept(page, row)))).toEqual(
    before,
  );

  // The priority of several, and closing them with one reason.
  await page.getByRole("checkbox").first().check();
  await bar.getByRole("button", { name: "Set priority" }).click();
  await dialog(page).getByRole("combobox").selectOption("First");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(told(page)).toHaveText("Changed 2 applications.");
  expect((await kept(page, late)).priority).toBe(1);
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(told(page)).toHaveText("All are as they were.");
  expect(await Promise.all(three.map((row) => kept(page, row)))).toEqual(
    before,
  );
});

for (const stage of ["closed", "applied"])
  test(`a bulk retry can change priority but cannot reopen a newer ${stage} row`, async ({
    page,
  }) => {
    await open(page, `?stage=${stage}`);
    const [row] = await inStage(page, `stage=${stage}`);
    await more(page, row, "Pick several");
    const bar = page.getByRole("group", { name: "With what is picked" });
    const retry = slip(page).getByRole("button", { name: "Try again" });
    if (stage === "applied") {
      await bar.getByRole("button", { name: "Set priority" }).click();
      await dialog(page).getByRole("combobox").selectOption("First");
    }
    const saved = await call(page, `/applications/${row.id}`, "PATCH", {
      expected_version: row.version,
      ...(stage === "closed"
        ? { stage, outcome: "not_pursued", closing_note: "I moved." }
        : { salary: "EUR 61,000" }),
    });
    if (stage === "closed")
      await bar.getByRole("button", { name: "Reopen" }).click();
    else await dialog(page).getByRole("button", { name: "Keep it" }).click();
    await expect(told(page)).toContainText("could not be changed");
    if (stage === "closed") {
      await expect(retry).toHaveCount(0);
      expect(await call(page, `/applications/${row.id}`)).toMatchObject({
        stage,
        version: saved.version,
        closing_note: "I moved.",
      });
    } else {
      await retry.click();
      await expect(told(page)).toHaveText("Changed 1 application.");
      expect(await call(page, `/applications/${row.id}`)).toMatchObject({
        stage,
        priority: 1,
        salary: "EUR 61,000",
      });
    }
  });

test("one of several without an answer is not called unchanged, and stays picked", async ({
  page,
}) => {
  await open(page, "?stage=applied");
  const [first, second] = await inStage(page, "stage=applied");
  await more(page, first, "Pick several");
  await rowOf(page, second).getByRole("checkbox").check();
  await page.route(`**/api/v1/applications/${second.id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    await route.fetch();
    return route.abort();
  });
  const bar = page.getByRole("group", { name: "With what is picked" });
  await bar.getByRole("button", { name: "Set priority" }).click();
  await dialog(page).getByRole("combobox").selectOption("First");
  await dialog(page).getByRole("button", { name: "Keep it" }).click();
  await expect(told(page)).toHaveText(
    "Changed 1 application. Chai did not answer for 1 application, so look before you try again.",
  );
  await expect(slip(page).getByRole("button")).toHaveText(["Undo", "×"]);
  await expect(bar).toContainText("1 picked");
  await expect(rowOf(page, second).getByRole("checkbox")).toBeChecked();
  expect((await kept(page, second)).priority).toBe(1);
});

/** Close applications as another window or a program does. */
async function end(page: Page, rows: Row[]) {
  await call(page, "/applications/bulk", "POST", {
    action: "close",
    outcome: "not_pursued",
    items: rows.map(({ id, version }) => ({ id, expected_version: version })),
  });
}

test("one that was talked about opens again as an interview", async ({
  page,
}) => {
  await go(page, "today");
  const [sent] = await inStage(page, "stage=applied");
  const row = await call(page, `/applications/${sent.id}`, "PATCH", {
    expected_version: sent.version,
    reply: { kind: "interview" },
  });
  await end(page, [row]);
  await open(page, "?stage=closed");
  await more(page, row, "Open it again");
  await expect(told(page)).toContainText("again.");
  expect((await kept(page, row)).stage).toBe("interview");
});

test("a reason stays with all refused rows and then with just the one left", async ({
  page,
}) => {
  await open(page, "?stage=applied");
  const [first, second] = await inStage(page, "stage=applied");
  // The last row has its own draft, separate from the shared reason.
  await more(page, second, "Close it");
  await dialog(page).getByLabel("What they wrote").fill("The job was filled.");
  await page.keyboard.press("Escape");
  await more(page, first, "Pick several");
  await rowOf(page, second).getByRole("checkbox").check();
  const bar = page.getByRole("group", { name: "With what is picked" });
  const close = bar.getByRole("button", { name: "Close", exact: true });
  const reason = dialog(page).getByLabel("Your reason");
  const submit = dialog(page).getByRole("button", { name: "Close them" });
  await close.click();
  await dialog(page).getByRole("radio", { name: "I stopped" }).check();
  await reason.fill("Too far away.");
  for (const row of [first, second])
    await call(page, `/applications/${row.id}`, "PATCH", {
      expected_version: row.version,
      salary: "EUR 61,000",
    });
  await submit.click();
  await expect(told(page)).toContainText("could not be changed");
  await expect(bar).toContainText("2 picked");
  await close.click();
  await expect(reason).toHaveValue("Too far away.");
  const current = await call(page, `/applications/${second.id}`);
  await call(page, `/applications/${second.id}`, "PATCH", {
    expected_version: current.version,
    salary: "EUR 62,000",
  });
  await submit.click();
  await expect(told(page)).toContainText("Closed 1 application.");
  await expect(bar).toContainText("1 picked");
  expect((await kept(page, first)).closing_note).toBe("Too far away.");
  expect((await kept(page, second)).stage).toBe("applied");
  await more(page, second, "Close it");
  await expect(dialog(page).getByLabel("What they wrote")).toHaveValue(
    "The job was filled.",
  );
  await page.keyboard.press("Escape");
  await close.click();
  await expect(reason).toHaveValue("Too far away.");
  await dialog(page).getByRole("button", { name: "Close it" }).click();
  await expect(dialog(page)).toHaveCount(0);
  expect(await kept(page, second)).toMatchObject({
    stage: "closed",
    outcome: "not_pursued",
    closing_note: "Too far away.",
  });
});

test("a reason for several stays a draft, and none is closed that changed meanwhile", async ({
  page,
}) => {
  await page.clock.install();
  await open(page, "?stage=applied");
  const [first, second] = await inStage(page, "stage=applied");
  for (const row of [first, second])
    if (isPhone(page)) {
      if (row === first) await more(page, row, "Pick several");
      else await rowOf(page, row).getByRole("checkbox").check();
    } else await pick(rowOf(page, row), "ControlOrMeta");
  const bar = page.getByRole("group", { name: "With what is picked" });
  await expect(bar).toContainText("2 picked");
  const close = bar.getByRole("button", { name: "Close", exact: true });
  const reason = dialog(page).getByLabel("What they wrote");
  await close.click();
  await reason.fill("Nobody was hired.");
  await page.keyboard.press("Escape");
  await expect(told(page)).toContainText("Your draft stays in this browser.");
  await close.click();
  await expect(reason).toHaveValue("Nobody was hired.");

  // One of them wants to talk, and the list has read it.
  await call(page, `/applications/${second.id}`, "PATCH", {
    expected_version: second.version,
    reply: { kind: "interview" },
  });
  const read = page.waitForResponse(/applications\?/);
  await poll(page);
  await read;
  await dialog(page).getByRole("button", { name: "Close them" }).click();
  await expect(told(page)).toHaveText(
    `Closed 1 application. ${second.job.company} could not be changed.`,
  );
  await expect(
    slip(page).getByRole("button", { name: "Try again" }),
  ).toHaveCount(0);
  expect((await kept(page, second)).stage).toBe("interview");
  expect(await kept(page, first)).toMatchObject({
    stage: "closed",
    closing_note: "Nobody was hired.",
  });
});

test("closed ones open again together, with the words they were closed with after Undo", async ({
  page,
}) => {
  test.skip(isPhone(page), "The same buttons as on a wide screen.");
  await go(page, "today");
  await end(page, await inStage(page, "stage=interview"));
  await end(page, await inStage(page, "stage=offer"));
  await open(page, "?stage=closed");
  const closed = await inStage(page, "stage=closed");
  const before = await Promise.all(closed.map((row) => kept(page, row)));
  await page.keyboard.press("j");
  await page.keyboard.press("x");
  for (let more = closed.length; more > 1; more--)
    await page.keyboard.press("Shift+J");
  await page.getByRole("button", { name: "Reopen" }).click();
  await expect(told(page)).toContainText(/^Opened \d/);
  // Each one opens as what is written down about it.
  for (const row of closed) {
    const { stage, replies, applied_at } = await kept(page, row);
    const came = (kind: string) =>
      replies.some((reply: { kind: string }) => reply.kind === kind);
    expect(stage).toBe(
      came("offer")
        ? "offer"
        : came("interview")
          ? "interview"
          : applied_at
            ? "applied"
            : "shortlisted",
    );
  }
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(told(page)).toContainText(/as (they were|it was)/);
  expect(await Promise.all(closed.map((row) => kept(page, row)))).toEqual(
    before,
  );
});

test("a finger does the two quick things: left closes as no reply, right keeps an answer", async ({
  page,
}) => {
  test.skip(!isPhone(page), "Swiping is for a finger.");
  await open(page, "?stage=applied");
  const [row] = await inStage(page, "stage=applied");
  const before = await kept(page, row);
  /** Move a finger over the row, in steps, and lift it. */
  const swipe = async (dx: number, dy = 0) => {
    const line = rowOf(page, row);
    await line.scrollIntoViewIfNeeded();
    const box = (await line.boundingBox())!;
    const from = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    const finger = { pointerType: "touch", isPrimary: true, bubbles: true };
    const at = (step: number) => ({
      ...finger,
      clientX: from.x + dx * step,
      clientY: from.y + dy * step,
    });
    await line.dispatchEvent("pointerdown", at(0));
    for (const step of [0.25, 0.5, 1])
      await line.dispatchEvent("pointermove", at(step));
    const words = await line.getAttribute("data-swipe");
    await line.dispatchEvent("pointerup", at(1));
    return words;
  };
  // Too short: it goes back and nothing happens.
  expect(await swipe(-50)).toBe("No reply");
  await expect(slip(page)).toHaveCount(0);
  expect(await swipe(-200)).toBe("No reply");
  await expect(told(page)).toHaveText(`Closed ${row.job.company} as no reply.`);
  await undone(page, row, before);
  expect(await swipe(200)).toBe("They answered");
  await expect(dialog(page)).toContainText("What did they write?");
  await dialog(page).getByRole("button", { name: "Close" }).click();
  expect(await kept(page, row)).toEqual(before);

  // A long press picks it.
  const line = rowOf(page, row);
  await line.dispatchEvent("pointerdown", {
    pointerType: "touch",
    isPrimary: true,
    clientX: 60,
    clientY: 300,
  });
  await expect(line.getByRole("checkbox")).toBeChecked();
});

test("one is found by word and by filter, and the address keeps all of it", async ({
  page,
}) => {
  await open(page);
  const { items } = await call(page, "/applications?limit=200");
  const wanted = items[0];
  const find = page.getByLabel("Find one");
  await find.fill(wanted.job.company);
  await expect(page).toHaveURL(/[?&]q=/);
  await expect(linkOf(page, wanted)).toBeVisible();
  await expect(find).toBeFocused();
  await find.fill("");
  await expect(links(page)).toHaveCount(items.length);

  await page.getByRole("button", { name: "Filter" }).click();
  const filter = page.getByRole("region", { name: "Filter" });
  await filter.getByLabel("Deadline").selectOption("None");
  await expect(page).toHaveURL(/deadline=none/);
  await filter.getByLabel("How it ended").selectOption("They said no");
  await expect(page).toHaveURL(/outcome=rejected/);
  const { total } = await call(
    page,
    "/applications?has_deadline=false&outcome=rejected&limit=1",
  );
  await expect(links(page)).toHaveCount(total);
  await page.reload();
  await expect(filter.getByLabel("Deadline")).toHaveValue("none");
  await filter.getByRole("button", { name: "Clear" }).click();
  await expect(links(page)).toHaveCount(items.length);
  await expect(filter).toBeVisible();

  await filter.getByLabel("Priority").selectOption("Last");
  await filter.getByLabel("How it ended").selectOption("I took the job");
  await expect(
    page.getByRole("heading", { name: "Nothing matches this filter" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Clear the filter" }).click();
  await expect(links(page)).toHaveCount(items.length);

  await page.getByRole("button", { name: /^Order:/ }).click();
  await page.getByRole("menuitemradio", { name: "By deadline" }).click();
  await expect(page).toHaveURL(/sort=deadline/);
  await expect(table(page).locator(".grp")).toHaveCount(0);
  const { items: dated } = await call(
    page,
    "/applications?sort=deadline&limit=1",
  );
  await expect(links(page).first()).toHaveAttribute(
    "href",
    `#applications/${dated[0].id}`,
  );
});

test("a list of hundreds shows one page after the other", async ({ page }) => {
  await go(page, "today");
  const { items } = await call(page, "/applications?limit=200");
  await page.route(
    /\/api\/v1\/applications\?(?!.*limit=1(&|$))/,
    async (route) => {
      const query = new URL(route.request().url()).searchParams;
      const offset = Number(query.get("offset") ?? 0);
      const size = Math.min(Number(query.get("limit")), 412 - offset);
      const response = await route.fetch();
      const json = await response.json();
      return route.fulfill({
        response,
        json: {
          ...json,
          total: 412,
          items: Array.from({ length: size }, (_, index) => ({
            ...items[(offset + index) % items.length],
            id: `AP-${offset + index}`,
          })),
        },
      });
    },
  );
  await open(page);
  await expect(links(page)).toHaveCount(200);
  await page.getByRole("button", { name: "Show 200 more of 212" }).click();
  await expect(links(page)).toHaveCount(400);
  await page.getByRole("button", { name: "Show the other 12" }).click();
  await expect(links(page)).toHaveCount(412);
});

test("the list says why it is empty or not here", async ({ page }) => {
  await go(page, "today");
  await page.route(/\/api\/v1\/applications\?/, (route) => route.abort());
  await go(page, "applications");
  await expect(page.locator("#content").getByRole("alert")).toContainText(
    "Could not load your applications",
    { timeout: 15_000 },
  );
  await page.unroute(/\/api\/v1\/applications\?/);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(table(page)).toBeVisible();

  await page.route(/\/api\/v1\/applications\?/, (route) =>
    route.fulfill({
      json: {
        items: [],
        total: 0,
        stage_counts: {},
        ask_again_due: 0,
        close_due: 0,
      },
    }),
  );
  await page.goto("/#today");
  await go(page, "applications?stage=offer");
  await expect(
    page.getByRole("heading", { name: "No applications yet" }),
  ).toBeVisible();
  await page
    .locator("#content")
    .getByRole("link", { name: "Go to Jobs" })
    .click();
  await expect(page).toHaveURL(/#jobs$/);
});

test("List only stays: Street opens as the list until the person chooses the buildings", async ({
  page,
}) => {
  await open(page);
  const view = page.getByRole("group", { name: "View" });
  await view.getByRole("button", { name: "List only" }).click();
  await expect(told(page)).toContainText("Street opens as this list");
  await page.goto("/#jobs");
  await page.getByRole("link", { name: "Street" }).first().click();
  await expect(page).toHaveURL(/#applications$/);
  await expect(table(page)).toBeVisible();
  await view.getByRole("button", { name: "Street" }).click();
  await expect(page).toHaveURL(/#today$/);
  await expect(page.getByRole("region", { name: "Your street" })).toBeVisible();
});

test("the menu of a row names the site of the ad, and leaves out an address that can be read in two ways", async ({
  page,
}) => {
  const site = "careers.a-very-long-name-of-a-company.example.test";
  const urls = [
    `https://${site}/jobs/1`,
    "https://good.example.test\\.other.example.test/",
  ];
  await page.route("**/api/v1/applications?*", async (route) => {
    const response = await route.fetch();
    const list = await response.json();
    urls.forEach((url, index) => {
      if (list.items[index]) list.items[index].job.url = url;
    });
    await route.fulfill({ response, json: list });
  });
  await open(page, "?stage=ready");
  const rows = table(page).locator("tr[data-id]");
  const menu = page.getByRole("menu");
  await openMenu(rows.nth(0));
  await expect(
    menu.getByRole("menuitem", { name: `Open the ad on ${site}` }),
  ).toHaveAttribute("href", urls[0]);
  expect(
    await menu.evaluate((box) => box.scrollWidth - box.clientWidth),
  ).toBeLessThanOrEqual(0);
  await page.keyboard.press("Escape");
  await openMenu(rows.nth(1));
  await expect(
    menu.getByRole("menuitem", { name: "Deadline and priority" }),
  ).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: /^Open/ })).toHaveCount(0);
  await page.unrouteAll({ behavior: "wait" });
});

for (const theme of ["light", "dark"])
  test(`the list has no serious accessibility finding, also with rows picked, a filter and a slip (${theme})`, async ({
    page,
  }) => {
    test.skip(
      !themes().includes(theme),
      "The dark theme runs on chromium only.",
    );
    await useTheme(page, theme);
    await open(page, "?stage=applied&deadline=none");
    expect(await findings(page)).toEqual([]);
    const row = table(page).locator("tr[data-id]").first();
    const menu = page.getByRole("menu");
    await openMenu(row);
    await expect(menu).toBeVisible();
    expect(await findings(page)).toEqual([]);
    // The check scrolls a small window, at which the menu closes.
    if (!(await menu.isVisible())) await openMenu(row);
    await page.getByRole("menuitem", { name: "Pick several" }).click();
    await expect(row.getByRole("checkbox")).toBeChecked();
    expect(await findings(page)).toEqual([]);
    await openMenu(row);
    await page.getByRole("menuitem", { name: "They answered" }).click();
    expect(await findings(page)).toEqual([]);
  });
