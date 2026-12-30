import { test, expect, type Page } from "./fixtures";
import { goTimed } from "./ads";
import { alarm, fromMenu, slip, told } from "./cv";
import { showChecks } from "./matching";
import {
  answersAgain,
  call,
  comeBack,
  connected,
  findings,
  fitsViewport,
  go,
  isPhone,
  loseAnswerOf,
  oldLine,
  settled,
  stopAnswering,
} from "./session";

// What I look for (#preferences) and How to write for me
// (#preferences/writing): sentences that are changed in their place, the
// languages someone speaks, and when chai asks again. Each test starts from
// the seeded workspace (fixtures.ts).

type Section = { section: string; version: number; items: { text: string }[] };
/** A section as it is stored. */
const section = async (page: Page, name: string): Promise<Section> =>
  (await call(page, "/preferences")).sections.find(
    (one: Section) => one.section === name,
  );
const texts = async (page: Page, name: string) =>
  (await section(page, name)).items.map((item: any) =>
    item.scope ? `${item.text} [${item.scope}]` : item.text,
  );
/** Store other sentences, as another window does. */
const store = async (page: Page, name: string, items: string[]) =>
  call(page, `/preferences/${name}`, "PUT", {
    expected_version: (await section(page, name)).version,
    items: items.map((text) => ({ text })),
  });

const line = (page: Page, list: string, text: string) =>
  page
    .getByRole("list", { name: list, exact: true })
    .getByRole("listitem")
    .filter({ hasText: text });
/** The button of a sentence, which has its keys. */
const change = (page: Page, list: string, text: string) =>
  line(page, list, text).getByRole("button", { name: /^Change/ });
const sentence = (page: Page) =>
  page.getByRole("textbox", { name: "Sentence" });
const add = (page: Page, list: string) =>
  page.getByRole("button", { name: `Add a sentence to ${list}` }).click();
/** Choose something else for a sentence that is open. */
const more = (page: Page, item: string) =>
  fromMenu(page, "More for this sentence", item);

const CLIMATE = "Synthetic: climate and energy tech";
const SECOND = "Synthetic: second line";

test("the spoken languages lead to the levels in Profile", async ({ page }) => {
  await go(page, "preferences");
  const spoken = page.getByRole("region", { name: "Languages I speak" });
  await spoken
    .getByRole("link", { name: "Write your levels in Profile" })
    .click();
  const languages = page.getByRole("region", {
    name: "Languages",
    exact: true,
  });
  await expect(languages.getByRole("heading")).toBeFocused();
  await expect(
    languages.getByRole("button", { name: "Add a language" }),
  ).toBeInViewport();
});

test("sentences are added, changed, moved and taken out", async ({ page }) => {
  await go(page, "preferences");
  await expect(sentence(page)).toHaveCount(0);
  // Enter keeps one and goes on to the next.
  await add(page, "I look for");
  await sentence(page).fill("Synthetic: climate tech");
  await sentence(page).press("Enter");
  await expect(sentence(page)).toHaveValue("");
  await sentence(page).fill(SECOND);
  await sentence(page).press("Enter");
  await expect(line(page, "I look for", SECOND)).toBeVisible();
  await sentence(page).press("Escape");
  await expect(sentence(page)).toHaveCount(0);
  await expect
    .poll(async () => (await texts(page, "looking_for")).slice(2))
    .toEqual(["Synthetic: climate tech", SECOND]);

  // Cancel leaves it as it was, "Keep it" does not.
  const climate = change(page, "I look for", "Synthetic: climate tech");
  await climate.click();
  await sentence(page).fill("Synthetic: changed then cancelled");
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(climate).toBeFocused();
  await page.keyboard.press("Enter");
  await sentence(page).fill(CLIMATE);
  await page.getByRole("button", { name: "Keep it" }).click();
  await told(page, "Changed.");
  await expect(line(page, "I look for", CLIMATE)).toBeVisible();

  // The arrows go from one to the next; with Alt they move it.
  await change(page, "I look for", CLIMATE).focus();
  await page.keyboard.press("ArrowDown");
  await expect(change(page, "I look for", SECOND)).toBeFocused();
  await page.keyboard.press("Alt+ArrowUp");
  await expect
    .poll(async () => (await texts(page, "looking_for")).slice(2))
    .toEqual([SECOND, CLIMATE]);

  // To another list, and out of it with one way back.
  await change(page, "I look for", CLIMATE).click();
  await more(page, "Move to I rule out");
  await told(page, "Moved it to I rule out.");
  expect((await texts(page, "ruled_out")).at(-1)).toBe(CLIMATE);
  expect(await texts(page, "looking_for")).not.toContain(CLIMATE);
  await change(page, "I rule out", CLIMATE).focus();
  await page.keyboard.press("Delete");
  await slip(page, "Took out").getByRole("button", { name: "Undo" }).click();
  await expect
    .poll(async () => (await texts(page, "ruled_out")).at(-1))
    .toBe(CLIMATE);
  await change(page, "I rule out", CLIMATE).click();
  await more(page, "Take it out");
  await told(page, "Took out");
  expect(await texts(page, "ruled_out")).not.toContain(CLIMATE);
});

test("a writing rule holds for CVs, for letters or for both", async ({
  page,
}) => {
  await go(page, "preferences/writing");
  await add(page, "Writing rules");
  await sentence(page).fill("Synthetic: no photo");
  await page
    .getByRole("group", { name: "It holds for" })
    .getByRole("button", { name: "CVs" })
    .click();
  await sentence(page).press("Enter");
  await expect(
    line(page, "Writing rules", "CVs: Synthetic: no photo"),
  ).toBeVisible();
  await expect
    .poll(async () => (await texts(page, "writing")).at(-1))
    .toBe("Synthetic: no photo [cv]");
});

test("a sentence is moved by dragging its handle", async ({ page }) => {
  test.skip(isPhone(page), "On a phone the menu of a sentence moves it.");
  await go(page, "preferences");
  const row = (text: string) => line(page, "I rule out", text);
  await row("Roles that need me").hover();
  const grip = (await row("Roles that need me")
    .locator(".ch-grip")
    .boundingBox())!;
  const to = (await row("Pure frontend roles").boundingBox())!;
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(grip.x + 4, to.y + to.height - 2, { steps: 6 });
  await page.mouse.up();
  await expect
    .poll(() => texts(page, "ruled_out"))
    .toEqual([
      "Pure frontend roles and agencies that hire for clients.",
      "Roles that need me on site five days a week.",
    ]);
});

test("the languages someone speaks, and the jobs that ask for others", async ({
  page,
}) => {
  await go(page, "preferences");
  const spoken = page.getByRole("region", { name: "Languages I speak" });
  const stored = async () =>
    (await call(page, "/preferences")).settings.spoken_languages;
  // The jobs are hidden on their own page; here stands how many that are.
  const report = await call(
    page,
    "/jobs?triage=new&limit=1&hide_unspoken_required=false",
  );
  const { count } = report.unspoken_required;
  const only = spoken.getByRole("checkbox", {
    name: /^Hide new jobs that need another language/,
  });
  await expect(only).not.toBeChecked();
  await expect(spoken).toContainText(
    `(would hide ${count} of ${report.total})`,
  );
  await only.check();
  await expect(spoken).toContainText(`(hides ${count} of ${report.total})`);
  await spoken.getByRole("button", { name: "Remove Italian" }).click();
  await expect.poll(stored).toEqual(["en"]);
  await spoken.getByLabel("Add a language").fill("German");
  await spoken.getByLabel("Add a language").press("Enter");
  await expect.poll(stored).toEqual(["en", "de"]);
  await expect(
    spoken.getByRole("button", { name: "Remove German" }),
  ).toBeVisible();
  // Jobs leaves them out from now on, says so, and can show them again.
  await go(page, "jobs");
  const chips = page.getByRole("group", { name: "Showing only" });
  await expect(chips).toContainText("Only languages I speak");
  await chips.getByRole("button", { name: "Clear all" }).click();
  await expect(chips).toHaveCount(0);
  await go(page, "preferences");
  await expect(only).toBeChecked();
});

test("the country someone lives in, and where it goes", async ({ page }) => {
  const checks = await showChecks(page, "nothing_waiting");
  checks.background = false;
  await go(page, "preferences");
  const lives = page.getByRole("region", { name: "Where I live" });
  const country = lives.getByLabel("Country you live in");
  await expect(country).toHaveValue("");
  await expect(lives).not.toContainText("with your background");
  const stored = async () =>
    (await call(page, "/preferences")).settings.country;
  // The home is offered, and counts only once it is pressed.
  const yes = lives.getByRole("button", { name: "Yes, Switzerland" });
  await expect(yes).toBeVisible();
  expect(await stored()).toBe("");
  await yes.click();
  await expect.poll(stored).toBe("CH");
  await expect(yes).toHaveCount(0);
  await country.selectOption("Austria");
  await expect.poll(stored).toBe("AT");
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  // Said only to somebody who allowed the background.
  checks.background = true;
  await page.reload();
  await expect(country).toHaveValue("AT");
  await expect(lives).toContainText(
    "It goes to Claude Code with your background.",
  );
});

test("the days until chai asks again, and until it offers to close", async ({
  page,
}) => {
  await go(page, "preferences");
  const { ask_again_days: ask } = (await call(page, "/preferences")).settings;
  const close = page.getByLabel("Days until closing");
  await expect(close).toHaveValue("45");
  await close.fill("400");
  await close.press("Enter");
  await expect(alarm(page)).toContainText(
    "Write a whole number of days from 1 to 365.",
  );
  // It cannot come before the day chai asks again.
  await close.fill(String(ask - 1));
  await close.press("Enter");
  await expect(alarm(page)).toContainText(
    `before chai asks you again, on day ${ask}.`,
  );
  await close.fill("30");
  await close.blur();
  await told(page, "Chai offers to close it after 30 days.");
  await page.getByLabel("Days until asking again").fill("10");
  await page.getByLabel("Days until asking again").press("Enter");
  await told(page, "Chai asks you again after 10 days.");
  expect((await call(page, "/preferences")).settings).toMatchObject({
    no_reply_days: 30,
    ask_again_days: 10,
  });
});

const FEBRUARY = "Available from February 2027.";
const MARCH = "Available from March 2027.";

test("a sentence typed while another window changed the list is kept", async ({
  page,
}) => {
  await go(page, "preferences/writing");
  await change(page, "Facts about me", FEBRUARY).click();
  await sentence(page).fill(MARCH);
  await store(page, "facts", [
    ...(await texts(page, "facts")),
    "Synthetic: added elsewhere.",
  ]);
  await sentence(page).press("Enter");
  // The list is read again, and what was typed is still in its field.
  await expect(alarm(page)).toContainText(
    "This was changed in another window.",
  );
  await expect(line(page, "Facts about me", "added elsewhere")).toBeVisible();
  await expect(sentence(page)).toHaveValue(MARCH);
  await sentence(page).press("Enter");
  await expect(line(page, "Facts about me", MARCH)).toBeVisible();
  await expect
    .poll(async () => {
      const now = await texts(page, "facts");
      return {
        march: now.includes(MARCH),
        elsewhere: now.includes("Synthetic: added elsewhere."),
        february: now.includes(FEBRUARY),
      };
    })
    .toEqual({ march: true, elsewhere: true, february: false });
});

test("a sentence that was refused is still in its field", async ({ page }) => {
  await go(page, "preferences/writing");
  await change(page, "Facts about me", FEBRUARY).click();
  await sentence(page).fill(MARCH);
  await page.route(
    "**/api/v1/preferences/facts",
    (route) => route.fulfill({ status: 422, json: {} }),
    { times: 1 },
  );
  await sentence(page).press("Enter");
  await expect(alarm(page)).toContainText("This was not kept.");
  await expect(sentence(page)).toHaveValue(MARCH);
  await sentence(page).press("Enter");
  await expect(line(page, "Facts about me", MARCH)).toBeVisible();
});

test("a sentence is kept once after a lost answer", async ({ page }) => {
  await go(page, "preferences");
  await add(page, "I look for");
  await sentence(page).fill("Synthetic: only once");
  await loseAnswerOf(page, "**/api/v1/preferences/looking_for");
  await sentence(page).press("Enter");
  await expect(alarm(page)).toContainText("Chai did not answer.");
  await expect(sentence(page)).toHaveValue("Synthetic: only once");
  await sentence(page).press("Enter");
  await expect(sentence(page)).toHaveValue("");
  expect(
    (await texts(page, "looking_for")).filter(
      (text: string) => text === "Synthetic: only once",
    ),
  ).toHaveLength(1);
});

test("words typed while a sentence is refused stay beside it", async ({
  page,
}) => {
  await go(page, "preferences");
  await add(page, "I look for");
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  await page.route(
    "**/api/v1/preferences/looking_for",
    async (route) => {
      await held;
      await route.fulfill({
        status: 422,
        json: { error: { code: "refused", message: "Synthetic refusal." } },
      });
    },
    { times: 1 },
  );
  await sentence(page).fill("Synthetic: first");
  await sentence(page).press("Enter");
  await sentence(page).pressSequentially(" and second");
  answer();
  await expect(alarm(page)).toContainText("Synthetic refusal.");
  await expect(sentence(page)).toHaveValue("Synthetic: first and second");
});

test("an empty list shows two examples; a draft waits in this browser", async ({
  page,
}) => {
  await page.goto("/");
  await store(page, "facts", []);
  await go(page, "preferences/writing");
  const about = page.getByRole("region", { name: "Facts about me" });
  await expect(about.getByText("Nothing yet. For example:")).toBeVisible();
  await expect(about.getByRole("listitem")).toHaveCount(2);
  await add(page, "Facts about me");
  const words = "Synthetic: I can start in March.";
  await sentence(page).fill(words);
  // Leaving asks nothing, and nothing is lost.
  await page.goto("/#templates");
  await page.goto("/#preferences/writing");
  await expect(sentence(page)).toHaveValue(words);
  await sentence(page).press("Enter");
  await sentence(page).press("Escape");
  await expect(line(page, "Facts about me", words)).toBeVisible();
  await expect.poll(() => texts(page, "facts")).toEqual([words]);
});

test("the page is there after Try again", async ({ page }) => {
  await page.route(
    "**/api/v1/preferences",
    (route) => route.fulfill({ status: 400, json: {} }),
    { times: 1 },
  );
  await go(page, "preferences");
  await expect(
    page.getByText("Chai could not read your sentences"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("list", { name: "I look for" })).toBeVisible();
});

test("when chai stops, the sentences say from when they are", async ({
  page,
}) => {
  await goTimed(page, "preferences");
  const list = page.getByRole("list", { name: "I look for" });
  await expect(list).toBeVisible();
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  await expect(oldLine(page)).toBeVisible();
  await expect(list).toBeVisible();
  await answersAgain(page);
});

test("what could not be read again is asked for once in half a minute, until it is read", async ({
  page,
}) => {
  await goTimed(page, "preferences");
  await expect(page.getByRole("list", { name: "I look for" })).toBeVisible();
  let asked = 0;
  let answers = false;
  await page.route("**/api/v1/preferences", (route) => {
    asked++;
    return answers
      ? route.continue()
      : route.fulfill({ status: 403, json: {} });
  });
  /** How often it is asked for in the next minute and a half. */
  async function askedInThreeRounds() {
    const before = asked;
    for (let round = 0; round < 3; round++) {
      await page.clock.fastForward(30_000);
      await settled(page);
    }
    return asked - before;
  }
  // As long as it is read well, no timer asks.
  expect(await askedInThreeRounds()).toBe(0);
  await comeBack(page);
  await expect(oldLine(page)).toBeVisible();
  expect(await askedInThreeRounds()).toBe(3);

  // Nobody looks at the page.
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "hidden",
    });
    dispatchEvent(new Event("visibilitychange"));
  });
  expect(await askedInThreeRounds()).toBe(0);
  answers = true;
  await page.evaluate(() => {
    Reflect.deleteProperty(document, "visibilityState");
  });
  expect(await askedInThreeRounds()).toBe(1);
  await expect(oldLine(page)).toHaveCount(0);
});

for (const hash of ["preferences", "preferences/writing"])
  test(`#${hash} passes axe and fits a narrow window`, async ({ page }) => {
    const long = `Synthetic ${"Donaudampfschifffahrt".repeat(6)}`;
    await page.goto("/");
    await store(page, "ruled_out", [long]);
    await store(page, "facts", [long]);
    await go(page, hash);
    const list = hash === "preferences" ? "I rule out" : "Facts about me";
    await change(page, list, long).click();
    expect(await findings(page)).toEqual([]);
    await page.setViewportSize({ width: 320, height: 640 });
    await fitsViewport(page);
    await page.getByRole("button", { name: "Cancel" }).click();
    await fitsViewport(page);
  });

test("the number checked again leaves out a first check", async ({ page }) => {
  await showChecks(page, "judging", {
    waiting: 19,
    again: { jobs: 18, now: 18, next_at: null, settling: false },
  });
  await go(page, "preferences");
  await add(page, "I look for");
  await sentence(page).fill(CLIMATE);
  await sentence(page).press("Enter");
  await change(page, "I look for", CLIMATE).click();
  await sentence(page).fill("Work on weather forecasts");
  await page.getByRole("button", { name: "Keep it" }).click();
  await told(page, "18 jobs will be checked again.");
});

test("an earlier list is plain text and only replaces the version on screen", async ({
  page,
}) => {
  await page.goto("/");
  const agent = await connected(page, "Codex on my laptop");
  const path = "/preferences/facts";
  const old = "Ask before using <b>my phone number</b>.";
  await store(page, "facts", [old, FEBRUARY]);
  const { version } = await section(page, "facts");
  await agent(path, "PUT", {
    expected_version: version,
    items: [{ text: MARCH }],
  });
  await go(page, "preferences/writing");
  const notice = page.getByText(/Codex on my laptop changed this list/);
  await notice.click();
  const earlier = page.getByRole("list", { name: "Earlier list" });
  await expect(earlier).toContainText(old);
  await expect(earlier).toContainText(FEBRUARY);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);

  const later = "I can work on Saturdays.";
  await agent(path, "PUT", {
    expected_version: version + 1,
    items: [{ text: later }],
  });
  const putBack = page.getByRole("button", { name: "Put it back" });
  await putBack.click();
  await expect(alarm(page)).toContainText(
    "This was changed in another window.",
  );
  await expect(line(page, "Facts about me", later)).toBeVisible();
  await notice.click();
  await expect(earlier).toContainText(old);
  await putBack.click();
  await expect(notice).toHaveCount(0);
  await expect(line(page, "Facts about me", old)).toBeVisible();
  await slip(page, "Put the old list back")
    .getByRole("button", { name: "Undo" })
    .click();
  await expect(line(page, "Facts about me", later)).toBeVisible();
  expect(await texts(page, "facts")).toEqual([later]);
  await expect(notice).toHaveCount(0);
});

test("putting the list back after keeping it cannot erase a later save", async ({
  page,
}) => {
  await page.goto("/");
  const agent = await connected(page, "Codex");
  const { version } = await section(page, "facts");
  await agent("/preferences/facts", "PUT", {
    expected_version: version,
    items: [],
  });
  await go(page, "preferences/writing");
  const notice = page.getByText(/Codex changed this list/);
  await notice.click();
  await page.getByRole("button", { name: "Keep current list" }).click();
  await expect(notice).toHaveCount(0);
  expect(await texts(page, "facts")).toEqual([]);
  await store(page, "facts", [MARCH]);
  await slip(page, "Kept the current list")
    .getByRole("button", { name: "Put it back" })
    .click();
  await expect(alarm(page)).toContainText(
    "This was changed in another window.",
  );
  await expect(line(page, "Facts about me", MARCH)).toBeVisible();
});

test("moving a sentence to another page keeps the earlier list there", async ({
  page,
}) => {
  await page.goto("/");
  const agent = await connected(page);
  const facts = await section(page, "facts");
  await agent("/preferences/facts", "PUT", {
    expected_version: facts.version,
    items: [],
  });
  await store(page, "looking_for", ["Part time"]);
  await go(page, "preferences");
  await change(page, "I look for", "Part time").click();
  await more(page, "Move to Facts about me");
  await told(page, "Moved it to Facts about me.");
  expect(await section(page, "facts")).toMatchObject({
    items: [{ text: "Part time" }],
    before: { items: facts.items },
  });
});

for (const key of ["Delete", "Alt+ArrowUp"])
  test(`${key} keeps the earlier list`, async ({ page }) => {
    await page.goto("/");
    const agent = await connected(page);
    await store(page, "facts", ["First"]);
    const version = (await section(page, "facts")).version;
    await agent("/preferences/facts", "PUT", {
      expected_version: version,
      items: [],
    });
    // Deleting Second now happens to recreate the earlier list.
    await agent("/preferences/facts", "PUT", {
      expected_version: version + 1,
      items: [{ text: "First" }, { text: "Second" }],
    });
    await go(page, "preferences/writing");
    await change(page, "Facts about me", "Second").press(key);
    if (key === "Delete") {
      await told(page, "Took out");
      expect(await section(page, "facts")).toHaveProperty("before");
      await slip(page, "Took out")
        .getByRole("button", { name: "Undo" })
        .click();
    }
    await expect
      .poll(() => texts(page, "facts"))
      .toEqual(key === "Delete" ? ["First", "Second"] : ["Second", "First"]);
    expect(await section(page, "facts")).toHaveProperty("before");
    await page.getByText(/Claude laptop changed this list/).click();
    await expect(page.getByRole("list", { name: "Earlier list" })).toHaveText(
      "First",
    );
  });
