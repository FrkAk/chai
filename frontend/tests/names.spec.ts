import { goTimed, hold } from "./ads";
import { expect, test, type Page } from "./fixtures";
import {
  proposal,
  proposed,
  running,
  SEARCHES,
  SENT,
  showProposals,
} from "./proposals";
import {
  allowMeanwhile,
  CHECKING,
  MEANWHILE,
  program,
  showAi,
  showChecks,
} from "./matching";
import {
  answersAgain,
  call,
  findings,
  fitsViewport,
  go,
  heading,
  isPhone,
  loseAnswerOf,
  oldLine,
  stopAnswering,
  themes,
  useTheme,
  poll,
} from "./session";

// Names of your work: titles typed or proposed by an AI become searches and a
// part of What I look for. No program runs here, its answers come from a route
// (proposals.ts); what is added goes to the real server, which collects nothing
// in the tests.

const rows = (page: Page) => page.locator(".rows > li");
const permission = (page: Page) =>
  page.getByRole("dialog", { name: /^Names of your work/ });
const press = (page: Page, name: string | RegExp) =>
  page.getByRole("button", { name }).click();
const slip = (page: Page) => page.locator(".ch-slip").last();
const titles = (page: Page) => page.getByLabel("Job titles, one per line");

/** The saved sources with one of these words. */
async function saved(page: Page, ...queries: string[]) {
  const { items } = await call(page, "/sources?limit=500");
  return (items as { config: Record<string, unknown> }[])
    .map(({ config }) => config)
    .filter(({ query }) => queries.includes(String(query)));
}

/** The tick that puts the titles into What I look for. */
const alsoThere = (page: Page) =>
  page.getByRole("checkbox", { name: /^Also put these titles/ });

/** What I look for, with its version. */
async function lookingFor(page: Page) {
  const { sections } = await call(page, "/preferences");
  const { version, items } = (
    sections as {
      section: string;
      version: number;
      items: { text: string }[];
    }[]
  ).find(({ section }) => section === "looking_for")!;
  return { version, texts: items.map(({ text }) => text) };
}

/** Come to the names of three typed titles. */
async function typeThree(page: Page, address = "sources/names") {
  await showAi(page, {});
  await go(page, address);
  await titles(page).fill("Pastry cook\nBaker\nConfectioner");
  await page.getByLabel("Country").selectOption("austria");
  await press(page, "Go on");
  await expect(rows(page)).toHaveCount(3);
}

test("links to terms keep the spacing of the other job site notes", async ({
  page,
}) => {
  await typeThree(page);
  const sites = page.getByRole("group", { name: "Job sites" });
  const link = sites.getByRole("link").first();
  await expect(link).toBeVisible();
  expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  const gaps = await link.evaluate((link) => {
    const note = link.parentElement!;
    const text = document.createRange();
    text.selectNodeContents(note.firstChild!);
    const lines = Array.from(text.getClientRects());
    return lines
      .slice(1)
      .map(
        (line, i) =>
          line.y - lines[i].y - parseFloat(getComputedStyle(note).lineHeight),
      );
  });
  expect(gaps.length).toBeGreaterThan(0);
  expect(gaps.every((gap) => Math.abs(gap) < 1)).toBe(true);
  const overlaps = await sites.evaluate((group) =>
    Array.from(group.querySelectorAll("a")).flatMap((link) => {
      const box = link.getBoundingClientRect();
      return Array.from(group.querySelectorAll("label"))
        .map((label) => label.getBoundingClientRect())
        .filter(
          (label) =>
            label.top < box.bottom &&
            label.bottom > box.top &&
            label.left < box.right &&
            label.right > box.left,
        )
        .map((label) => [box.top, box.bottom, label.top, label.bottom]);
    }),
  );
  expect(overlaps).toEqual([]);
});

test("without an AI, each typed line becomes one search", async ({ page }) => {
  await showAi(page, {});
  await go(page, "sources/names");
  await expect(page.getByRole("button", { name: /^Find names/ })).toBeHidden();
  await expect(page.getByText("Each line becomes a search")).toBeVisible();
  await titles(page).fill(" ");
  await press(page, "Go on");
  await expect(page.getByText("There is no title yet.")).toBeVisible();
  await expect(titles(page)).toBeFocused();

  await titles(page).fill("Pastry cook\nBaker\n\nbaker \nConfectioner");
  await page.getByLabel("Place", { exact: true }).fill("Graz, Austria");
  await expect(page.getByLabel("Country")).toHaveValue("austria");
  await press(page, "Go on");
  await expect(rows(page)).toHaveCount(3);
  // The list is kept while the person looks at something else.
  await page.reload();
  await expect(rows(page)).toHaveCount(3);
  await page.getByRole("checkbox", { name: "Search for Baker" }).uncheck();
  await press(page, "Add 2 searches");
  await expect(slip(page)).toContainText("Added 2 searches");
  await expect(heading(page)).toHaveText("Where jobs come from");
  await expect(page.getByRole("link", { name: "New search" })).toBeVisible();
  await expect(page.getByText("Job site searches")).toBeVisible();
  await expect(
    page.getByText(/Search job sites for each of your job titles/),
  ).toBeHidden();
  const added = await saved(page, "Pastry cook", "Baker", "Confectioner");
  expect(added.map(({ query }) => query).sort()).toEqual([
    "Confectioner",
    "Pastry cook",
  ]);
  expect(added[0]).toMatchObject({
    location: "Graz, Austria",
    country: "austria",
    providers: ["linkedin", "indeed"],
  });
  // It begins anew.
  await go(page, "sources/names");
  await expect(titles(page)).not.toHaveValue(/Baker/);
});

test("the place shown for remote work is saved with all job sites selected", async ({
  page,
}) => {
  const search = proposed("s-europe", "Farrier", "", {
    remote: true,
    place: "Europe",
  });
  await showProposals(page, proposal({ searches: [search] }));
  await go(page, "sources/names");
  await expect(rows(page).first()).toContainText("From home in Europe");
  await page.getByRole("checkbox", { name: "LinkedIn" }).check();
  await page.getByRole("checkbox", { name: "Glassdoor" }).check();
  await alsoThere(page).uncheck();
  await press(page, "Add 1 search");
  await expect(slip(page)).toContainText("Added 1 search");
  expect(await saved(page, "Farrier")).toEqual([
    expect.objectContaining({
      location: "Europe",
      country: "austria",
      providers: ["linkedin", "indeed", "glassdoor"],
    }),
  ]);
});

test("titles go into What I look for without any search", async ({ page }) => {
  await go(page, "sources");
  const before = await lookingFor(page);
  await typeThree(page);
  await expect(alsoThere(page)).toBeChecked();
  await page.getByRole("checkbox", { name: "Search for Baker" }).uncheck();
  await expect(
    page.getByRole("button", { name: "Add 2 searches and 2 titles" }),
  ).toBeEnabled();
  await page.getByRole("checkbox", { name: "LinkedIn" }).uncheck();
  await page.getByRole("checkbox", { name: "Indeed" }).uncheck();
  await expect(
    page.getByText("2 titles go into What I look for."),
  ).toBeVisible();
  // A reader hears all of it, and sees the sentence before it is written.
  await expect(page.getByRole("main").getByRole("status")).toHaveText(
    /2 titles go into What I look for\.\s*No search is added\./,
  );
  await expect(page.getByRole("main")).toContainText(
    "Chai keeps it like this: “Roles: Pastry cook; Confectioner”",
  );
  await press(page, "Add 2 titles");
  await expect(slip(page)).toContainText("Added 2 titles to What I look for.");
  await expect(slip(page)).not.toContainText("search");
  await expect(heading(page)).toHaveText("What I look for");
  // It is one change for all titles, behind what stands there.
  expect(await lookingFor(page)).toEqual({
    version: before.version + 1,
    texts: [...before.texts, "Roles: Pastry cook; Confectioner"],
  });
  expect(await saved(page, "Pastry cook", "Baker", "Confectioner")).toEqual([]);

  // What stands there is not offered again.
  await typeThree(page);
  await page.getByRole("checkbox", { name: "Search for Baker" }).uncheck();
  await expect(alsoThere(page)).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Add 2 searches", exact: true }),
  ).toBeEnabled();
});

test("without the tick, titles become searches only", async ({ page }) => {
  await go(page, "sources");
  const before = await lookingFor(page);
  await typeThree(page);
  await rows(page).first().getByLabel("Place").fill("Graz");
  await page.reload();
  await expect(alsoThere(page)).toBeChecked();
  await alsoThere(page).uncheck();
  // It stays as the person left it.
  await page.reload();
  await expect(alsoThere(page)).not.toBeChecked();
  await page.getByRole("checkbox", { name: "LinkedIn" }).uncheck();
  await page.getByRole("checkbox", { name: "Indeed" }).uncheck();
  await expect(page.getByText("Choose at least one job site.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Add 0/ })).toBeDisabled();
  await page.getByRole("checkbox", { name: "Indeed" }).check();
  await page
    .getByRole("button", { name: "Add 3 searches", exact: true })
    .click();
  await expect(slip(page)).toContainText("Added 3 searches");
  await expect(slip(page)).not.toContainText("titles");
  expect(await lookingFor(page)).toEqual(before);
});

test("when the titles are refused, no search is added either", async ({
  page,
}) => {
  await typeThree(page);
  const { version, texts } = await lookingFor(page);
  // Another window is faster.
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: version,
    items: [...texts, "Roles: Baker"].map((text) => ({ text })),
  });
  await press(page, "Add 3 searches and 3 titles");
  const trouble = page.getByRole("main").getByRole("alert");
  await expect(trouble).toContainText(
    "Nothing was added. What I look for was changed in another window.",
  );
  expect(await saved(page, "Pastry cook", "Baker", "Confectioner")).toEqual([]);

  // The answer gets lost: the titles are there, and are not put there twice.
  await loseAnswerOf(page, "**/api/v1/preferences/looking_for");
  await press(page, "Add 3 searches and 2 titles");
  await expect(trouble).toContainText("Chai did not answer.");
  await expect(alsoThere(page)).toHaveCount(0);
  expect(await saved(page, "Pastry cook", "Baker", "Confectioner")).toEqual([]);
  await press(page, "Add 3 searches");
  await expect(heading(page)).toHaveText("Where jobs come from");
  expect(
    await saved(page, "Pastry cook", "Baker", "Confectioner"),
  ).toHaveLength(3);
  expect((await lookingFor(page)).texts).toEqual([
    ...texts,
    "Roles: Baker; Pastry cook; Confectioner",
  ]);
});

test("after a lost answer chai says where the titles may be", async ({
  page,
}) => {
  const fake = await showProposals(page, proposal());
  await go(page, "sources/names");
  await page.getByRole("checkbox", { name: "LinkedIn" }).uncheck();
  await page.getByRole("checkbox", { name: "Indeed" }).uncheck();
  await loseAnswerOf(page, "**/api/v1/preferences/looking_for");
  // The titles arrive, so the names go by what stood there before.
  fake.now = proposal({ outdated: true });
  await press(page, "Add 4 titles");
  const main = page.getByRole("main");
  const trouble = main.getByRole("alert");
  await expect(trouble).toHaveText(
    "Chai did not answer. The titles may be in What I look for already. Look there before you try again.",
  );
  await expect(main).toContainText(
    "These titles are in What I look for already.",
  );
  await expect(main).not.toContainText("You changed what you look for");
  await page.reload();
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await expect(main).not.toContainText("You changed what you look for");
});

test("without What I look for the names can still be searched for", async ({
  page,
}) => {
  let answers = false;
  await page.route("**/api/v1/preferences", (route) =>
    answers ? route.continue() : route.fulfill({ status: 403, json: {} }),
  );
  await showProposals(page, proposal());
  await go(page, "sources/names");
  const main = page.getByRole("main");
  const trouble = main.getByRole("alert");
  await expect(trouble).toContainText("Could not load What I look for.");
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await expect(alsoThere(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Add 4/ })).toHaveText(
    "Add 4 searches",
  );
  // The names stay, also while it is read again.
  await rows(page).first().getByLabel("Place").fill("Leoben");
  answers = true;
  await trouble.getByRole("button", { name: "Try again" }).click();
  await expect(alsoThere(page)).toBeChecked();
  await expect(rows(page).first().getByLabel("Place")).toHaveValue("Leoben");
});

test("Back keeps what was changed in the searches, and other titles ask first", async ({
  page,
}) => {
  await showAi(page, {});
  await go(page, "sources/names");
  await titles(page).fill("Software analyst");
  await page.getByLabel("Place", { exact: true }).fill("Graz, Austria");
  await press(page, "Go on");
  const name = rows(page).first().getByLabel("Job title");
  await name.fill("Revised title");
  await press(page, "Another search");
  await rows(page).last().getByLabel("Job title").fill("Tester");
  await press(page, "Back");
  await expect(titles(page)).toHaveValue("Software analyst");
  await page.reload();
  await press(page, "Go on");
  await expect(rows(page)).toHaveCount(2);
  await expect(name).toHaveValue("Revised title");

  await press(page, "Back");
  await titles(page).fill("Baker");
  await press(page, "Go on");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "You changed the searches you had.",
  );
  await press(page, "Go back to them");
  await expect(name).toHaveValue("Revised title");
  await press(page, "Back");
  await expect(titles(page)).toHaveValue("Software analyst");
  await titles(page).fill("Baker");
  await press(page, "Go on");
  await press(page, "Begin with the new titles");
  await expect(rows(page)).toHaveCount(1);
  await expect(name).toHaveValue("Baker");
  // Nothing was changed, so nothing is asked.
  await press(page, "Back");
  await titles(page).fill("Confectioner");
  await press(page, "Go on");
  await expect(name).toHaveValue("Confectioner");
});

test("a long list of titles is kept whole", async ({ page }) => {
  await showAi(page, {});
  await go(page, "sources/names");
  const list = Array.from({ length: 150 }, (_, at) => `Synthetic title ${at}`);
  await titles(page).fill(list.join("\n"));
  await expect(titles(page)).toHaveValue(list.join("\n"));
});

test("nothing is sent before the person allows it, and nothing added before they choose", async ({
  page,
}) => {
  const fake = await showProposals(page);
  await go(page, "sources");
  await page.getByRole("link", { name: "Search job sites" }).click();
  await press(page, "Find names of my work");
  const sheet = permission(page);
  await expect(sheet).toContainText("May chai send this to Anthropic?");
  await expect(sheet).toContainText("reader@example.org, Max plan");
  await expect(sheet).toContainText("unchanged lines from imports without AI");
  await expect(sheet).toContainText(
    "Facts a model wrote that you haven’t checked",
  );
  await sheet.getByText("Show the text chai sends").click();
  await expect(
    sheet.getByRole("group", { name: "The text chai sends" }),
  ).toHaveText(SENT);
  expect(fake.asked).toEqual([]);
  await press(page, "Not now");
  await press(page, "Find names of my work");
  await press(page, "Allow and ask once");
  await expect(page.getByText("is looking for names")).toBeVisible();
  expect(fake.asked).toEqual([
    {
      provider: "claude",
      account: "reader@example.org",
      login_version: "b".repeat(64),
      model: "opus",
      effort: "medium",
      allow_once: true,
      digest: "d-1",
    },
  ]);

  // It goes on without the page.
  await go(page, "sources");
  await page.getByRole("link", { name: "See how far it is" }).click();
  fake.now = proposal();
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await expect(rows(page).first()).toContainText(
    "you ran the payroll for 60 people.",
  );
  await expect(rows(page).nth(2)).toContainText("From home");
  await expect(rows(page).nth(3).getByLabel("Country")).toHaveValue("germany");
  expect(await saved(page, ...SEARCHES.map(({ query }) => query))).toEqual([]);

  // Every word and place can be changed, and one can be added.
  await rows(page).first().getByLabel("Job title").fill("Payroll assistant");
  await page.getByRole("checkbox", { name: "Search for Finance" }).uncheck();
  await press(page, "Another search");
  await expect(rows(page).last().getByLabel("Job title")).toBeFocused();
  await rows(page).last().getByLabel("Job title").fill("Tax clerk");
  await press(page, "Add 4 searches");
  await expect(slip(page)).toContainText("Added 4 searches");
  await expect(slip(page)).toContainText("Added 4 titles to What I look for.");
  expect((await lookingFor(page)).texts.at(-1)).toBe(
    "Roles: Payroll assistant; Accounts payable clerk; Buchhalterin; Tax clerk",
  );
  expect(fake.now.state).toBe("closed");
  expect(
    await saved(page, "Payroll assistant", "Buchhalterin", "Tax clerk"),
  ).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ query: "Payroll assistant", location: "Graz" }),
      expect.objectContaining({ query: "Buchhalterin", is_remote: true }),
      expect.objectContaining({ query: "Tax clerk", location: "Graz" }),
    ]),
  );
  expect(await saved(page, "Payroll clerk", "Finance assistant")).toEqual([]);
});

test("the header says it within seconds when the AI looks for names", async ({
  page,
}) => {
  const fake = await showProposals(page);
  const checks = await showChecks(page, "judging", CHECKING);
  await page.clock.install();
  await go(page, "sources/names");
  const now = page.getByRole("banner").getByRole("button", { name: /^Claude/ });
  await expect(now).toHaveAccessibleName(
    "Claude is checking new jobs. 12 are waiting",
  );
  await press(page, "Find names of my work");
  /** The next answer about the AI. */
  const read = () => page.waitForResponse("**/api/v1/matching");
  let answer = read();
  await press(page, "Allow and ask once");
  await answer;
  expect(fake.asked).toHaveLength(1);
  // The AI begins once chai has looked at its sign-in, here after 6 seconds.
  answer = read();
  await page.clock.fastForward(6_000);
  await answer;
  await expect(now).toHaveAccessibleName(
    "Claude is checking new jobs. 12 are waiting",
  );
  checks.runs = [{ purpose: "propose_searches", program: "claude" }];
  await page.clock.fastForward(2_000);
  await expect(now).toHaveAccessibleName(
    "Claude is finding names for searches",
  );
  checks.runs = CHECKING.runs!;
  await page.clock.fastForward(5_000);
  await expect(now).toHaveAccessibleName(
    "Claude is checking new jobs. 12 are waiting",
  );
});

test("the AI that checks jobs is asked for names, else the person picks one", async ({
  page,
}) => {
  await showProposals(page);
  const shown = await showAi(page);
  const work = "work@example.org";
  shown.codex = program("signed_in", { account: work });
  const checks = await showChecks(page, "judging", { harness: "codex" });
  await go(page, "sources/names");
  await press(page, "Find names of my work");
  const sheet = permission(page);
  await expect(sheet).toContainText("May chai send this to OpenAI?");
  // The yes to the checks was for one account, and this is another one.
  const other = sheet.getByText("Your job checks use another account:");
  await expect(other).toContainText("reader@example.org.");
  await expect(sheet).toContainText("It uses Sol with medium effort.");
  expect(await findings(page)).toEqual([]);
  checks.account = work;
  await page.reload();
  await press(page, "Find names of my work");
  await expect(sheet).toContainText("May chai send this to OpenAI?");
  await expect(other).toHaveCount(0);

  await showChecks(page, "off");
  await page.reload();
  await press(page, "Find names of my work");
  await expect(sheet).toContainText("Which AI may chai ask?");
  const allow = sheet.getByRole("button", { name: "Allow and ask once" });
  await expect(allow).toHaveCount(0);
  await expect(
    sheet.getByRole("radio", { name: `Codex, by OpenAI Signed in as ${work}` }),
  ).not.toBeChecked();
  await sheet
    .getByRole("radio", { name: /^Claude Code.* as reader@example\.org/ })
    .click();
  await expect(sheet).toContainText("May chai send this to Anthropic?");
  await expect(allow).toBeVisible();
});

test("a model chosen after the question was read has to be allowed anew", async ({
  page,
}) => {
  const fake = await showProposals(page);
  await go(page, "sources/names");
  await press(page, "Find names of my work");
  const sheet = permission(page);
  await expect(sheet).toContainText("It uses Opus with medium effort");
  await call(page, "/preparation", "PATCH", {
    provider: "claude",
    model: "opus",
    effort: "high",
  });
  fake.refuse = ["choice_changed"];
  await press(page, "Allow and ask once");
  await expect(sheet).toContainText(
    "Your choice for Claude Code has changed. It uses Opus with high effort now.",
  );
  await expect(
    sheet.getByRole("button", { name: "Allow and ask once" }),
  ).toHaveCount(0);
  expect(fake.asked).toMatchObject([{ model: "opus", effort: "medium" }]);
  await press(page, "Look again");
  await expect(sheet).toContainText("It uses Opus with high effort. Change");
  await press(page, "Allow and ask once");
  await expect(page.getByText("is looking for names")).toBeVisible();
  expect(fake.asked[1]).toMatchObject({ model: "opus", effort: "high" });
});

test("an AI that is signed out can be picked, and is asked once it is ready", async ({
  page,
}) => {
  await showProposals(page);
  const shown = await showAi(page, {
    claude: program("signed_out"),
    codex: program(),
  });
  await showChecks(page, "judging");
  await go(page, "sources/names");
  await press(page, "Find names of my work");
  const sheet = permission(page);
  const [claude, codex] = [/^Claude Code/, /^Codex/].map((name) =>
    sheet.getByRole("radio", { name }),
  );
  await expect(claude).toBeChecked();
  await expect(sheet).toContainText("Claude Code is signed out.");
  await codex.click();
  await expect(sheet).toContainText("May chai send this to OpenAI?");
  await claude.click();
  await expect(claude).toBeFocused();
  await expect(claude).toBeChecked();
  await expect(sheet).toContainText("Claude Code is signed out.");
  shown.claude = program("signed_in", { account: "work@example.org" });
  await sheet.getByRole("button", { name: "Look again" }).click();
  await expect(sheet).toContainText("May chai send this to Anthropic?");
  await expect(sheet).toContainText("signed in as work@example.org");
});

test("a question is about who is signed in now, not about an answer from before", async ({
  page,
}) => {
  await page.clock.install();
  await showProposals(page);
  const shown = await showAi(page, { codex: program() });
  await go(page, "sources/names");
  await expect(
    page.getByRole("button", { name: "Find names of my work" }),
  ).toBeVisible();
  let answer = () => {};
  const looked = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/api\/v1\/ai(\?|$)/, async (route) => {
    await looked;
    await route.fallback();
  });
  shown.codex = program("signed_in", { account: "work@example.org" });
  await poll(page);
  await press(page, "Find names of my work");
  const sheet = permission(page);
  await expect(sheet).toContainText("Getting it ready");
  answer();
  await expect(sheet).toContainText("signed in as work@example.org");
  await expect(sheet).toContainText("May chai send this to OpenAI?");
});

test("a long address of an account stays inside a narrow phone", async ({
  page,
}) => {
  await showProposals(page);
  const account = `${"long".repeat(12)}@example.org`;
  expect(account).toHaveLength(60);
  const long = program("signed_in", { account });
  await showAi(page, { claude: long, codex: long });
  await showChecks(page, "judging", {
    harness: "codex",
    account: `x${account.slice(1)}`,
  });
  await page.setViewportSize({ width: 320, height: 800 });
  await go(page, "sources/names");
  await press(page, "Find names of my work");
  const sheet = permission(page);
  await expect(sheet).toContainText("Your job checks use another account:");
  await fitsViewport(page);
  // Nothing runs out of the sheet either, where it would be cut.
  expect(
    await sheet.evaluate((at) =>
      [...at.querySelectorAll("*")]
        .filter((part) => part.getBoundingClientRect().right > innerWidth)
        .map((part) => part.textContent),
    ),
  ).toEqual([]);
});

for (const way of MEANWHILE)
  test(`only what was read is allowed for names when ${way.what}`, async ({
    page,
  }) => {
    const fake = await showProposals(page);
    await allowMeanwhile(
      page,
      way,
      async () => {
        await go(page, "sources/names");
        await press(page, "Find names of my work");
        return permission(page);
      },
      "Allow and ask once",
      () => fake.asked,
    );
  });

test("a search that was not added says why, and none is added twice", async ({
  page,
}) => {
  const fake = await showProposals(
    page,
    proposal({ searches: SEARCHES.slice(0, 3) }),
  );
  const sent: { query: string; key: string }[] = [];
  let trouble = "refused";
  await page.route("**/api/v1/sources/batch", async (route) => {
    const [item] = route.request().postDataJSON().items;
    sent.push({ query: item.config.query, key: item.idempotency_key });
    fake.now = proposal({ searches: SEARCHES.slice(0, 3), outdated: true });
    if (item.config.query !== "Accounts payable clerk" || !trouble)
      return route.continue();
    if (trouble === "refused")
      return route.fulfill({
        json: {
          items: [
            {
              index: 0,
              ok: false,
              error: { code: "invalid", message: "This place is not known." },
            },
          ],
        },
      });
    // chai adds it, and only its answer gets lost.
    if (trouble === "lost") await route.fetch();
    return route.abort();
  });
  await go(page, "sources/names");
  const add = page.getByRole("button", { name: /^Add \d/ });
  await add.dblclick();
  await expect(
    page.getByText("Not added. This place is not known."),
  ).toBeVisible();
  await expect(rows(page).first()).toContainText("Added.");
  await expect(add).toHaveText("Add 1 search");
  await expect(slip(page)).toContainText("Added 3 titles to What I look for.");
  // That change does not make the names old.
  await expect(page.getByText("You changed what you look for")).toBeHidden();
  expect(sent.map(({ query }) => query)).toEqual([
    "Payroll clerk",
    "Accounts payable clerk",
    "Buchhalterin",
  ]);
  trouble = "away";
  await add.click();
  await expect(page.getByText("Not added. Chai did not answer.")).toBeVisible();
  trouble = "lost";
  await add.click();
  await expect(rows(page).nth(1)).toContainText("Chai already looks for this.");
  await expect(add).toBeDisabled();
  expect(await saved(page, ...SEARCHES.map(({ query }) => query))).toHaveLength(
    3,
  );
  // Each try has said that it is the same search.
  expect(new Set(sent.slice(3).map(({ key }) => key))).toEqual(
    new Set([sent[1].key]),
  );
  await press(page, "Leave the rest");
  await expect(slip(page)).toContainText("No other search was added.");
});

test("asking again right after a stop waits until the program has ended", async ({
  page,
}) => {
  const fake = await showProposals(page, running());
  await go(page, "sources/names");
  await press(page, "Stop");
  await expect(page.getByText("You stopped it.")).toBeVisible();
  await expect(page.getByText("No search was added.")).toBeVisible();
  fake.refuse = ["busy", "busy"];
  await press(page, "Ask again");
  await press(page, "Allow and ask once");
  await expect(page.getByText("is looking for names")).toBeVisible();
  expect(fake.asked).toHaveLength(3);
});

test("Ask again checks the sign-in after the search for names lost its account", async ({
  page,
}) => {
  await showProposals(
    page,
    proposal({ state: "failed", code: "account_changed" }),
  );
  await page.route(/\/api\/v1\/ai\?refresh=true$/, (route) =>
    route.fulfill({
      json: {
        claude: program("signed_in", { account: "new@example.org" }),
        codex: program("not_installed"),
        antigravity: program("not_installed"),
      },
    }),
  );
  await go(page, "sources/names");
  await press(page, "Ask again");
  await expect(permission(page)).toContainText("new@example.org");
});

test("a changed text is shown again before it is sent", async ({ page }) => {
  const fake = await showProposals(page);
  await go(page, "sources/names");
  await press(page, "Find names of my work");
  await expect(permission(page)).toContainText("May chai send this");
  fake.refuse = ["changed"];
  fake.preview = { ...fake.preview, digest: "d-2" };
  await press(page, "Allow and ask once");
  await expect(permission(page)).toContainText("Your text changed.");
  await press(page, "Allow and ask once");
  await expect(page.getByText("is looking for names")).toBeVisible();
  expect(fake.asked.map(({ digest }) => digest)).toEqual(["d-1", "d-2"]);
});

test("an empty proposal leaves both ways open", async ({ page }) => {
  await showProposals(page, proposal({ state: "failed", code: "no_searches" }));
  await go(page, "sources/names");
  await expect(
    page.getByText("Claude Code proposed no searches."),
  ).toBeVisible();
  await expect(titles(page)).toBeVisible();
  await press(page, "Ask again");
  await expect(permission(page)).toBeVisible();
});

test("what an AI cannot do is said, with the next step", async ({ page }) => {
  const fake = await showProposals(
    page,
    proposal({ state: "failed", code: "signed_out" }),
  );
  await go(page, "sources/names");
  await expect(page.getByText("Claude Code is signed out.")).toBeVisible();
  // Typing them works all the same.
  await expect(titles(page)).toBeVisible();
  fake.preview = { ...fake.preview, blocked: "search_not_described" };
  await press(page, "Ask again");
  await permission(page).getByRole("link", { name: "Say what I look" }).click();
  await expect(heading(page)).toHaveText("What I look for");

  // Wishes that changed since: the names stay, and say so.
  fake.now = proposal({ outdated: true });
  await go(page, "sources/names");
  await expect(page.getByText("You changed what you look for")).toBeVisible();
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await press(page, "None of these");
  await expect(slip(page)).toContainText("No search was added.");
  await expect(titles(page)).toBeVisible();
});

test("a search that is there already is not offered again", async ({
  page,
}) => {
  await go(page, "sources");
  for (const [query, enabled] of [
    ["Payroll clerk", true],
    ["Accounts payable clerk", false],
  ])
    await call(page, "/sources", "POST", {
      name: `${query}, Graz`,
      kind: "sites",
      enabled,
      config: {
        query,
        location: "Graz",
        country: "austria",
        providers: ["indeed"],
      },
    });
  await showProposals(page, proposal());
  await page.goto("about:blank");
  await go(page, "sources/names");
  await expect(rows(page).first()).toContainText(
    "Chai already looks for this.",
  );
  await expect(rows(page).nth(1)).toContainText("but it is paused.");
  await expect(rows(page).first().getByRole("checkbox")).toBeDisabled();
  // Its title can still go into What I look for, that of the paused one stays out.
  await expect(page.getByRole("main")).toContainText(
    "“Roles: Payroll clerk; Buchhalterin; Finance assistant”",
  );
  await expect(
    page.getByRole("button", { name: "Add 2 searches and 3 titles" }),
  ).toBeEnabled();
  // Another place makes it another search.
  await rows(page).first().getByLabel("Place").fill("Leoben");
  await expect(rows(page).first().getByRole("checkbox")).toBeEnabled();
  await rows(page).nth(1).getByRole("link", { name: "Turn it on" }).click();
  await expect(heading(page)).toHaveText("Where jobs come from");
});

test("without the list of sources chai says that it cannot tell what is there already", async ({
  page,
}) => {
  await showProposals(page, proposal());
  const answer = hold();
  let answers = false;
  await page.route(/\/api\/v1\/sources\?/, async (route) => {
    if (answers) return route.continue();
    await answer.held;
    return route.fulfill({ status: 403, json: {} });
  });
  await go(page, "sources/names");
  await expect(page.getByText("Opening the page")).toBeVisible();
  await expect(rows(page)).toHaveCount(0);
  answer.release();
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  const unsure = page.getByRole("alert").filter({
    hasText:
      "Could not load your sources. Chai cannot tell which of these searches you have already.",
  });
  await expect(unsure).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  // What is typed meanwhile stays, also while it is tried again.
  await rows(page).first().getByLabel("Place").fill("Leoben");
  answers = true;
  await unsure.getByRole("button", { name: "Try again" }).click();
  await expect(unsure).toHaveCount(0);
  await expect(rows(page).first().getByLabel("Place")).toHaveValue("Leoben");
});

test("when chai stops, the names say from when they are", async ({ page }) => {
  await goTimed(page, "today");
  await showProposals(page, proposal());
  await go(page, "sources/names");
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await expect(oldLine(page)).toHaveCount(0);
  await stopAnswering(page);
  await expect(oldLine(page)).toBeVisible();
  await expect(rows(page)).toHaveCount(SEARCHES.length);
  await answersAgain(page);
});

test("the first steps lead here with the titles, and on to the next step", async ({
  page,
}) => {
  await showAi(page, {});
  await go(page, "setup?step=about&ask=work");
  await page
    .getByLabel("In your own words")
    .fill("Bookkeeper, payroll clerk or accountant");
  await press(page, "Go on");
  await expect(heading(page)).toHaveText("Where do you want to work?");
  await page.getByLabel("In your own words").fill("Graz, Austria");
  await press(page, "Go on");
  await expect
    .poll(async () => (await lookingFor(page)).texts)
    .toContain("Where: Graz, Austria");
  await go(page, "setup?step=jobs");
  for (const [at, title] of [
    "Bookkeeper",
    "Payroll clerk",
    "Accountant",
  ].entries()) {
    const row = rows(page).nth(at);
    await expect(row.getByLabel("Job title", { exact: true })).toHaveValue(
      title,
    );
    await expect(row.getByLabel("Place", { exact: true })).toHaveValue(
      "Graz, Austria",
    );
    await expect(row.getByLabel("Country")).toHaveValue("austria");
  }
  await expect(page.getByRole("checkbox", { name: "Indeed" })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "LinkedIn" })).toBeChecked();
  await expect(page.getByRole("group", { name: "Job sites" })).toContainText(
    "LinkedIn may refuse searches for a while.",
  );
  for (const title of ["Senior data engineer", "Software engineer"]) {
    await page.getByRole("checkbox", { name: "Search for " + title }).uncheck();
  }
  await fitsViewport(page);
  await press(page, "Add 3 searches");
  await expect(heading(page)).toHaveText("Your street is open");
  expect(
    (await saved(page, "Bookkeeper", "Payroll clerk", "Accountant")).map(
      (row) => row.providers,
    ),
  ).toEqual(Array(3).fill(["linkedin", "indeed"]));
});

for (const [form, address, label] of [
  ["the names of your work", "sources/names", "Place"],
  ["a new search", "sources/add?from=setup&kind=search", "Place"],
  ["the first steps", "setup?step=about&ask=place", "In your own words"],
])
  test(`${form} begins with the place of now, also when chai answers late`, async ({
    page,
  }) => {
    await showAi(page, {});
    await goTimed(page, address);
    const place = page.getByLabel(label, { exact: true });
    await expect(place).toHaveValue("");
    await go(page, "more");
    // Another window changes what this one has read.
    await call(page, "/preferences/looking_for", "PUT", {
      expected_version: (await lookingFor(page)).version,
      items: [{ text: "Roles: Baker" }, { text: "Where: Graz, Austria" }],
    });
    const answer = hold();
    await page.route("**/api/v1/preferences", async (route) => {
      await answer.held;
      await route.continue();
    });
    await poll(page);
    const asked = page.waitForRequest("**/api/v1/preferences");
    await go(page, address);
    await asked;
    answer.release();
    await expect(place).toHaveValue("Graz, Austria");
    // A later answer leaves the form, its words and the keyboard where they are.
    await place.fill("Leoben");
    const again = page.waitForResponse("**/api/v1/preferences");
    await poll(page);
    await page.evaluate(() => dispatchEvent(new Event("visibilitychange")));
    await again;
    await expect(place).toHaveValue("Leoben");
    await expect(place).toBeFocused();
  });

test("in the first steps, titles without a search lead back to where chai looks", async ({
  page,
}) => {
  await typeThree(page, "sources/names?from=setup");
  await page.getByRole("checkbox", { name: "LinkedIn" }).uncheck();
  await page.getByRole("checkbox", { name: "Indeed" }).uncheck();
  await press(page, "Add 3 titles");
  await expect(heading(page)).toHaveText("Where should chai look?");
  await expect(slip(page)).toContainText("Added 3 titles to What I look for.");
});

const long = "Accountant-for-international-payroll-".repeat(6);
for (const theme of ["light", "dark"] as const)
  test.describe(`saved ${theme} theme`, () => {
    test.beforeEach(async ({ page }) => {
      test.skip(
        !themes().includes(theme),
        "The dark theme runs on chromium only.",
      );
      await page.emulateMedia({
        colorScheme: theme === "light" ? "dark" : "light",
      });
      await useTheme(page, theme);
    });
    for (const [state, now, words] of [
      ["before asking", null, "Or type them yourself"],
      ["while a search is running", running(), "is looking for names"],
      [
        "after a search times out",
        proposal({ state: "failed", code: "timeout" }),
        "Ask again",
      ],
      [
        "with old suggestions and long names",
        proposal({
          outdated: true,
          searches: [proposed("s-9", long, long), ...SEARCHES],
        }),
        "Which of these",
      ],
    ] as const)
      test(`Names of your work fits and can be read ${state}`, async ({
        page,
      }) => {
        await showProposals(page, now);
        await go(page, "sources/names");
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect(page.getByText(words).first()).toBeVisible();
        expect(await findings(page)).toEqual([]);
        await fitsViewport(page);
      });

    test("the permission to search for names can be read with the text open", async ({
      page,
    }) => {
      await showProposals(page);
      await go(page, "sources/names");
      await press(page, "Find names of my work");
      await permission(page).getByText("Show the text chai sends").click();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await findings(page)).toEqual([]);
    });
  });

test("a picked city alone supplies the site and each title can have its own distance", async ({
  page,
}) => {
  await showAi(page, {});
  await go(page, "sources");
  const { settings } = await call(page, "/preferences");
  await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    city: { id: 2867714, km: 24 },
  });
  await page.goto("about:blank");
  await go(page, "sources/names?from=setup");
  await expect(page.getByLabel("Place", { exact: true })).toHaveValue("Munich");
  await expect(page.getByLabel("Country")).toHaveValue("germany");
  await titles(page).fill("Roofer\nCarpenter");
  await press(page, "Go on");
  await rows(page)
    .first()
    .getByRole("button", { name: "Change distance" })
    .click();
  const dialog = page.getByRole("dialog", { name: "Choose a city" });
  await dialog.getByLabel("Within (km)").fill("7");
  await dialog.getByRole("button", { name: "Use this city" }).click();
  await expect(rows(page).first()).toContainText("Within 7 km of Munich");
  await expect(rows(page).last()).toContainText("Within 24 km of Munich");
  await page.getByLabel("Arbeitsagentur", { exact: true }).check();
  await alsoThere(page).uncheck();
  await press(page, "Add 2 searches");
  await expect(slip(page)).toContainText("Added 2 searches");
  const searches = await saved(page, "Roofer", "Carpenter");
  expect(
    Object.fromEntries(
      searches.map(({ query, radius_km }) => [String(query), radius_km]),
    ),
  ).toEqual({ Roofer: 7, Carpenter: 24 });
  for (const item of searches)
    expect(item.filters).toMatchObject({
      circles: [{ id: 2867714, km: item.radius_km }],
    });
});

test("First steps offers both Turkish job sites for a city in Türkiye", async ({
  page,
}) => {
  await showAi(page, {});
  await go(page, "sources/names?from=setup");
  await titles(page).fill("Teknisyen");
  await page.getByLabel("Place", { exact: true }).fill("İzmir");
  await page.getByLabel("Country").selectOption("türkiye");
  await press(page, "Go on");
  for (const name of ["Eleman.net", "Kariyer.net"]) {
    const site = page.getByRole("checkbox", { name });
    await expect(site).not.toBeChecked();
    const card = site.locator("../..");
    await expect(
      card.getByText(/The site may limit or block these checks/),
    ).toBeVisible();
    await site.check();
    await expect(
      page.getByRole("status").filter({ hasText: name }),
    ).toBeVisible();
  }
  await rows(page).first().getByLabel("Country").selectOption("austria");
  for (const name of ["Eleman.net", "Kariyer.net"]) {
    await expect(page.getByRole("checkbox", { name })).toBeHidden();
    await expect(
      page.getByRole("status").filter({ hasText: name }),
    ).toBeHidden();
  }
});

test("the first steps show proposals and profile titles without adding a skipped search", async ({
  page,
}) => {
  await showProposals(page, proposal());
  await page.route(/\/api\/v1\/career\/entries\?/, (route) =>
    route.fulfill({
      json: {
        total: 1,
        items: [
          {
            kind: "experience",
            visibility: "visible",
            title: "Bookkeeper",
            position: 1,
          },
        ],
      },
    }),
  );
  await go(page, "setup?step=jobs");
  await expect(
    page.getByRole("checkbox", { name: "Search for Bookkeeper" }),
  ).toBeChecked();
  const proposed = page.getByRole("checkbox", {
    name: "Search for Payroll clerk",
  });
  await expect(proposed).toBeChecked();
  await proposed.press("Space");
  await expect(proposed).not.toBeChecked();
  await page
    .getByLabel("Job title", { exact: true })
    .first()
    .fill("Accounts assistant");
  await press(page, "Skip");
  await expect(heading(page)).toHaveText("Your street is open");
  expect(
    await saved(page, "Payroll clerk", "Accounts assistant", "Bookkeeper"),
  ).toEqual([]);
});

/** Open Where to look with only these wishes and no titles from the profile. */
async function openWishes(
  page: Page,
  texts = ["Roles: Payroll clerk", "Where: Graz, Austria"],
) {
  await page.route(/\/api\/v1\/career\/entries\?/, (route) =>
    route.fulfill({ json: { total: 0, items: [] } }),
  );
  await go(page, "today");
  await call(page, "/preferences/looking_for", "PUT", {
    expected_version: (await lookingFor(page)).version,
    items: texts.map((text) => ({ text })),
  });
  await go(page, "setup?step=jobs");
}

test("the first steps offer and save the same wish and proposal once", async ({
  page,
}) => {
  await showProposals(page, proposal({ searches: [SEARCHES[0]] }));
  await openWishes(page);
  await expect(rows(page)).toHaveCount(1);
  await press(page, "Add 1 search");
  await expect(heading(page)).toHaveText("Your street is open");
  expect(await saved(page, "Payroll clerk")).toHaveLength(1);
});

test("Go on tomorrow keeps the first search and its sites after a reload", async ({
  page,
}) => {
  await openWishes(page);
  const title = page.getByLabel("Job title", { exact: true });
  const indeed = page.getByRole("checkbox", { name: "Indeed" });
  const linkedin = page.getByRole("checkbox", { name: "LinkedIn" });
  await expect(title).toHaveValue("Payroll clerk");
  await title.fill("Bookkeeper");
  await indeed.uncheck();
  await linkedin.uncheck();
  await page.getByRole("link", { name: "Go on tomorrow" }).click();
  await expect(heading(page)).toHaveText("Street");
  await go(page, "setup?step=jobs");
  await expect(title).toHaveValue("Bookkeeper");
  await page.reload();
  await expect(title).toHaveValue("Bookkeeper");
  await expect(indeed).not.toBeChecked();
  await expect(linkedin).not.toBeChecked();
  // An unrelated setting changes while the draft is open.
  const { settings } = await call(page, "/preferences");
  const changed = await call(page, "/settings", "PATCH", {
    expected_version: settings.version,
    no_reply_days: settings.no_reply_days + 1,
  });
  await page.reload();
  await expect(title).toHaveValue("Bookkeeper");
  await call(page, "/settings", "PATCH", {
    expected_version: changed.version,
    city: { id: 2867714, km: 24 },
  });
  await page.reload();
  await expect(title).toHaveValue("Payroll clerk");
  await expect(rows(page)).toContainText(["Within 24 km of Munich"]);
  expect(await saved(page, "Payroll clerk", "Bookkeeper")).toEqual([]);
});

test("no job titles means one empty field even with a sentence in the wishes", async ({
  page,
}) => {
  await openWishes(page, ["I would like to work near the water."]);
  await expect(page.getByLabel("Job title", { exact: true })).toHaveValue("");
});
