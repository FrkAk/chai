import { readFileSync } from "node:fs";
import { test, expect, type Page } from "./fixtures";
import { goTimed, job } from "./ads";
import { showKeys } from "./keys";
import {
  antigravity,
  allowChecks,
  agreed,
  HELD,
  program,
  readWhatGoes,
  showAi,
  showChecks,
  showPlan,
  showUsage,
  whatGoes,
} from "./matching";
import {
  answersAgain,
  call,
  comeBack,
  connected,
  drawLate,
  findings,
  fitsViewport,
  go,
  isPhone,
  judge,
  loseAnswerOf,
  oldLine,
  settled,
  stopAnswering,
  themes,
  useTheme,
  poll,
} from "./session";

// The settings: AI, your data, password and look, job sites and version,
// and for programs. Each test starts from the seeded workspace (fixtures.ts).

const unique = (name: string) =>
  `${name} ${test.info().project.name} ${Date.now()}`;
const slip = (page: Page) => page.locator(".ch-slip");
const body = (page: Page) => page.getByRole("main");

test("the pages: beside each other on a wide screen, in a list on a phone", async ({
  page,
}) => {
  await go(page, "settings");
  const names = [
    "AI",
    "Your data",
    "Password and look",
    "Job sites and version",
    "Connections",
  ];
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toHaveText("AI");
  const nav = page.getByRole("navigation", { name: "Settings", exact: true });
  const list = page.getByRole("combobox", { name: "Settings" });
  if (isPhone(page)) {
    await expect(nav).toBeHidden();
    await expect(list.getByRole("option")).toHaveText(names);
    await list.selectOption("Your data");
  } else {
    await expect(list).toBeHidden();
    await expect(nav.locator(".ch-rows, :scope > div")).toHaveText(names);
    await expect(nav.locator("[aria-current=page]")).toHaveText("AI");
    await nav.getByRole("link", { name: "Your data" }).press("Enter");
    // The link is gone, so reading goes on in the page.
    await expect(body(page)).toBeFocused();
  }
  await expect(page).toHaveURL(/#settings\?section=data$/);
  await expect(heading).toHaveText("Your data");
  await expect(page).toHaveTitle("Your data · Chai");
  // Settings has no skill text and no program status.
  for (const id of ["account", "agents", "preparation", "data", "advanced"]) {
    await go(page, `settings?section=${id}`);
    await settled(page);
    await expect(body(page)).not.toContainText("SKILL.md");
    await fitsViewport(page);
  }
});

test("Password and look: the choices of this browser, first steps, sign out", async ({
  page,
}) => {
  await go(page, "settings?section=account");
  const look = page.getByRole("group", { name: "Light or dark" });
  await look.getByRole("button", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await look.getByRole("button", { name: "Light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  const still = page
    .getByRole("group", { name: "Moving pictures" })
    .getByRole("button", { name: "Still" });
  await still.click();
  const dawn = page
    .getByRole("group", { name: "Street light" })
    .getByRole("button", { name: "Dawn" });
  await dawn.click();
  // By the keyboard, and back.
  const who = page.getByRole("radiogroup", { name: "Who walks your street?" });
  await who.getByRole("radio").first().focus();
  await page.keyboard.press("ArrowRight");
  const short = who.getByRole("radio", { name: /^Short black hair/ });
  await expect(short).toBeChecked();
  await page.getByRole("button", { name: "Back to the red hat" }).click();
  await expect(who.getByRole("radio").first()).toBeFocused();
  await expect(who.getByRole("radio", { checked: true })).toHaveCount(0);
  await short.check();
  await page.reload();
  await expect(short).toBeChecked();
  await expect(still).toHaveAttribute("aria-pressed", "true");
  await expect(dawn).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: "Open it" })).toHaveAttribute(
    "href",
    "#setup",
  );
  await expect(
    body(page).getByRole("button", { name: "Sign out" }),
  ).toBeVisible();
});

test("Password: checked before it is sent, then every browser signs in again", async ({
  page,
}) => {
  const sent: unknown[] = [];
  // A real change signs out every browser, the shared session of these tests
  // too: the route answers as the server does.
  await page.route("**/api/v1/auth/password", (route) => {
    sent.push(route.request().postDataJSON());
    return sent.length === 1
      ? route.fulfill({
          status: 422,
          json: {
            error: { code: "password", message: "That is not your password." },
          },
        })
      : route.fulfill({
          json: {
            updated: true,
            sign_in_required: true,
            api_tokens_preserved: true,
          },
        });
  });
  await go(page, "settings?section=account");
  await page.getByRole("button", { name: "Change it" }).click();
  const sheet = page.getByRole("dialog", { name: "Change password" });
  const change = sheet.getByRole("button", { name: "Change it" });
  const now = sheet.getByLabel("Your password now");
  await expect(now).toBeFocused();
  await change.click();
  await expect(sheet).toContainText("This is missing.");
  await now.fill("synthetic-old-password");
  await sheet.getByRole("button", { name: "Show password" }).first().click();
  await expect(now).toHaveAttribute("type", "text");
  const next = sheet.getByLabel("New password");
  await next.fill("short");
  await expect(sheet).toContainText("Too short. At least 10 letters");
  await next.fill("synthetic-new-password");
  const again = sheet.getByLabel("The new one again");
  await again.fill("synthetic-other");
  await change.click();
  await expect(sheet).toContainText("This is not the same.");
  await expect(now).toHaveAttribute("type", "password");
  expect(sent).toEqual([]);
  await again.fill("synthetic-new-password");
  await change.click();
  await expect(sheet.getByRole("alert")).toContainText(
    "Your password is not changed.",
  );
  await expect(now).toHaveValue("synthetic-old-password");
  await change.click();
  await expect(sheet).toHaveCount(0);
  await expect(page.locator("input[type=password]").first()).toBeVisible();
  expect(sent[1]).toEqual({
    current_password: "synthetic-old-password",
    password: "synthetic-new-password",
  });
});

test("Connections: the key choices explain changes and who can read the papers", async ({
  page,
}) => {
  await go(page, "settings?section=agents");
  await page.getByRole("button", { name: "New key" }).click();
  const sheet = page.getByRole("dialog");
  await expect(
    sheet.getByRole("radio", { name: /^Help me/ }),
  ).toHaveAccessibleName(
    /Choose this for a harness.*replace your lines in “What I look for” and remove recorded replies/,
  );
  await expect(
    sheet.getByRole("radio", { name: /^Everything/ }),
  ).toHaveAccessibleName(
    /only for your own scripts.*full access.*delete jobs for good.*MCP refuses this key/,
  );
  await expect(sheet).toContainText("notes and papers");
  await expect(sheet).toContainText(
    "Your harness may send what the agent reads to its AI provider.",
  );
});

test("Connections: after Escape without copying, the page explains how to replace the key", async ({
  page,
}) => {
  await go(page, "settings?section=agents");
  const name = unique("Missed copy");
  await page.getByRole("button", { name: "New key" }).click();
  const sheet = page.getByRole("dialog");
  await sheet.getByLabel("Name", { exact: true }).fill(name);
  await sheet.getByRole("button", { name: "Make a key" }).click();
  const lines = await sheet.locator("code").innerText();
  const secret = lines.match(/^export CHAI_TOKEN=(\S+)/)?.[1] ?? "";
  expect(secret).toBeTruthy();

  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  expect(
    await page.evaluate(
      (key) => document.body.textContent.includes(key),
      secret,
    ),
  ).toBe(false);
  await expect(
    page.getByRole("button", { name: `Take it back: ${name}` }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "2. Put it in your shell" }),
  ).toContainText(
    "If you closed the sheet without copying, press “Take it back” beside that key, then “New key”.",
  );
});

test("Connections: four steps, a key that helps by default, copied once, taken back", async ({
  page,
  context,
  browserName,
}) => {
  // WebKit has no clipboard permissions to grant; it checks the words only.
  const clipboard = browserName === "chromium";
  if (clipboard)
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await go(page, "settings?section=agents");
  await expect(body(page).getByRole("heading", { level: 2 })).toHaveText([
    "1. Make a key",
    "2. Put it in your shell",
    "3. Add chai to the harness",
    "4. Try asking",
    "Rules for agents",
  ]);
  await expect(body(page)).toContainText("You do not need this to use chai.");

  const workspace = await call(page, "/workspace");
  const origin = String(workspace.origin).replace(/\/$/, "");
  const address = `export CHAI_URL=${origin}`;
  const shell = page.getByRole("region", { name: "2. Put it in your shell" });
  await expect(shell.locator("code")).toHaveText(address);

  // A new key: it helps, unless a person chooses more. It is shown once.
  const name = unique("Synthetic program");
  await page.getByRole("button", { name: "New key" }).click();
  const create = page.getByRole("dialog", {
    name: "New key for an agent or script",
  });
  await expect(create.getByRole("radio", { name: /^Help me/ })).toBeChecked();
  await create.getByRole("button", { name: "Make a key" }).click();
  await expect(create).toContainText("Give the key a name.");
  await create.getByLabel("Name", { exact: true }).fill(name);
  await create.getByRole("button", { name: "Make a key" }).click();
  const shown = page.getByRole("dialog", { name: "Copy your key" });
  // The synthetic server runs on a private port, so both lines are needed.
  const lines = await shown.locator("code").innerText();
  const [line, ...rest] = lines.split("\n");
  expect(rest).toEqual([address]);
  expect(/^export CHAI_TOKEN=chai_\S+$/.test(line)).toBe(true);
  const secret = line.replace("export CHAI_TOKEN=", "");
  await expect(shown).toContainText("only this once");
  await expect(shown).toContainText("It works until");
  await shown.getByRole("button", { name: "Copy", exact: true }).click();
  await expect(
    shown.getByRole("button", { name: "Copied", exact: true }),
  ).toBeVisible();
  if (clipboard)
    expect(
      (await page.evaluate(() => navigator.clipboard.readText())) === lines,
    ).toBe(true);
  await shown.getByRole("button", { name: "I have copied it" }).click();
  await expect(shown).toHaveCount(0);
  expect(
    await page.evaluate(
      (key) => document.body.textContent.includes(key),
      secret,
    ),
  ).toBe(false);
  const item = page
    .getByRole("list", { name: "Keys" })
    .getByRole("listitem")
    .filter({ hasText: name });
  await expect(item).toContainText("Help me. Made today, never used");
  await expect(item).toContainText("Works until");
  const token = (await call(page, "/tokens")).items.find(
    (row: { name: string }) => row.name === name,
  );
  expect(token.kind).toBe("agent");
  // This key is refused what only the person may do.
  const status = await page.evaluate(async (secret) => {
    const response = await fetch("/api/v1/tokens", {
      credentials: "omit",
      headers: { Authorization: "Bearer " + secret },
    });
    return response.status;
  }, secret);
  expect(status).toBe(403);

  // Only the address can be copied again, even with a key in the list.
  await expect(shell.locator("code")).toHaveText(address);
  await shell.getByRole("button", { name: "Copy" }).click();
  await expect(shell.getByText("Copied", { exact: true })).toBeVisible();
  if (clipboard)
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      address,
    );

  // One tab for each program, each with its line to copy.
  const clients = page.getByRole("tablist", { name: "Harness" });
  await expect(clients.getByRole("tab")).toHaveText([
    "Claude Code",
    "Codex",
    "JSON",
  ]);
  const panel = page.getByRole("tabpanel");
  await expect(panel).toContainText(
    `claude mcp add --transport http chai-mcp ${origin}/mcp/`,
  );
  await expect(panel).toContainText(
    "“claude mcp list”. It should show chai-mcp as connected.",
  );
  await clients.getByRole("tab", { name: "JSON" }).click();
  await expect(panel).toContainText('"chai-mcp"');
  await expect(panel).toContainText('"Bearer ${CHAI_TOKEN}"');
  await clients.getByRole("tab", { name: "Codex" }).click();
  await expect(panel).toContainText(
    "“codex mcp list”. It should show chai-mcp.",
  );
  await expect(panel).toContainText("--bearer-token-env-var CHAI_TOKEN");
  await panel.getByRole("button", { name: "Copy" }).click();
  await expect(
    panel.getByRole("button", { name: "Copied", exact: true }),
  ).toBeVisible();
  if (clipboard)
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(
      "codex mcp add chai-mcp --url",
    );
  const fits = await panel
    .locator("code")
    .evaluate((code) => code.scrollWidth <= code.clientWidth + 1);
  expect(fits).toBe(true);
  await expect(body(page)).toContainText(`${origin}/api/v1`);
  await expect(
    page.getByRole("link", { name: "What it can do there" }),
  ).toHaveAttribute("href", "/api/docs");

  // What to ask first, and what else each instruction of chai offers.
  const asks = page.getByRole("list", { name: "Try asking" });
  await expect(asks.getByRole("listitem")).toHaveCount(3);
  await expect(asks.getByRole("listitem").first()).toContainText(
    "“Go through my new jobs”",
  );
  const skills = (await call(page, "/skills")).items as {
    title: string;
    example: string;
  }[];
  await page.getByText("What else you can ask").click();
  const more = page.getByRole("list", { name: "What else you can ask" });
  await expect(more.getByRole("listitem")).toHaveCount(skills.length);
  await expect(more.getByRole("listitem").first()).toContainText(
    skills[0].title,
  );
  await expect(more.getByRole("listitem").first()).toContainText(
    `“${skills[0].example}”`,
  );

  // Taking it back asks first.
  await item.getByRole("button", { name: `Take it back: ${name}` }).click();
  const ask = page.getByRole("dialog", { name: "Take a key back" });
  await expect(ask).toContainText(`Take back “${name}”?`);
  await ask.getByRole("button", { name: "Take it back" }).click();
  await expect(slip(page)).toContainText(`Took back “${name}”`);
  await expect(item).toHaveCount(0);
  await fitsViewport(page);
});

test("Connections: keys that do not work any more say why", async ({
  page,
}) => {
  await showKeys(page);
  await go(page, "settings?section=agents");
  const keys = page.getByRole("list", { name: "Keys" }).getByRole("listitem");
  await expect(keys.nth(0)).toContainText("Checks jobs only");
  await expect(keys.nth(1)).toContainText("Ended on");
  await expect(keys.nth(2)).toContainText("Ended when the data was replaced");
});

test("Connections: a rule is added and changed in its place", async ({
  page,
}) => {
  await go(page, "settings?section=agents");
  const rules = page.getByRole("region", { name: "Rules for agents" });
  const text = unique("Ask me before you write in French");
  await rules.getByRole("button", { name: /^Add a/ }).click();
  await rules.getByRole("textbox", { name: "Sentence" }).fill(text);
  await page.keyboard.press("Enter");
  await expect(rules).toContainText(text);
  await expect
    .poll(async () => JSON.stringify(await call(page, "/preferences")))
    .toContain(text);
});

test("Connections: a rule that a program wrote holds once it is accepted", async ({
  page,
}) => {
  await go(page, "settings?section=agents");
  const program = await connected(page);
  const [first, second] = [unique("Never ask me"), unique("Write in French")];
  const path = "/preferences/working_with_me";
  const section = async () =>
    (await call(page, "/preferences")).sections.find(
      (item: { section: string }) => item.section === "working_with_me",
    );
  const { version, items } = await section();
  await program(path, "PUT", {
    expected_version: version,
    items: [...items, { text: first }, { text: second }],
  });
  await page.reload();
  const rules = page.getByRole("region", { name: "Rules for agents" });
  const waiting = rules.getByRole("list", { name: "Rules that wait for you" });
  await expect(waiting.getByRole("listitem")).toHaveCount(2);
  await expect(waiting).toContainText("Claude laptop, just now");
  await fitsViewport(page);
  for (const theme of themes()) {
    await useTheme(page, theme);
    await page.reload();
    await expect(waiting).toBeVisible();
    expect(await findings(page)).toEqual([]);
  }

  // Without an answer nobody knows what was done. A refusal says that nothing was.
  await page.route("**/decision", (route) => route.abort(), { times: 1 });
  await waiting.getByRole("button", { name: /^Remove “Never/ }).click();
  await expect(slip(page)).toContainText(
    "Chai did not answer. It may be done already.",
  );
  await page.route(
    "**/decision",
    (route) =>
      route.fulfill({
        status: 422,
        json: { error: { message: "There is room for 100 rules." } },
      }),
    { times: 1 },
  );
  await waiting.getByRole("button", { name: /^Accept “Never/ }).click();
  await expect(slip(page)).toContainText(
    "This was not kept. There is room for 100 rules.",
  );
  await waiting.getByRole("button", { name: /^Remove “Never/ }).click();
  await expect(waiting.getByRole("listitem")).toHaveCount(1);
  const accept = waiting.getByRole("button", { name: /^Accept “Write/ });
  await expect(accept).toBeFocused();
  await accept.dblclick();
  await expect(waiting).toHaveCount(0);
  await expect(slip(page)).toContainText("Your agents follow it now.");
  await expect(rules).toContainText(second);
  expect((await section()).items).toEqual([...items, { text: second }]);
  await slip(page).getByRole("button", { name: "Undo" }).click();
  await expect(rules).not.toContainText(second);
  await expect.poll(async () => (await section()).items).toEqual(items);

  // The answer is lost after the rule was kept: the list shows it as it is.
  const third = unique("Keep it short");
  await program(path, "PUT", {
    expected_version: (await section()).version,
    items: [...items, { text: third }],
  });
  await page.reload();
  await loseAnswerOf(page, "**/decision");
  await waiting.getByRole("button", { name: /^Accept/ }).click();
  await expect(slip(page)).toContainText("It may be done already.");
  await expect(waiting).toHaveCount(0);
  await expect(rules).toContainText(third);
  expect((await section()).items).toEqual([...items, { text: third }]);
});

test("Connections: the focus goes on to the next rule, also when the page draws late", async ({
  page,
}) => {
  await drawLate(page);
  await go(page, "settings?section=agents");
  const program = await connected(page);
  const [first, second] = [unique("Never ask me"), unique("Write in French")];
  const { version, items } = (await call(page, "/preferences")).sections.find(
    (item: { section: string }) => item.section === "working_with_me",
  );
  await program("/preferences/working_with_me", "PUT", {
    expected_version: version,
    items: [...items, { text: first }, { text: second }],
  });
  await page.reload();
  const waiting = page.getByRole("list", { name: "Rules that wait for you" });
  await waiting.getByRole("button", { name: /^Remove “Never/ }).press("Enter");
  await expect(waiting.getByRole("listitem")).toHaveCount(1);
  await expect(
    waiting.getByRole("button", { name: /^Accept “Write/ }),
  ).toBeFocused();
});

test("Connections: what is typed before the answer comes keeps the focus", async ({
  page,
}) => {
  await go(page, "settings?section=agents");
  const program = await connected(page);
  const [first, second] = [unique("Never ask me"), unique("Write in French")];
  const { version, items } = (await call(page, "/preferences")).sections.find(
    (item: { section: string }) => item.section === "working_with_me",
  );
  await program("/preferences/working_with_me", "PUT", {
    expected_version: version,
    items: [...items, { text: first }, { text: second }],
  });
  await page.reload();
  const rules = page.getByRole("region", { name: "Rules for agents" });
  const waiting = rules.getByRole("listitem").filter({ hasText: "just now" });
  let answer = () => {};
  const held = new Promise<void>((done) => (answer = done));
  await page.route("**/decision", async (route) => {
    await held;
    await route.continue();
  });
  await rules.getByRole("button", { name: /^Remove “Never/ }).press("Enter");
  await rules.getByRole("button", { name: /^Add a/ }).click();
  const field = rules.getByRole("textbox", { name: "Sentence" });
  await field.pressSequentially("Keep it ");
  answer();
  await expect(waiting).toHaveCount(1);
  await expect(slip(page)).toContainText("Removed");
  await page.keyboard.type("short");
  await expect(field).toHaveValue("Keep it short");
  await expect(waiting).toHaveCount(1);
});

test("Your data: download, restore with a file, kept copies", async ({
  page,
}) => {
  await go(page, "settings?section=data");
  const backup = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download a backup" }).click();
  expect((await backup).suggestedFilename()).toMatch(/^chai-.*\.sqlite$/);
  await expect(slip(page)).toContainText("Your backup is downloaded.");
  const exported = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export", exact: true }).click();
  expect((await exported).suggestedFilename()).toMatch(/\.json$/);

  // Restoring says what goes and what stays, and asks for a backup first.
  await page.getByRole("button", { name: "Restore a backup" }).click();
  const restore = page.getByRole("dialog", { name: "Restore a backup" });
  await expect(restore).toContainText(
    "Every sign-in and every key of an agent or script",
  );
  await expect(restore).toContainText("Your password");
  await expect(restore).toContainText("Your choice about daily update checks");
  await expect(restore).toContainText("Sources stay off");
  const replace = restore.getByRole("button", { name: "Replace everything" });
  await expect(replace).toBeDisabled();
  const chooser = restore.locator("input[type=file]");
  await chooser.setInputFiles({
    name: "letter.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("not a backup"),
  });
  await expect(restore.getByRole("alert")).toContainText("letter.pdf is not");
  await chooser.setInputFiles({
    name: "synthetic.sqlite",
    mimeType: "application/vnd.sqlite3",
    buffer: Buffer.from("not a database"),
  });
  await expect(replace).toBeDisabled();
  await restore.getByRole("checkbox").check();
  await replace.click();
  await expect(restore.getByRole("alert")).toContainText(
    "Nothing was replaced.",
  );
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  // The backup just downloaded restores; the page loads again and asks to
  // sign in.
  const jobs = (await call(page, "/jobs?limit=1")).total;
  await restore.getByRole("button", { name: "Choose another file" }).click();
  await chooser.setInputFiles({
    name: "chai-backup.sqlite",
    mimeType: "application/vnd.sqlite3",
    buffer: readFileSync(await (await backup).path()),
  });
  const reloaded = page.waitForEvent("load");
  await replace.click();
  await reloaded;
  await page.locator("input[type=password]").fill("synthetic-browser-password");
  await page.keyboard.press("Enter");
  await expect(page.locator("h1:visible")).toHaveText("Your data");
  expect((await call(page, "/jobs?limit=1")).total).toBe(jobs);

  // What happened is said here, and one button goes on.
  const box = page.getByRole("group", { name: "A backup was put back" });
  await box.getByRole("button", { name: "Go on with this data" }).click();
  await expect(body(page)).toContainText("Chai goes on with this data");
  await expect(page.getByRole("link", { name: "Allow AI" })).toBeVisible();
  expect((await call(page, "/automation")).recovery).toBeNull();

  // Daily backups download; a copy from before an update asks before it goes.
  const kept = page.getByRole("region", { name: "Daily backups" });
  const download = page.waitForEvent("download");
  await kept
    .getByRole("button", { name: /^Download/ })
    .first()
    .click();
  expect((await download).suggestedFilename()).toMatch(/^chai.*\.sqlite$/);
  const copies = kept.getByRole("button", { name: /^Delete the copy from/ });
  await expect(copies).not.toHaveCount(0);
  const count = await copies.count();
  await copies.first().click();
  const ask = page.getByRole("dialog", { name: "Delete an old copy" });
  await expect(ask).toContainText("Your daily backups stay.");
  await ask.getByRole("button", { name: "Delete it" }).click();
  await expect(slip(page)).toContainText("Deleted the copy from");
  await expect(copies).toHaveCount(count - 1);
});

test("Your data: without an answer chai does not say what it cannot know", async ({
  page,
}) => {
  await go(page, "settings?section=data");
  const backup = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download a backup" }).click();
  const bytes = readFileSync(await (await backup).path());
  await call(page, "/jobs", "POST", {
    title: "Added after the backup",
    posting: "Synthetic.",
  });

  // A copy that is gone, or not: the list says it.
  const kept = page.getByRole("region", { name: "Daily backups" });
  await kept
    .getByRole("button", { name: /^Delete the copy/ })
    .first()
    .click();
  await loseAnswerOf(page, /\/api\/v1\/backups\/.+/);
  const ask = page.getByRole("dialog", { name: "Delete an old copy" });
  await ask.getByRole("button", { name: "Delete it" }).click();
  await expect(ask.getByRole("alert")).toContainText(
    "Chai did not answer. It may be done already.",
  );
  await ask.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: "Restore a backup" }).click();
  const restore = page.getByRole("dialog", { name: "Restore a backup" });
  await restore.locator("input[type=file]").setInputFiles({
    name: "chai-backup.sqlite",
    mimeType: "application/vnd.sqlite3",
    buffer: bytes,
  });
  await restore.getByRole("checkbox").check();
  await loseAnswerOf(page, "**/api/v1/backup/restore");
  await restore.getByRole("button", { name: "Replace everything" }).click();
  await expect(restore.getByRole("alert")).toContainText(
    "Chai cannot tell whether everything was replaced.",
  );
  await expect(restore).not.toContainText("Nothing was replaced");
  await expect(
    restore.getByRole("button", { name: "Replace everything" }),
  ).toHaveCount(0);
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  const reloaded = page.waitForEvent("load");
  await restore.getByRole("button", { name: "Load the page again" }).click();
  await reloaded;
  // It was replaced: the sign-in is over, and the job is not there.
  await page.locator("input[type=password]").fill("synthetic-browser-password");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("banner").getByRole("button")).not.toHaveCount(0);
  expect((await call(page, "/jobs?q=Added%20after%20the%20backup")).total).toBe(
    0,
  );
});

for (const [section, name, shown] of [
  ["data", "Your data", "Last backup"],
  ["advanced", "Job sites", "visit"],
  ["agents", "Connections", "Works until"],
])
  test(`${name}: when chai stops, the page says from when it is`, async ({
    page,
  }) => {
    await goTimed(page, `settings?section=${section}`);
    await expect(body(page)).toContainText(shown);
    await expect(oldLine(page)).toHaveCount(0);
    await stopAnswering(page);
    await expect(oldLine(page)).toHaveCount(1);
    await expect(body(page)).toContainText(shown);
    await answersAgain(page);
  });

test("Job sites: that there is none yet can be old as well", async ({
  page,
}) => {
  let answers = true;
  await page.route("**/api/v1/providers", (route) =>
    route.fulfill(
      answers ? { json: { items: [], total: 0 } } : { status: 403, json: {} },
    ),
  );
  await goTimed(page, "settings?section=advanced");
  await expect(body(page)).toContainText("No job site yet.");
  await expect(oldLine(page)).toHaveCount(0);
  answers = false;
  await comeBack(page);
  await expect(oldLine(page)).toHaveCount(1);
  await expect(body(page)).toContainText("No job site yet.");
});

test("Connections: old rules have the line of the page too", async ({
  page,
}) => {
  await goTimed(page, "settings?section=agents");
  await expect(
    page.getByRole("region", { name: "Rules for agents" }),
  ).toBeVisible();
  await page.route("**/api/v1/preferences", (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await comeBack(page);
  await expect(oldLine(page)).toHaveCount(1);
});

test("Your data: a backup that did not work says why", async ({ page }) => {
  await page.route("**/api/v1/backups", (route) =>
    route.fulfill({
      json: {
        total: 0,
        items: [],
        schedule: {
          enabled: true,
          interval_hours: 24,
          keep: 3,
          ok: false,
          last_at: "2026-12-19T11:08:00+01:00",
          last_attempt: {
            attempted_at: "2026-12-20T11:08:00+01:00",
            outcome: "failed",
            error: "The disk was full.",
          },
        },
      },
    }),
  );
  await go(page, "settings?section=data");
  await expect(body(page)).toContainText("The last backup did not work");
  await expect(body(page)).toContainText("did not work. The disk was full.", {
    useInnerText: true,
  });
});

/** The page itself: the checks, which AI, and what it gets. */
const checksOf = (page: Page) => page.getByRole("main");
const yourAi = (page: Page) => page.getByRole("radiogroup");
/** How the checks stand, in the box with Turn off. */
const statusOf = (page: Page) =>
  page.locator(".ch-trouble").getByRole("status");

test("AI: one signed-in program is used, and only the click allows it", async ({
  page,
}) => {
  await showAi(page, {
    codex: program("signed_in", { adds_global_instructions: true }),
  });
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  await expect(page.getByRole("radio", { name: /^Codex/ })).toBeChecked();
  await expect(yourAi(page)).toContainText(
    "Signed in as reader@example.org, Example plan",
  );
  await expect(page.getByRole("radio", { name: /^Claude/ })).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Get Claude Code" }),
  ).toBeVisible();
  await expect(checks).toContainText("It never applies");
  await expect(checks).toContainText("an account from your employer");
  const allow = await readWhatGoes(page);
  const sheet = whatGoes(page);
  await expect(sheet).toContainText("Goes to OpenAI");
  await expect(sheet).toContainText("What you have done, from your profile");
  await expect(sheet).toContainText("AGENTS.md");
  await expect(sheet).toContainText(
    "If your name is Will, even the verb can disappear.",
  );
  await expect(sheet).toContainText(
    "Up to 8 of your earlier decisions, with your reasons",
  );
  await expect(sheet).toContainText("at most 150 checks a day");
  await expect(sheet).toContainText(
    "Each check uses Terra with medium effort and counts toward your plan limit.",
  );
  for (const part of [checks, sheet])
    await expect(part).not.toContainText(/token|terminal|\bCLI\b/i);
  await expect(allow).toBeVisible();
  await settled(page);
  // Looking and showing changed nothing.
  expect((await call(page, "/preparation")).harness).toBeNull();
  expect(await call(page, "/matching")).toMatchObject({
    version: 0,
    enabled: false,
    harness: null,
    account: null,
  });
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);

  await allow.press("Enter");
  await expect(
    checks.getByRole("button", { name: "Turn off", exact: true }),
  ).toBeFocused();
  expect((await call(page, "/preparation")).harness).toBeNull();
  const saved = await call(page, "/matching");
  expect(saved).toMatchObject({
    enabled: true,
    harness: "codex",
    background: true,
    models: { codex: null },
    efforts: { codex: null },
  });
  expect(saved.account).toBe("reader@example.org");
});

test("AI: no AI is an answer too, and Not now sends nothing", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const none = page.getByRole("radio", { name: /^No AI for now/ });
  await expect(none).not.toBeChecked();
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(none).toBeChecked();
  const see = page.getByRole("button", { name: "See what goes" });
  await expect(see).toHaveCount(0);
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  await see.click();
  await expect(whatGoes(page)).toContainText("Goes to Anthropic");
  await whatGoes(page).getByRole("button", { name: "Not now" }).click();
  await expect(see).toBeFocused();
  expect((await call(page, "/matching")).version).toBe(0);
});

test("AI: what a CV sends is told, and allows nothing", async ({ page }) => {
  await showAi(page, { claude: program() });
  await showChecks(page, "judging");
  await go(page, "settings?section=preparation");
  const limits = page.getByRole("region", { name: "At most" });
  await expect(limits).toContainText(
    "Chai counts 34 checks against your limit for the last 24 hours.",
  );
  await expect(limits).toContainText(
    "Checking a job again after the ad or your wishes change uses another check.",
  );
  await expect(limits).toContainText(
    "Chai skips ads older than 14 days during automatic checks.",
  );
  await page.getByRole("button", { name: "What that sends" }).click();
  const sheet = page.getByRole("dialog", { name: "What a CV sends" });
  await expect(sheet).toContainText("Chai asks you each time");
  // The two lists as the server keeps them: no name goes, and the wish does.
  const [goes, stays] = await sheet.getByRole("list").allTextContents();
  expect(goes).toContain("Your wish, if you write one");
  expect(goes).not.toContain("Your name");
  expect(stays).toContain(
    "Your name, email, phone and links from your profile",
  );
  expect(stays).toContain("Facts you have hidden");
  expect(await findings(page)).toEqual([]);
  await expect(sheet.getByRole("button")).toHaveAccessibleName("Close");
});

test("AI: each yes stands with its account, another account is asked for and Take back ends it", async ({
  page,
}) => {
  const shown = await showAi(page, {
    claude: program(),
    codex: program("signed_in", {
      account: "work@example.org",
      permission: {
        account: "reader@example.org",
        at: "2026-12-01T09:00:00+00:00",
        current: false,
      },
    }),
  });
  await go(page, "settings?section=preparation");
  const allowed = page.getByRole("region", { name: "What chai may use" });
  await expect(allowed).toContainText(
    /Claude Code, as reader@example\.org\. Allowed on 1 Dec 2026\./,
  );
  await expect(allowed).not.toContainText("May Chai use Claude Code?");
  await expect(
    allowed.getByRole("heading", {
      name: "Codex is now signed in as work@example.org",
    }),
  ).toBeVisible();
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await allowed.getByRole("button", { name: "Use this account" }).click();
  await expect(allowed).toContainText("Codex, as work@example.org.");
  await expect(
    allowed.getByRole("button", { name: "Use this account" }),
  ).toHaveCount(0);
  await allowed.getByRole("button", { name: "Take back" }).first().click();
  await expect(page.locator(".ch-slip")).toContainText(
    "Job checks and company searches with it are off.",
  );
  await expect(allowed).not.toContainText("Claude Code");
  expect(shown.claude.permission).toBeNull();
  await allowed.getByRole("button", { name: "Take back" }).press("Enter");
  await expect(allowed).toHaveCount(0);
  await expect(page.locator(":focus")).toBeVisible();
});

const grant = {
  expected_version: 0,
  enabled: true,
  allowed: true,
  provider: "claude",
  account: "reader@example.org",
  daily_limit: 150,
};

test("AI: a refused model asks for a reload before checks can start", async ({
  page,
}) => {
  await showAi(page, { codex: program() });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  const message =
    "The model or effort changed. Load the page again before you allow it.";
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    const body = route.request().postDataJSON();
    expect(body.agreed).toMatchObject({
      model: "gpt-6.1-terra",
      effort: "medium",
    });
    delete body.agreed.effort;
    return route.continue({ postData: JSON.stringify(body) });
  });
  await allow.click();
  await expect(whatGoes(page).getByRole("alert")).toHaveText(message);
  await expect(allow).toHaveCount(0);
  await whatGoes(page).getByRole("button", { name: "Load again" }).click();
  await expect(
    page.getByRole("button", { name: "See what goes" }),
  ).toBeVisible();
  expect((await call(page, "/matching")).enabled).toBe(false);
});

test("AI: a choice stays local and one press replaces one grant", async ({
  page,
}) => {
  await showAi(page, {
    claude: program("signed_in", { account: "work@example.org" }),
    codex: program(),
  });
  await go(page, "settings?section=preparation");
  const allow = page.getByRole("button", { name: "See what goes" });
  const claude = page.getByRole("radio", { name: /^Claude Code/ });
  await expect(claude).toHaveAccessibleName(/work@example\.org/);
  await expect(allow).toHaveCount(0);
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await expect(allow).toBeVisible();
  expect((await call(page, "/preparation")).harness).toBeNull();
  expect((await call(page, "/matching")).version).toBe(0);
  await allow.click();
  await expect(whatGoes(page)).toContainText("Goes to OpenAI");
  await expect(whatGoes(page)).not.toContainText("AGENTS.md");
  await page.keyboard.press("Escape");
  await allowChecks(page);
  const stop = page.getByRole("button", { name: "Turn off", exact: true });
  await expect(stop).toBeEnabled();
  await page.getByLabel("Checks a day").fill("900");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(
    page.getByRole("button", { name: "Leave it as it was" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Change" }).click();
  await claude.check();
  await allow.click();
  await expect(whatGoes(page)).toContainText("Goes to Anthropic");
  await expect(whatGoes(page)).toContainText("900 checks a day");
  await page.keyboard.press("Escape");
  // The checks go on with what was allowed until the other is.
  await expect(stop).toBeVisible();
  expect(await call(page, "/matching")).toMatchObject({
    version: 2,
    harness: "codex",
    account: "reader@example.org",
  });
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(allow).toHaveCount(0);
  await expect(checksOf(page)).toContainText("Goes to OpenAI");
  await page.getByRole("button", { name: "Change" }).click();
  await claude.check();
  await allowChecks(page);
  await expect(allow).toHaveCount(0);
  expect(await call(page, "/matching")).toMatchObject({
    version: 3,
    harness: "claude",
    account: "work@example.org",
    daily_limit: 900,
  });
  await page.getByRole("button", { name: "Take back permission" }).click();
  await expect(slip(page)).toContainText(
    "Permission for job checks is taken back. Company searches are separate.",
  );
  await expect(stop).toHaveCount(0);
  expect(await call(page, "/matching")).toMatchObject({
    enabled: false,
    harness: null,
    account: null,
  });
});

test("AI: holding Space on Turn off while another tab stops cannot restart", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page, { claude: program() });
  await page.goto("/#settings?section=preparation");
  await allowChecks(page);
  const stop = page.getByRole("button", { name: "Turn off", exact: true });
  await expect(stop).toBeEnabled();
  await stop.focus();
  await page.keyboard.down("Space");
  await call(page, "/matching", "PATCH", {
    enabled: false,
    expected_version: 1,
  });
  await poll(page);
  await expect(
    page.getByRole("button", { name: "Turn on", exact: true }),
  ).toBeVisible();
  await page.keyboard.up("Space");
  await settled(page);
  expect((await call(page, "/matching")).enabled).toBe(false);
});

test("AI: a provider switch under the pointer cancels the press", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page);
  await page.goto("/health");
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page),
    account: "first@example.org",
  });
  await call(page, "/matching", "PATCH", {
    expected_version: 1,
    enabled: false,
  });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await expect(whatGoes(page)).toContainText("Goes to Anthropic");
  await allow.scrollIntoViewIfNeeded();
  const box = await allow.boundingBox();
  await page.mouse.move(box!.x + 15, box!.y + 10);
  await page.mouse.down();
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page, "codex"),
    expected_version: 2,
    provider: "codex",
    account: "other@example.org",
  });
  await call(page, "/matching", "PATCH", {
    expected_version: 3,
    enabled: false,
  });
  await poll(page);
  await expect(whatGoes(page).getByRole("alert")).toContainText(
    "Something changed while you read.",
  );
  await page.mouse.up();
  await settled(page);
  expect(await call(page, "/matching")).toMatchObject({
    version: 4,
    enabled: false,
    harness: "codex",
    account: "other@example.org",
  });
});

test("AI: Enter waits for release on the same permission", async ({ page }) => {
  await page.clock.install();
  const shown = await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await allow.focus();
  await page.keyboard.down("Enter");
  await settled(page);
  expect((await call(page, "/matching")).version).toBe(0);
  shown.claude.account = "second@example.org";
  await comeBack(page);
  await expect(whatGoes(page).getByRole("alert")).toBeVisible();
  await page.keyboard.up("Enter");
  await settled(page);
  expect((await call(page, "/matching")).version).toBe(0);
});

test("AI: a changed account cancels a held pointer press", async ({ page }) => {
  await page.clock.install();
  const shown = await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await allow.scrollIntoViewIfNeeded();
  const box = await allow.boundingBox();
  await page.mouse.move(box!.x + 15, box!.y + 10);
  await page.mouse.down();
  shown.claude.account = "second@example.org";
  await comeBack(page);
  await expect(whatGoes(page).getByRole("alert")).toBeVisible();
  await page.mouse.up();
  await settled(page);
  expect((await call(page, "/matching")).version).toBe(0);
});

test("Turn on cannot move job checks to another workspace under the same email", async ({
  page,
}) => {
  const shown = await showAi(page, {
    codex: program("signed_in", { login_version: "a".repeat(64) }),
  });
  await showChecks(page, "off", {
    harness: "codex",
    account: shown.codex.account,
    background: true,
  });
  await goTimed(page, "settings?section=preparation");
  const turnOn = page.getByRole("button", { name: "Turn on", exact: true });
  await expect(turnOn).toBeEnabled();
  shown.codex.login_version = "b".repeat(64);
  await comeBack(page);
  await expect(turnOn).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "See what goes" }),
  ).toBeVisible();
});

test("a workspace change under the same email requires another look", async ({
  page,
}) => {
  await page.clock.install();
  const shown = await showAi(page, {
    codex: program("signed_in", { login_version: "a".repeat(64) }),
  });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await expect(allow).toBeVisible();
  shown.codex.login_version = "b".repeat(64);
  await comeBack(page);
  await expect(whatGoes(page).getByRole("alert")).toContainText(
    "Something changed while you read.",
  );
  await expect(allow).toHaveCount(0);
  expect((await call(page, "/matching")).version).toBe(0);
});

test("AI: a confirmed grant survives a failed read and withdrawal needs no detection", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await expect(allow).toBeVisible();
  await page.route("**/api/v1/matching", (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ status: 403, json: {} })
      : route.continue(),
  );
  await allow.click();
  await expect(
    page.getByRole("button", { name: "Turn off", exact: true }),
  ).toBeEnabled();
  await poll(page);
  await expect(checksOf(page).getByRole("alert")).toContainText(
    "Could not load how it stands now",
  );
  await expect(
    page.getByRole("button", { name: "Turn off", exact: true }),
  ).toBeEnabled();
  await page.unroute("**/api/v1/matching");
  await page.route(/\/api\/v1\/ai(\?|$)/, (route) =>
    route.fulfill({ status: 403, json: {} }),
  );
  await page.reload();
  await expect(checksOf(page)).toContainText("Could not look for Claude Code");
  await page.getByRole("button", { name: "Take back permission" }).click();
  await settled(page);
  expect(await call(page, "/matching")).toMatchObject({
    enabled: false,
    harness: null,
  });
});

test("AI: lost write and read replies offer a retry, lost Turn off and Withdraw reconcile", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  const allow = await readWhatGoes(page);
  await expect(allow).toBeVisible();
  let unreadable = true;
  await page.route("**/api/v1/matching", async (route) => {
    if (route.request().method() === "PATCH") {
      await route.fetch();
      return route.abort();
    }
    return unreadable
      ? route.fulfill({ status: 403, json: {} })
      : route.continue();
  });
  await allow.click();
  await expect(checks.getByRole("alert")).toBeAttached();
  await expect(allow).toHaveCount(0);
  await page.keyboard.press("Escape");
  unreadable = false;
  await checks.getByRole("button", { name: "Try again" }).click();
  await checks.getByRole("button", { name: "Turn off", exact: true }).click();
  await expect(
    checks.getByRole("button", { name: "Turn on", exact: true }),
  ).toBeVisible();
  await checks.getByRole("button", { name: "Take back permission" }).click();
  await expect(
    checks.getByRole("button", { name: "See what goes" }),
  ).toBeVisible();
  expect(await call(page, "/matching")).toMatchObject({
    version: 3,
    enabled: false,
    harness: null,
  });
});

const problems = {
  signed_out: ["Claude Code is signed out", "open a terminal"],
  unsupported_login: [
    "Claude Code is signed in without your plan",
    "Sign in with it",
  ],
  timeout: ["Claude Code did not answer", "Look again in a moment"],
  failed: ["Claude Code did not say who is signed in", "Open it once"],
  update_required: ["Claude Code needs an update", "newer version"],
  demo: ["This is a demo", "it asks no AI"],
} as const;
for (const state of Object.keys(problems) as (keyof typeof problems)[]) {
  test(`AI: ${state} says what to do and asks for no permission`, async ({
    page,
  }) => {
    const shown = await showAi(page, {
      claude: program(state),
      ...(state === "demo" && {
        codex: program(state),
        antigravity: program(state),
      }),
    });
    await go(page, "settings?section=preparation");
    for (const words of problems[state])
      await expect(checksOf(page)).toContainText(words);
    await expect(page.getByText("claude auth login")).toHaveCount(
      state === "signed_out" || state === "unsupported_login" ? 1 : 0,
    );
    const allow = checksOf(page).getByRole("button", {
      name: "See what goes",
    });
    await settled(page);
    await expect(allow).toHaveCount(0);
    await fitsViewport(page);
    const again = page.getByRole("button", { name: "Look again" });
    if (state === "demo") return expect(again).toHaveCount(0);
    expect(await findings(page)).toEqual([]);
    shown.claude = program();
    const fresh = page.waitForRequest(/\/api\/v1\/ai\?refresh=true$/);
    await again.press("Enter");
    await fresh;
    await expect(slip(page)).toContainText("Signed in: Claude Code.");
    await expect(allow).toBeVisible();
    // The button went with the problem, and the reading goes on in the page.
    await expect(again).toHaveCount(0);
    await expect(page.locator("body")).not.toBeFocused();
  });
}

test("AI: a program that is missing looks different from one that is signed out", async ({
  page,
}) => {
  await showAi(page, { claude: program("signed_out") });
  await go(page, "settings?section=preparation");
  await expect(
    page.getByRole("radio", { name: /^Claude Code.*signed out$/ }),
  ).toBeVisible();
  await expect(page.getByRole("radio", { name: /^Codex/ })).toHaveCount(0);
  await expect(checksOf(page)).toContainText("Not on this computer");
  await expect(page.getByRole("link", { name: "Get Codex" })).toBeVisible();
  await expect(page.getByText("codex login")).toHaveCount(0);
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  await expect(page.getByText("claude auth login")).toBeVisible();
  await expect(page.getByRole("link", { name: /^Get/ })).toHaveCount(2);
});

test("AI: the permission stays in its place while the sign-in is read again", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const allow = await readWhatGoes(page);
  await expect(allow).toBeVisible();
  let answer = () => {};
  const waiting = new Promise<void>((done) => (answer = done));
  await page.route(/\/api\/v1\/ai(\?|$)/, async (route) => {
    await waiting;
    await route.fallback();
  });
  await comeBack(page);
  const busy = page.getByRole("button", { name: "Looking who it is" });
  await expect(busy).toHaveAttribute("aria-disabled", "true");
  await expect(whatGoes(page)).toContainText("Goes to Anthropic");
  await busy.dispatchEvent("click");
  answer();
  await expect(allow).toBeVisible();
  expect((await call(page, "/matching")).version).toBe(0);
});

test("AI: another account is read again before it can be allowed", async ({
  page,
}) => {
  const shown = await showAi(page, {
    claude: program("signed_in", { account: "old@example.org" }),
  });
  const data = await showChecks(page, "judging", {
    account: "old@example.org",
  });
  let refreshed = 0;
  let answer = () => {};
  const waiting = new Promise<void>((done) => (answer = done));
  await page.route(/\/api\/v1\/ai\?refresh=true$/, async (route) => {
    refreshed += 1;
    await waiting;
    shown.claude.account = "new@example.org";
    await route.fallback();
  });
  await page.clock.install();
  await go(page, "settings?section=preparation");
  await expect(statusOf(page)).toContainText("Checking new jobs");
  // Its status is there before chai knows who is signed in.
  await settled(page);
  data.state = "account_changed";
  await comeBack(page);
  await expect(statusOf(page)).toContainText(
    "Claude Code does not show the sign-in you allowed",
  );
  await expect(statusOf(page)).toContainText("only for old@example.org");
  // Who it is now is read before the yes to it.
  await page.getByRole("button", { name: "See what goes" }).click();
  await expect(
    page.getByRole("button", { name: "Looking who it is" }),
  ).toHaveAttribute("aria-disabled", "true");
  answer();
  await expect(whatGoes(page).getByRole("alert")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(yourAi(page)).toContainText("Signed in as new@example.org");
  const sent = page.waitForRequest(
    (request) =>
      request.url().endsWith("/matching") && request.method() === "PATCH",
  );
  await (await readWhatGoes(page)).click();
  expect((await sent).postDataJSON()).toMatchObject({
    account: "new@example.org",
    allowed: true,
  });
  expect(refreshed).toBe(1);
});

test("AI: none here names all three harnesses, and says what a chai on a server can do", async ({
  page,
}) => {
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  await expect(checks).toContainText("No AI found on this computer");
  await expect(checks).toContainText("Chai works without one.");
  await expect(checks.getByRole("link", { name: /^Get/ })).toHaveText([
    "Get Claude Code",
    "Get Codex",
    "Get Antigravity",
  ]);
  const allow = checks.getByRole("button", { name: "See what goes" });
  await expect(allow).toHaveCount(0);
  await expect(checks.getByRole("radio")).toHaveCount(0);
  await expect(checks).toContainText("If chai runs on a server");
  expect(await findings(page)).toEqual([]);
  await checks.getByRole("link", { name: "Connect your own harness" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Connections",
  );
});

for (const late of [false, true])
  test(`AI: Try again on the first page keeps the focus on its page${late ? ", also when it is drawn late" : ""}`, async ({
    page,
  }) => {
    if (late) await drawLate(page);
    await showAi(page, { claude: program() });
    let refuse = true;
    await page.route(/\/api\/v1\/ai(\?|$)/, (route) =>
      refuse ? route.fulfill({ status: 403, json: {} }) : route.fallback(),
    );
    await go(page, "settings?section=preparation");
    await expect(checksOf(page)).toContainText(
      "Could not see which AI is here",
    );
    refuse = false;
    await page.getByRole("button", { name: "Try again" }).press("Enter");
    await expect(
      page.getByRole("button", { name: "See what goes" }),
    ).toBeVisible();
    await expect(checksOf(page).locator("[tabindex='-1']:focus")).toContainText(
      "See what goes",
    );
  });

test("AI: a slow or failed look never blocks a real Turn off", async ({
  page,
}) => {
  await page.goto("/health");
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page),
  });
  let answer = () => {};
  const waiting = new Promise<void>((done) => (answer = done));
  await page.route(/\/api\/v1\/ai(\?|$)/, async (route) => {
    await waiting;
    await route.fulfill({ status: 403, json: {} });
  });
  await page.goto("/#settings?section=preparation");
  const stop = checksOf(page).getByRole("button", {
    name: "Turn off",
    exact: true,
  });
  await stop.click();
  await expect(stop).toHaveCount(0);
  await expect
    .poll(async () => (await call(page, "/matching")).enabled)
    .toBe(false);
  answer();
  await expect(checksOf(page)).toContainText("Could not look for Claude Code");
  await expect(
    checksOf(page).getByRole("button", { name: /turn on/i }),
  ).toHaveCount(0);
});

test("AI: an account name cannot reorder or break the line around it", async ({
  page,
}) => {
  await showAi(page, {
    claude: program("signed_in", {
      account: "\u202egro.elpmaxe@redaer\u2069\n\u0007",
      plan: "x".repeat(200),
    }),
  });
  await go(page, "settings?section=preparation");
  await expect(yourAi(page).locator("bdi").first()).toHaveText(
    "gro.elpmaxe@redaer",
  );
  const plan = await yourAi(page).locator("bdi").last().boundingBox();
  expect(plan!.x + plan!.width).toBeLessThan(page.viewportSize()!.width);
});

/** A recovery that waits for the person, until it is completed. */
async function showRecovery(page: Page, cause: string, sources: string[]) {
  let held = true;
  await page.route("**/api/v1/automation", (route) =>
    route.fulfill({
      json: {
        paused: false,
        recovery: held
          ? {
              cause,
              detected_at: "2026-12-22T09:00:00+00:00",
              generation: 2,
              sources,
            }
          : null,
      },
    }),
  );
  await page.route("**/api/v1/recovery/complete", (route) => {
    held = false;
    return route.fulfill({ json: { paused: false, recovery: null } });
  });
}

test("AI: after a backup was put back, one button goes on and the next steps follow", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await showRecovery(page, "restore", ["one", "two"]);
  await go(page, "settings?section=preparation");
  const box = page.getByRole("group", { name: "A backup was put back" });
  await expect(box).toContainText("2 sources are off.");
  await expect(box).toContainText("AI checks nothing.");
  // Nothing sends a person to a document or a terminal.
  await expect(checksOf(page)).not.toContainText(/docs|terminal|recovery/i);
  const allow = page.getByRole("button", { name: "See what goes" });
  await expect(allow).toHaveCount(0);
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await box.getByRole("button", { name: "Go on with this data" }).click();
  await expect(box).toHaveCount(0);
  await expect(checksOf(page)).toContainText("Chai goes on with this data");
  await expect(
    page.getByRole("link", { name: "Turn sources on" }),
  ).toHaveAttribute("href", "#sources");
  await expect(allow).toBeVisible();
});

test("AI: chai says when it cannot tell which data is the latest", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await showRecovery(page, "marker_missing", []);
  await go(page, "settings?section=preparation");
  const box = page.getByRole("group", {
    name: "Chai cannot tell whether this is the latest state",
  });
  await expect(box).not.toContainText(/sources? (is|are) off/);
  await box.getByRole("button", { name: "Go on with this data" }).click();
  await expect(checksOf(page)).toContainText("Chai goes on with this data");
  await expect(page.getByRole("link", { name: "Turn sources on" })).toHaveCount(
    0,
  );
});

test("Job sites: the seconds of a sitemap can be set before any source uses it", async ({
  page,
}) => {
  await page.route(
    (url) => url.pathname === "/api/v1/sources",
    (route) => route.fulfill({ json: { total: 0, items: [] } }),
  );
  await go(page, "settings?section=advanced");
  const table = page.getByRole("table", { name: "Job sites" });
  await expect(table.locator("tbody tr")).toHaveCount(1);
  const seconds = table.getByLabel("Seconds for Careers sitemap");
  const provider = async () =>
    (await call(page, "/providers")).items.find(
      (item: { id: string }) => item.id === "sitemap",
    );
  const before = await provider();
  await seconds.fill("8");
  await seconds.press("Tab");
  await expect(slip(page)).toContainText(
    "Chai waits 8 seconds between visits to Careers sitemap.",
  );
  const after = await provider();
  expect(after.policy.min_interval_seconds).toBe(8);
  expect(after.version).toBeGreaterThan(before.version);
});

test("Job sites: resume Arbeitsagentur after a refused preview with no saved search", async ({
  page,
}) => {
  const site = {
    id: "arbeitsagentur",
    name: "Arbeitsagentur",
    version: 3,
    policy: { enabled: false, min_interval_seconds: 5 },
    capability: { supported: true, kind: "search" },
    runtime: { last_error: "Arbeitsagentur did not return the public page." },
  };
  await page.route("**/api/v1/providers", (route) =>
    route.fulfill({ json: { items: [site], total: 1 } }),
  );
  await page.route("**/api/v1/providers/arbeitsagentur", async (route) => {
    const change = route.request().postDataJSON();
    expect(change.expected_version).toBe(site.version);
    if (site.version === 3) {
      expect(change.enabled).toBeUndefined();
      expect(change.min_interval_seconds).toBe(8);
      await expect(page.getByRole("button", { name: "Saving" })).toBeVisible();
      site.policy.min_interval_seconds = 8;
    } else {
      expect(change.enabled).toBe(true);
      await expect(
        page.getByRole("button", { name: "Resuming" }),
      ).toBeVisible();
      site.policy.enabled = true;
    }
    site.version++;
    return route.fulfill({ json: site });
  });
  await go(page, "settings?section=advanced");
  await expect(body(page)).toContainText(site.runtime.last_error);
  const seconds = page.getByLabel("Seconds for Arbeitsagentur");
  await seconds.fill("8");
  await seconds.press("Tab");
  await expect(slip(page)).toContainText("Chai waits 8 seconds");
  const resume = page.getByRole("button", { name: "Resume", exact: true });
  await resume.click();
  await expect(body(page)).not.toContainText(site.runtime.last_error);
  await expect(resume).toHaveCount(0);
  expect(site.policy.enabled).toBe(true);
});

test("Start chai at login can take over from another copy", async ({
  page,
}) => {
  const message = "Another copy of chai starts at login.";
  await page.route(
    "**/api/v1/at-login",
    (route) => route.fulfill({ json: { on: false, message } }),
    { times: 1 },
  );
  await go(page, "settings?section=advanced");
  const choice = page.getByRole("switch", { name: "Start chai at login" });
  await expect(page.getByText(message)).toBeVisible();
  await expect(choice).toBeVisible();
  await expect(choice).not.toBeChecked();
  await choice.click();
  await expect(choice).toBeChecked();
  await expect(page.getByText(message)).toHaveCount(0);
});

const missedLogin =
  "No answer from Chai. Reload the page to see how it is set.";

test("Start chai at login follows the command on focus and after a missed answer", async ({
  page,
}) => {
  await page.clock.install();
  let reads = 0;
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().endsWith("/at-login"))
      reads++;
  });
  await go(page, "settings?section=advanced");
  const choice = page.getByRole("switch", { name: "Start chai at login" });
  await expect(choice).toBeVisible();
  await expect(choice).not.toBeChecked();
  await expect(
    page.getByText("Chai works in the background. No browser opens."),
  ).toBeVisible();
  const opened = reads;
  await page.clock.fastForward(31000);
  await settled(page);
  expect(reads).toBe(opened);
  await loseAnswerOf(page, "**/api/v1/at-login");
  await choice.press("Space");
  await expect(choice).toBeChecked();
  await expect(choice).toBeEnabled();
  await expect(page.getByText(missedLogin)).toBeVisible();
  await call(page, "/at-login", "PATCH", { on: false });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(choice).not.toBeChecked();
  await expect(page.getByText(missedLogin)).toBeVisible();
  await expect(choice).toBeFocused();
  await choice.press("Space");
  await expect(choice).toBeChecked();
  await expect(page.getByText(missedLogin)).toHaveCount(0);
  await go(page, "settings?section=account");
  await expect(choice).toHaveCount(0);
  await call(page, "/at-login", "PATCH", { on: false });
  await go(page, "settings?section=advanced");
  await expect(choice).toBeVisible();
  await expect(choice).not.toBeChecked();
});

test("Start chai at login follows a second change while the workspace answer is late", async ({
  page,
}) => {
  await go(page, "settings?section=advanced");
  const choice = page.getByRole("switch", { name: "Start chai at login" });
  await settled(page);
  const release = Promise.withResolvers<void>();
  await page.route(
    "**/api/v1/workspace",
    async (route) => {
      const response = await route.fetch();
      await release.promise;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await loseAnswerOf(page, "**/api/v1/at-login");
  await choice.click();
  await expect(choice).toBeChecked();
  await expect(choice).toBeDisabled();
  await call(page, "/at-login", "PATCH", { on: false });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(choice).not.toBeChecked();
  release.resolve();
  await expect(choice).toBeEnabled();
  await expect(page.getByText(missedLogin)).toBeVisible();
  await page.reload();
  await expect(choice).toBeVisible();
  await expect(page.getByText(missedLogin)).toHaveCount(0);
});

for (const first of [true, false]) {
  test(`Start chai at login reads again on focus during ${first ? "the first read" : "a refresh"}`, async ({
    page,
  }) => {
    const focus = () =>
      page.evaluate(() => window.dispatchEvent(new Event("focus")));
    const choice = page.getByRole("switch", { name: "Start chai at login" });
    if (!first) {
      await go(page, "settings?section=advanced");
      await expect(choice).toBeVisible();
    }
    const held = Promise.withResolvers<void>();
    const release = Promise.withResolvers<void>();
    await page.route(
      "**/api/v1/at-login",
      async (route) => {
        const response = await route.fetch();
        held.resolve();
        await release.promise;
        await route.fulfill({ response });
      },
      { times: 1 },
    );
    if (first) await go(page, "settings?section=advanced");
    else await focus();
    await held.promise;
    await call(page, "/at-login", "PATCH", { on: true });
    await focus();
    release.resolve();
    await settled(page);
    await expect(choice).toBeChecked();
  });
}

test("Job sites: the sites in use, their rules, this chai, and how to stop it", async ({
  page,
}) => {
  await go(page, "settings?section=advanced");
  const table = page.getByRole("table", { name: "Job sites" });
  const linkedin = table.getByLabel("Seconds for LinkedIn");
  await expect(linkedin).toBeVisible();
  await expect(table).toContainText("Its rules forbid automatic reading");
  // Sites that no search uses stay away.
  await expect(table).not.toContainText("Glassdoor");
  await linkedin.fill("x");
  await linkedin.press("Tab");
  await expect(table.getByRole("alert")).toContainText(
    "A number from 0 to 3600",
  );
  await expect(linkedin).toHaveAttribute("aria-invalid", "true");
  await linkedin.fill("7");
  await linkedin.press("Enter");
  await expect(slip(page)).toContainText(
    "Chai waits 7 seconds between visits to LinkedIn.",
  );
  await expect
    .poll(
      async () =>
        (await call(page, "/providers")).items.find(
          (item: { id: string }) => item.id === "linkedin",
        ).policy.min_interval_seconds,
    )
    .toBe(7);
  const workspace = await call(page, "/workspace");
  const chai = page.getByRole("region", { name: "This chai" });
  await expect(chai).toContainText(workspace.version);
  await expect(chai).toContainText(String(workspace.schema_version));
  await expect(chai).toContainText("close your laptop at any time");
  await expect(chai.locator("code")).toHaveText([
    "uv run chai stop",
    "uv run chai",
  ]);
  const repository = "https://github.com/FrkAk/chai";
  for (const [name, href] of [
    ["Report a problem", `${repository}/issues/new/choose`],
    ["Ask a question", `${repository}/issues`],
    ["Security", `${repository}/security/policy`],
  ]) {
    const link = chai.getByRole("link", { name });
    await expect(link).toHaveAttribute("href", href);
    await expect(link).toHaveAttribute("target", "_blank");
  }
});

test("the settings with their sheets open have no serious accessibility finding", async ({
  page,
}) => {
  // Axe runs on every state of each theme, which outlasts the default timeout.
  test.setTimeout(90000);
  const check = async () => expect(await findings(page)).toEqual([]);
  for (const theme of themes()) {
    // A fresh load per theme, never a reload with requests in flight.
    await useTheme(page, theme);
    await page.goto("about:blank");
    await go(page, "settings?section=agents");
    await settled(page);
    await check();
    await page.getByRole("button", { name: "New key" }).click();
    await check();
    await page.keyboard.press("Escape");
    await go(page, "settings?section=data");
    await settled(page);
    await check();
    await page.getByRole("button", { name: "Restore a backup" }).click();
    await check();
    await page.keyboard.press("Escape");
    await go(page, "settings?section=account");
    await check();
    await page.getByRole("button", { name: "Change it" }).click();
    await check();
    await page.keyboard.press("Escape");
    await go(page, "settings?section=advanced");
    await settled(page);
    await check();
  }
});

test("AI checks: allow separately, copy the line once, stop and take back", async ({
  page,
  context,
  browserName,
}) => {
  if (browserName === "chromium")
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await showAi(page);
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  const button = (name: string) =>
    checks.getByRole("button", { name, exact: true });
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await expect(button("Make the line")).toHaveCount(0);
  await allowChecks(page);
  const limit = checks.getByLabel("Checks a day");
  await expect(limit).toHaveValue("150");
  await limit.fill("75");
  await button("Save").click();
  await expect(button("Save")).toHaveCount(0);
  await expect(limit).toHaveValue("75");
  await expect
    .poll(async () => (await call(page, "/matching")).daily_limit)
    .toBe(75);
  await button("Make the line").focus();
  await page.keyboard.press("Enter");
  const code = checks.locator("code").filter({ hasText: "CHAI_TOKEN" });
  await expect(code).toBeVisible();
  const line = await code.innerText();
  expect(line).toMatch(
    /^CHAI_URL=https?:\/\/\S+ CHAI_TOKEN=chai_\S+ uv run chai match --watch --notify$/,
  );
  expect(line).toContain(`CHAI_URL=${new URL(page.url()).origin} `);
  await expect(checks).toContainText("shown only once");
  await expect(checks).toContainText("The secret can only check jobs");
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await button("Copy").click();
  if (browserName === "chromium")
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      line,
    );
  // It is gone with the page, and another one can be made.
  await go(page, "settings?section=data");
  await go(page, "settings?section=preparation");
  await expect(button("Make a new line")).toBeVisible();
  await expect(checks).toContainText("Your last line works until");
  await expect(page.getByText(line)).toHaveCount(0);
  const token = (await call(page, "/tokens")).items.find(
    (row: { scope: string }) => row.scope === "matching",
  );
  expect(token.name).toBe("chai match");
  expect(
    Date.parse(token.expires_at) - Date.parse(token.created_at),
  ).toBeCloseTo(90 * 86400000, -3);
  await button("Turn off").click();
  await expect(button("Turn on")).toBeVisible();
  expect((await call(page, "/matching")).enabled).toBe(false);
  await button("Take back permission").click();
  await expect(button("Take back permission")).toHaveCount(0);
  await expect
    .poll(async () => (await call(page, "/matching")).harness)
    .toBeNull();
});

test("AI checks: read again after a version conflict and a lost reply", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  const allow = await readWhatGoes(page);
  await expect(allow).toBeVisible();
  await call(page, "/matching", "PATCH", {
    expected_version: 0,
    daily_limit: 25,
  });
  const held = Promise.withResolvers<void>();
  const release = Promise.withResolvers<void>();
  await page.route("**/api/v1/matching", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    held.resolve();
    await release.promise;
    await route.fulfill({ response });
  });
  await allow.focus();
  await page.keyboard.press("Enter");
  await expect(slip(page)).toContainText("This changed in another window");
  const sheet = whatGoes(page);
  const reading = sheet.getByRole("button", { name: "Reading settings" });
  await held.promise;
  await page.keyboard.press("Tab");
  await expect(reading).toBeVisible();
  await expect(reading).toBeFocused();
  await expect(reading).toBeDisabled();
  await page.keyboard.press("Enter");
  await expect(reading).toBeFocused();
  release.resolve();
  const again = sheet.getByRole("button", { name: "Read it again" });
  await expect(again).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(sheet).toContainText("25 checks a day");
  await page.route("**/api/v1/matching", async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    await route.fetch();
    await route.abort();
  });
  await allow.click();
  await expect(slip(page)).toContainText("Chai did not answer");
  await expect(
    page.getByRole("button", { name: "Turn off", exact: true }),
  ).toBeVisible();
});

const states = {
  off: "Let it check new jobs",
  account_changed: "Claude Code does not show the sign-in you allowed",
  not_allowed: "Checking waits for your permission",
  providers_closed: "This is a demo",
  recovery_required: "Checking waits for you",
  automation_paused: "All checks are paused",
  search_not_described: "Chai does not know what you look for",
  no_runner: "Checking does not run yet",
  starting: "Checking starts now",
  helper_failed: "Checking stopped several times",
  helper_busy: "Another chai on this computer uses Claude Code",
  judging: "Checking new jobs",
  nothing_waiting: "No jobs are waiting for a check",
  daily_limit: "Your limit of 150 checks a day is reached",
  pending_login: "Claude Code is signed out",
  pending_quota: "The limit of your plan is reached",
  model_unavailable: "Your account does not have this model",
  cli_missing: "Chai did not find Claude Code",
  failed: "The last check did not work",
  retry_later: "Some jobs could not be checked yet",
  settling: "Checking waits for your changes",
} as const;
const links: Partial<Record<keyof typeof states, string>> = {
  search_not_described: "#preferences",
  automation_paused: "#sources",
  cli_missing: "https://code.claude.com/docs/en/setup",
  helper_failed: "https://github.com/FrkAk/chai/issues/new/choose",
};
for (const state of Object.keys(states) as (keyof typeof states)[]) {
  test(`AI checks show the next step for ${state}`, async ({ page }) => {
    await showAi(page, { claude: program() });
    await showChecks(page, state);
    await go(page, "settings?section=preparation");
    const checks = checksOf(page);
    const box = checks.locator(".ch-trouble");
    await expect(state === "off" ? checks : statusOf(page)).toContainText(
      states[state],
    );
    await settled(page);
    await expect(box).toHaveCount(state === "off" ? 0 : 1);
    await expect(
      checks.getByRole("button", { name: "Turn off", exact: true }),
    ).toHaveCount(state === "off" ? 0 : 1);
    // The line and its secret belong to a chai that cannot check by itself.
    await expect(
      checks.getByRole("button", { name: "Make the line" }),
    ).toHaveCount(state === "no_runner" ? 1 : 0);
    if (state !== "no_runner")
      await expect(checks).not.toContainText(/token|secret/i);
    await expect(checks.getByText("claude auth login")).toHaveCount(
      state === "pending_login" ? 1 : 0,
    );
    const link = links[state];
    if (link) await expect(box.getByRole("link")).toHaveAttribute("href", link);
    else await expect(box.getByRole("link")).toHaveCount(0);
    if (state === "judging") {
      await expect(box).toContainText(
        "12 are waiting. Chai counts 34 checks against your limit for the last 24 hours.",
      );
      expect(await findings(page)).toEqual([]);
    }
    await fitsViewport(page);
  });
}

test("AI checks wait after a Codex warning until Try again", async ({
  page,
}) => {
  await showAi(page, { codex: program() });
  await page.goto("/");
  await call(page, "/matching", "PATCH", {
    ...grant,
    provider: "codex",
    agreed: await agreed(page, "codex"),
  });
  const { token } = await call(page, "/tokens", "POST", {
    kind: "agent",
    scope: "matching",
    name: "Example checks",
  });
  const { permission } = await call(page, "/matching/next", "POST", {}, token);
  await call(
    page,
    "/matching/report",
    "POST",
    { harness: "codex", state: "codex_warning", permission },
    token,
  );
  await page.goto("about:blank");
  await go(page, "settings?section=preparation");
  await expect(statusOf(page)).toContainText("Codex reported a warning");
  await expect(statusOf(page)).toContainText("Chai saved no new answer.");
  await expect(statusOf(page)).toContainText("Check your Codex settings");
  await fitsViewport(page);
  await checksOf(page)
    .getByRole("button", { name: "Try again" })
    .press("Enter");
  await expect(statusOf(page)).toContainText("Checking new jobs");
  await expect(statusOf(page)).toBeFocused();
  expect((await call(page, "/matching/next", "POST", {}, token)).wait).toBe(
    "check_cli",
  );
});

test("AI checks: a job being read comes before the state", async ({ page }) => {
  await showAi(page, { claude: program() });
  await showChecks(page, "retry_later", { checking: true });
  await go(page, "settings?section=preparation");
  await expect(statusOf(page)).toContainText("Checking a job now");
});

for (const late of [false, true])
  test(`AI checks: Try again and Look again wake the checks${late ? ", also when it is drawn late" : ""}`, async ({
    page,
  }) => {
    if (late) await drawLate(page);
    await showAi(page, { claude: program() });
    const data = await showChecks(page, "helper_failed");
    // Neither waits for the program to say how much of its plan is used.
    await page.route("**/api/v1/ai/plan?*", () => {});
    let woken = 0;
    await page.route("**/api/v1/matching/retry", (route) => {
      woken += 1;
      data.state = "starting";
      return route.fulfill({ json: data });
    });
    await go(page, "settings?section=preparation");
    const status = statusOf(page);
    await checksOf(page)
      .getByRole("button", { name: "Try again" })
      .press("Enter");
    await expect(status).toContainText("Checking starts now");
    await expect(status).toBeFocused();
    expect(woken).toBe(1);

    // What is starting, or waits for a sign-in, is read again within seconds.
    data.state = "pending_login";
    await expect(status).toContainText("signed out", { timeout: 8_000 });
    await page.getByRole("button", { name: "Look again" }).press("Enter");
    await expect(status).toContainText("Checking starts now");
    await expect(status).toBeFocused();
    expect(woken).toBe(2);
    await expect(slip(page)).toContainText("Signed in: Claude Code.");
  });

test("AI checks refresh only while the page is visible", async ({ page }) => {
  await page.clock.install();
  let reads = 0;
  await page.route("**/api/v1/matching", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    await route.fulfill({
      response,
      json: {
        ...json,
        enabled: true,
        harness: "claude",
        account: "reader@example.org",
        state: "judging",
        waiting: ++reads,
      },
    });
  });
  const status = statusOf(page);
  await showAi(page);
  await go(page, "settings?section=preparation");
  await expect(status).toContainText("1 is waiting");
  await poll(page);
  await expect(status).toContainText("2 are waiting");
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      value: "hidden",
    });
    window.dispatchEvent(new Event("visibilitychange"));
  });
  await poll(page);
  await settled(page);
  expect(reads).toBe(2);
  await page.evaluate(() => {
    Reflect.deleteProperty(document, "visibilityState");
    window.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(status).toContainText("3 are waiting");
});

test("AI checks: a failed refresh keeps the line that is shown once, and Turn off", async ({
  page,
}) => {
  await page.clock.install();
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await allowChecks(page);
  await page.getByRole("button", { name: "Make the line" }).click();
  const line = page.getByText("CHAI_TOKEN=");
  await expect(line).toBeVisible();
  await page.route("**/api/v1/matching", (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  await poll(page);
  await expect(page.getByText("Could not load how it stands now")).toBeVisible({
    timeout: 10000,
  });
  await expect(statusOf(page)).toHaveText("How it stands now is not known");
  await expect(line).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Turn off", exact: true }),
  ).toBeVisible();
});

test("AI checks: turn on with the displayed limit, keep what is typed, and the focus", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  const checks = checksOf(page);
  const button = (name: string) =>
    checks.getByRole("button", { name, exact: true });
  await allowChecks(page);
  await expect(button("Turn off")).toBeFocused();
  const limit = checks.getByLabel("Checks a day");
  await limit.fill("25");
  await button("Turn off").press("Enter");
  await expect(button("Turn on")).toBeEnabled();
  await expect(statusOf(page)).toBeFocused();
  await expect(statusOf(page)).toContainText("Checking is off");
  await expect(limit).toHaveValue("25");
  await button("Turn on").press("Enter");
  await expect(button("Turn off")).toBeFocused();
  expect((await call(page, "/matching")).daily_limit).toBe(25);
  await expect(button("Save")).toHaveCount(0);
  await button("Take back permission").press("Enter");
  await expect(button("Take back permission")).toHaveCount(0);
  await page.keyboard.press("Enter");
  await settled(page);
  expect((await call(page, "/matching")).harness).toBeNull();
});

test("AI checks: a conflict says Turn off did not take effect and keeps a draft", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  await allowChecks(page);
  const stop = page.getByRole("button", { name: "Turn off", exact: true });
  await expect(stop).toBeVisible();
  await page.getByLabel("Checks a day").fill("20");
  await call(page, "/matching", "PATCH", {
    expected_version: 1,
    daily_limit: 75,
  });
  // A newer version of the checks gets a new button.
  await stop.evaluate((button) => button.setAttribute("data-old", ""));
  await stop.click();
  await expect(slip(page)).toContainText(
    "checking was not turned off. If it is still on, press Turn off again.",
  );
  await expect(page.locator("[data-old]")).toHaveCount(0);
  await expect(stop).toBeVisible();
  await expect(page.getByLabel("Checks a day")).toHaveValue("20");
  await settled(page);
  await stop.click();
  await expect(
    page.getByRole("button", { name: "Turn on", exact: true }),
  ).toBeVisible();
  expect((await call(page, "/matching")).enabled).toBe(false);
});

test("AI checks: a model whose name cannot be right is not saved, and never blocks Turn off", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await allowChecks(page);
  const checks = checksOf(page);
  const stop = checks.getByRole("button", { name: "Turn off", exact: true });
  await expect(stop).toBeVisible();
  await checks
    .getByLabel("Model for Checking new jobs, Codex")
    .selectOption("Another one…");
  const model = checks.getByLabel("Name of the model");
  for (const name of ["", "bad name"]) {
    await model.fill(name);
    await checks.getByRole("button", { name: "Save" }).click();
    await expect(model).toBeFocused();
  }
  expect((await call(page, "/matching")).models.codex).toBeNull();
  await stop.click();
  await expect(
    checks.getByRole("button", { name: "Turn on", exact: true }),
  ).toBeVisible();
  await expect(model).toHaveValue("bad name");
});

test("AI checks: offline Turn off is reported and never queued", async ({
  page,
  context,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await allowChecks(page);
  const stop = page.getByRole("button", { name: "Turn off", exact: true });
  await expect(stop).toBeEnabled();
  await settled(page);
  await context.setOffline(true);
  try {
    await stop.click();
    await expect(slip(page)).toContainText("Chai did not answer");
    await expect(stop).toBeEnabled();
  } finally {
    await context.setOffline(false);
  }
  await expect(stop).toBeVisible();
  expect((await call(page, "/matching")).enabled).toBe(true);
});

test("AI checks: a stale tab cannot replace another account or the limit", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page),
    account: "other@example.org",
    daily_limit: 10,
  });
  await (await readWhatGoes(page)).click();
  await expect(slip(page)).toContainText("This changed in another window");
  await expect(checksOf(page)).toContainText("other@example.org");
  await expect(page.getByRole("radio", { name: /^Codex/ })).toBeChecked();
  expect(await call(page, "/matching")).toMatchObject({
    version: 1,
    harness: "claude",
    account: "other@example.org",
    daily_limit: 10,
  });
});

test("AI checks: without an account nothing can be allowed, and once it shows chai asks", async ({
  page,
}) => {
  await page.clock.install();
  const shown = await showAi(page, {
    codex: program("signed_in", { account: null, plan: null }),
  });
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  await expect(yourAi(page)).toContainText(
    "Signed in. Codex does not show with which account",
  );
  await expect(checks).not.toContainText("signed out");
  await expect(checks).toContainText(
    "Chai cannot see which account Codex is signed in with",
  );
  await expect(checks).toContainText(
    "So it checks no jobs with it. Update Codex or sign in again, then look again.",
  );
  await expect(checks).toContainText("codex login");
  await expect(
    checks.getByRole("button", { name: "See what goes" }),
  ).toHaveCount(0);
  expect(await findings(page)).toEqual([]);
  // It may only be slow this time: then signing in again would not help.
  shown.codex.account_unanswered = true;
  await comeBack(page);
  await expect(yourAi(page)).toContainText(
    "Signed in. Codex did not say with which account",
  );
  await expect(checks).toContainText("It may be busy. Look again in a moment.");
  await expect(checks).not.toContainText("codex login");
  Object.assign(shown.codex, {
    account: "reader@example.org",
    account_unanswered: false,
  });
  await comeBack(page);
  await allowChecks(page);
  await expect(checks).toContainText("Codex knows your background");
  expect((await call(page, "/matching")).account).toBe("reader@example.org");
});

test("AI offers to check jobs with the saved model until I ask once", async ({
  page,
}) => {
  await showAi(page, { codex: program() });
  await go(page, "settings?section=preparation");
  const ads = [await job(page, "Painter"), await job(page, "Baker")];
  await judge(
    page,
    ads.map((job) => ({
      job,
      verdict: "maybe",
      reason: "The ad names Zurich.",
      quotes: ["a small team in Zurich"],
    })),
    "codex gpt-6.1-terra",
  );
  await call(page, "/matching", "PATCH", {
    ...grant,
    daily_limit: 1,
    provider: "codex",
    agreed: await agreed(page, "codex"),
  });
  await page.reload();
  const models = page.getByRole("region", { name: "Model and effort" });
  await expect(
    models.getByText("Other harnesses on this computer"),
  ).toHaveCount(0);
  const button = models.getByRole("button", { name: "Check again" });
  await models
    .getByLabel("Model for Checking new jobs, Codex")
    .selectOption("Sol");
  await expect(button).toHaveCount(0);
  await models.getByRole("button", { name: "Save" }).click();
  await expect(models).toContainText("Check 2 jobs again with Sol?");
  await expect(models).toContainText("Some checks will have to wait.");
  await expect(models).toContainText(
    "Ads older than 14 days drop out of the queue.",
  );
  await call(page, "/jobs/bulk", "POST", {
    action: "dismissed",
    items: [{ id: ads[0].id, expected_version: ads[0].version }],
  });
  await button.click();
  await expect(slip(page)).toContainText("The jobs or the model changed.");
  await page.reload();
  await expect(models).toContainText("Check 1 job again with Sol?");
  const before = await call(page, "/matching");
  await page.reload();
  await button.press("Enter");
  await expect(button).toHaveCount(0);
  await expect(slip(page)).toContainText("Added 1 job to check again.");
  expect((await call(page, "/matching")).waiting).toBe(before.waiting + 1);
  await page.reload();
  await expect(models).toBeVisible();
  await expect(button).toHaveCount(0);
});

test("the chosen harness stays first when it is signed out", async ({
  page,
}) => {
  await showAi(page, { claude: program(), codex: program("signed_out") });
  await showChecks(page, "pending_login", { harness: "codex" });
  await go(page, "settings?section=preparation");
  const models = page.getByRole("region", { name: "Model and effort" });
  await expect(
    models.getByLabel("Model for Checking new jobs, Codex"),
  ).toBeVisible();
  await expect(
    models.getByLabel("Model for Everything else, Codex"),
  ).toBeVisible();
  await models
    .getByText("Other harnesses on this computer", { exact: true })
    .press("Enter");
  await expect(
    models.getByRole("columnheader", { name: "Claude Code" }),
  ).toBeVisible();
});

test("choices for new jobs survive reload without allowing a harness", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  const model = checks.getByLabel("Model for Checking new jobs, Claude Code");
  await model.selectOption("Opus");
  await checks
    .getByLabel("Effort for Checking new jobs, Codex")
    .selectOption("Low");
  await checks.getByRole("button", { name: "Save" }).click();
  await expect(slip(page)).toContainText("Kept.");
  await page.reload();
  await expect(model).toHaveValue("opus");
  expect(await call(page, "/matching")).toMatchObject({
    enabled: false,
    harness: null,
    models: { claude: "opus" },
    efforts: { codex: "low" },
  });
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  const allow = await readWhatGoes(page);
  await expect(whatGoes(page)).toContainText("Opus");
  await allow.click();
  await expect(checks.getByLabel("Checks a day")).toBeVisible();
  await expect(model).toHaveValue("opus");
});

test("AI checks: another AI keeps the limit but not the model", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  await page.getByRole("radio", { name: /^Claude Code/ }).check();
  await allowChecks(page);
  await checks.getByLabel("Checks a day").fill("20");
  await checks.getByRole("button", { name: "Save" }).click();
  await checks
    .getByLabel("Model for Checking new jobs, Claude Code")
    .selectOption("Opus");
  await checks.getByRole("button", { name: "Save" }).click();
  await expect(slip(page)).toContainText(
    "Kept. The next check uses Opus with medium effort.",
  );
  await checks.getByRole("button", { name: "Change" }).click();
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await readWhatGoes(page);
  await expect(whatGoes(page)).toContainText("20 checks a day");
  await page.keyboard.press("Escape");
  await allowChecks(page);
  await expect(checks.getByLabel("Checks a day")).toHaveValue("20");
  const terra = checks.getByLabel("Model for Checking new jobs, Codex");
  await expect(terra).toHaveValue("");
  await expect(terra.locator("option")).toHaveText([
    "Terra, chai’s choice",
    "Luna",
    "Terra",
    "Sol",
    "Astra",
    "Another one…",
  ]);
  expect(await call(page, "/matching")).toMatchObject({
    daily_limit: 20,
    models: { claude: "opus", codex: null, antigravity: null },
  });
});

test("AI: a model and an effort are kept for each kind of work", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page),
  });
  await page.reload();
  const checks = checksOf(page);
  const choice = (name: string) => checks.getByRole("combobox", { name });
  const save = checks.getByRole("button", { name: "Save" });
  const model = choice("Model for Checking new jobs, Claude Code");
  await expect(model.locator("option:checked")).toHaveText(
    "Sonnet, chai’s choice",
  );
  await expect(save).toHaveCount(0);
  await model.selectOption("Sonnet");
  await choice("Effort for Checking new jobs, Claude Code").selectOption("Low");
  await choice("Model for Everything else, Claude Code").selectOption("Opus");
  await choice("Effort for Everything else, Claude Code").selectOption("High");
  const fold = checks.getByText("Other harnesses on this computer", {
    exact: true,
  });
  const work = "CVs, skills, chat and search suggestions";
  const codex = choice(`Model for ${work}, Codex`);
  await expect(fold).toBeVisible();
  await expect(codex).toBeHidden();
  await fold.press("Enter");
  await expect(codex.locator("option:checked")).toHaveText(
    "Sol, chai’s choice",
  );
  await expect(
    choice(`Effort for ${work}, Codex`).locator("option:checked"),
  ).toHaveText("Medium, chai’s choice");
  await codex.selectOption("Another one…");
  const named = checks.getByLabel("Name of the model");
  const unsaved = checks.getByText(
    "Other harnesses on this computer (unsaved changes)",
    { exact: true },
  );
  await unsaved.press("Enter");
  await expect(named).toBeHidden();
  await save.click();
  await expect(named).toBeFocused();
  await named.fill("example-model");
  expect(await findings(page)).toEqual([]);
  await fitsViewport(page);
  await unsaved.press("Enter");
  await expect(named).toBeHidden();
  await save.click();
  await expect(slip(page)).toContainText(
    "Kept. The next check uses Sonnet with low effort.",
  );
  await expect(save).toHaveCount(0);
  expect(await call(page, "/matching")).toMatchObject({
    enabled: true,
    models: { claude: "sonnet", codex: null, antigravity: null },
    efforts: { claude: "low", codex: null, antigravity: null },
  });
  expect(await call(page, "/preparation")).toMatchObject({
    harness: null,
    models: { claude: "opus", codex: "example-model", antigravity: null },
    efforts: { claude: "high", codex: null, antigravity: null },
  });

  // A name that is not in the list is shown, never as chai’s choice.
  await page.reload();
  await fold.press("Enter");
  await expect(codex.locator("option:checked")).toHaveText("Another one…");
  await expect(named).toHaveValue("example-model");
  await codex.selectOption("Sol, chai’s choice");
  await save.click();
  await expect(slip(page)).toHaveText(/^Kept\./);
  await expect(save).toHaveCount(0);
  expect((await call(page, "/preparation")).models.codex).toBeNull();
});

test("AI: what is chosen and not saved stays while another AI is looked at, and only the change is sent", async ({
  page,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await call(page, "/matching", "PATCH", {
    ...grant,
    agreed: await agreed(page),
  });
  await page.reload();
  const checks = checksOf(page);
  await checks
    .getByText("Other harnesses on this computer", { exact: true })
    .press("Enter");
  const effort = checks.getByLabel(
    "Effort for CVs, skills, chat and search suggestions, Codex",
  );
  await effort.selectOption("High");
  await checks.getByRole("button", { name: "Change" }).click();
  await expect(effort).toHaveValue("high");
  await checks.getByRole("button", { name: "Not now" }).click();
  await expect(effort).toHaveValue("high");
  await checks.getByRole("button", { name: "Take back permission" }).click();
  // Save cannot be pressed until this is kept.
  await expect(slip(page)).toContainText("Permission for job checks is taken");
  await expect(
    checks.getByRole("heading", { name: "Let it check new jobs" }),
  ).toHaveCount(0);
  await expect(
    checks.getByLabel("Effort for Everything else, Codex"),
  ).toHaveValue("high");

  const sent = page.waitForRequest(
    (request) =>
      request.method() === "PATCH" && request.url().endsWith("/preparation"),
  );
  await checks.getByRole("button", { name: "Save" }).press("Enter");
  expect((await sent).postDataJSON()).toEqual({
    provider: "codex",
    effort: "high",
    expected_version: 0,
  });
});

for (const [what, status, words] of [
  [
    "is refused",
    409,
    "Kept for new jobs. The rest is not kept: it changed in another window. Look at it and try again.",
  ],
  [
    "gets no answer",
    503,
    "Kept for new jobs. Chai did not answer for the rest. Look how it stands before you press again.",
  ],
] as const)
  test(`AI: when the second of two choices ${what}, the page says that the first is kept`, async ({
    page,
  }) => {
    await showAi(page);
    await go(page, "settings?section=preparation");
    await call(page, "/matching", "PATCH", {
      ...grant,
      agreed: await agreed(page),
    });
    await page.reload();
    await page.route("**/api/v1/preparation", (route) =>
      route.request().method() === "PATCH"
        ? route.fulfill({
            status,
            json: { error: { code: "conflict", message: "" } },
          })
        : route.fallback(),
    );
    const checks = checksOf(page);
    const [first, second] = ["Checking new jobs", "Everything else"].map(
      (name) => checks.getByLabel(`Model for ${name}, Claude Code`),
    );
    await first.selectOption("Sonnet");
    await second.selectOption("Opus");
    await checks.getByRole("button", { name: "Save" }).click();
    await expect(slip(page)).toContainText(words);
    await expect(second).toHaveValue("opus");
    expect((await call(page, "/matching")).models.claude).toBe("sonnet");
  });

test("AI: a choice of model is taken back, and kept when it changed elsewhere", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await go(page, "settings?section=preparation");
  const checks = checksOf(page);
  const model = checks.getByLabel("Model for Everything else, Claude Code");
  const save = checks.getByRole("button", { name: "Save" });
  await model.selectOption("Opus");
  await checks.getByRole("button", { name: "Leave it as it was" }).click();
  await expect(model).toHaveValue("");
  await expect(save).toHaveCount(0);
  await expect(
    checks.getByRole("heading", { name: "Model and effort" }),
  ).toBeFocused();

  await model.selectOption("Fable");
  const { version } = await call(page, "/preparation", "PATCH", {
    provider: "claude",
    effort: "low",
  });
  await save.click();
  await expect(slip(page)).toContainText("This changed in another window");
  await expect(model).toHaveValue("fable");
  expect(await call(page, "/preparation")).toMatchObject({
    version,
    models: { claude: null },
  });
  await save.press("Enter");
  await expect(save).toHaveCount(0);
  await expect
    .poll(async () => (await call(page, "/preparation")).models.claude)
    .toBe("fable");
});

test("AI checks: a double click cannot undo Turn off", async ({ page }) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await allowChecks(page);
  await page.getByRole("button", { name: "Turn off", exact: true }).click();
  const turnOn = page.getByRole("button", { name: "Turn on", exact: true });
  await expect(turnOn).toBeEnabled();
  // Deliver the second click after the first write has changed the button.
  await turnOn.dispatchEvent("click", { detail: 2 });
  await settled(page);
  expect((await call(page, "/matching")).enabled).toBe(false);
  await expect(turnOn).toBeEnabled();
});

test("AI checks: remote HTTP offers the local dashboard instead of a command", async ({
  page,
  baseURL,
}) => {
  await showAi(page);
  await go(page, "settings?section=preparation");
  await page.getByRole("radio", { name: /^Codex/ }).check();
  await allowChecks(page);
  await expect(
    page.getByRole("button", { name: "Make the line" }),
  ).toBeVisible();
  // Give the synthetic dashboard a remote address while serving every read locally.
  await page.route("http://chai.example.test/**", async (route) => {
    const { pathname, search } = new URL(route.request().url());
    if (pathname === "/api/v1/ai") return route.fallback();
    const response = await page.request.get(baseURL + pathname + search);
    await route.fulfill({ response });
  });
  await page.goto("http://chai.example.test/#settings?section=preparation");
  const checks = checksOf(page);
  await expect(checks).toContainText("https");
  await expect(checks).toContainText("on the computer where it runs");
  await expect(checks.getByRole("button", { name: /line/ })).toHaveCount(0);
  // Reads that are still on their way end with the test.
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("AI usage is empty before the first run", async ({ page }) => {
  await go(page, "settings?section=preparation");
  await expect(
    page.getByRole("region", { name: "What chai used" }),
  ).toContainText("Nothing yet.");
});

test("AI usage distinguishes an unreported run from zero tokens", async ({
  page,
}) => {
  const today = { runs: 1, tokens: 0, cached_input_tokens: 0, unreported: 0 };
  const total = { today, week: { ...today, runs: 2, unreported: 1 } };
  await page.route("**/api/v1/ai/usage", (route) =>
    route.fulfill({
      json: {
        programs: [{ program: "codex", total, work: { read_cv: total } }],
      },
    }),
  );
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "What chai used" });
  await expect(section).toContainText("1 run, 0 tokens");
  await expect(section).toContainText(
    "1 run did not say how many tokens it took. It is missing in the numbers.",
  );
});

test("AI usage shows the totals first and keeps both periods on a phone", async ({
  page,
}) => {
  await showUsage(page);
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "What chai used" });
  const table = section.getByRole("table", { name: "Claude Code" });
  const total = table.getByRole("row").filter({ hasText: "Total" });
  await expect(total.getByRole("cell")).toHaveText([
    "1 run, 960 tokens",
    "12 runs, about 240,000 tokens",
  ]);
  await expect(table.getByRole("rowheader")).toHaveText([
    "Total",
    "Checking new jobs",
    "Making a CV",
  ]);
  await expect(section).toContainText(
    "About 180,000 of these tokens it had read shortly before.",
  );
  await expect(
    section.getByRole("table", { name: "Antigravity" }),
  ).toContainText("Chat about an application");
  await expect(section.getByRole("table", { name: "Codex" })).toContainText(
    "tokens unknown",
  );
  await expect(section).toContainText(
    "2 runs did not say how many tokens they took. They are missing in the numbers.",
  );
  await fitsViewport(page);
});

/** The part that says how full the plan is, whoever used it. */
const planOf = (page: Page) =>
  page.getByRole("region", { name: "How much of the plan is used" });
/** Two limits that hold no checks, as the program and as the checks know them. */
const NOON = new Date(2026, 11, 22, 12, 0);
const CALM = [
  { limit: HELD.short!, used: 12, until: new Date(2026, 11, 22, 18) },
  { limit: HELD.long!, used: 41, until: new Date(2026, 11, 26, 9) },
].map(({ limit, used, until }) => ({
  window: {
    minutes: limit.minutes!,
    used_percent: used,
    resets_at: until.toISOString(),
  },
  limit: {
    ...limit,
    asks: false,
    holds: false,
    until: until.toISOString(),
    used_percent: used,
  },
}));
const [short, long] = CALM.map(({ limit }) => limit);
const windows = CALM.map(({ window }) => window);

test("how full the plan is stands before what chai used, from one question", async ({
  page,
}) => {
  await page.clock.install({ time: NOON });
  await showAi(page, { claude: program() });
  await showChecks(page, "judging", { plan: { held_by: null, short, long } });
  await showUsage(page);
  const reads = await showPlan(page, windows, [], NOON);
  await go(page, "settings?section=preparation");
  await expect(planOf(page).getByRole("listitem")).toHaveText([
    "5 hours: 12% used, until 18:00",
    "Week: 41% used, until Saturday at 09:00",
  ]);
  await expect(planOf(page).getByRole("paragraph")).toHaveText([
    "Claude Code counts everything you do on this account, not only what chai asks for.",
    "Automatic checks stop at 30% of the 5 hours, at 60% of the week, and at 85% of each, unless you press Go on.",
    "Read at 12:00. Chai asks at most every 15 minutes.",
  ]);
  const headings = page.getByRole("main").getByRole("heading", { level: 2 });
  // Right below who is allowed, before what can be chosen.
  await expect
    .poll(async () => (await headings.allTextContents()).slice(0, 3))
    .toEqual([
      "How much of the plan is used",
      "What chai used",
      "Model and effort",
    ]);
  // The header shows the same answer, and nobody asked twice.
  await expect(page.locator(".ai-now > button")).toHaveAccessibleName(
    /5 hours: 12% used, until 18:00/,
  );
  expect(reads).toEqual(["claude"]);

  for (const theme of themes()) {
    await useTheme(page, theme);
    expect(await findings(page)).toEqual([]);
  }
  if (isPhone(page)) return;
  for (const size of ["", "font-size: 24px !important;"]) {
    await page.evaluate((size) => {
      const more = new CSSStyleSheet();
      more.replaceSync(
        `main * { ${size} line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important }`,
      );
      document.adoptedStyleSheets = [more];
    }, size);
    for (const width of [320, 390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const { left, right } = await planOf(page).evaluate((part) => {
        const boxes = [...part.querySelectorAll("*")].map((inner) => {
          const words = document.createRange();
          words.selectNodeContents(inner);
          return words.getBoundingClientRect();
        });
        return {
          left: Math.min(...boxes.map((box) => box.left)),
          right: Math.max(...boxes.map((box) => box.right)),
        };
      });
      expect(left, `${width}px`).toBeGreaterThanOrEqual(0);
      expect(right, `${width}px`).toBeLessThanOrEqual(width);
    }
  }
});

test("how full the plan is: asked, not answered, and answered after Try again", async ({
  page,
}) => {
  await page.clock.install({ time: NOON });
  await showAi(page, { claude: program() });
  await showChecks(page, "judging");
  let answer = () => {};
  const late = new Promise<void>((resolve) => (answer = resolve));
  await showPlan(page, windows);
  let fails = true;
  await page.route("**/api/v1/ai/plan?*", async (route) => {
    await late;
    return fails ? route.fulfill({ status: 500 }) : route.fallback();
  });
  await go(page, "settings?section=preparation");
  await page.clock.runFor(2_000);
  await expect(planOf(page).getByRole("status")).toHaveText(
    "Asking Claude Code.",
  );
  answer();
  await expect(planOf(page)).toContainText("Could not read the plan");
  await expect(planOf(page).getByRole("listitem")).toHaveCount(0);
  fails = false;
  await planOf(page).getByRole("button", { name: "Try again" }).click();
  await expect(planOf(page).getByRole("listitem")).toHaveCount(2);
});

test("how full the plan is: numbers of the checks say so when the plan cannot be read", async ({
  page,
}) => {
  await page.clock.install({ time: NOON });
  await showAi(page, { claude: program() });
  const checks = await showChecks(page, "judging", {
    plan: { held_by: null, short, long },
  });
  await page.route("**/api/v1/ai/plan?*", (route) =>
    route.fulfill({ status: 500 }),
  );
  await go(page, "settings?section=preparation");
  await expect(planOf(page)).toContainText(
    "These are the last numbers the job checks know.",
  );
  await expect(planOf(page).getByRole("listitem")).toHaveCount(2);

  // Two limits of which nothing is known are one thing to say.
  const unknown = { used_percent: null, minutes: null, until: null };
  checks.plan!.short = { ...short, ...unknown };
  checks.plan!.long = { ...long, ...unknown };
  await page.reload();
  await expect(planOf(page)).toContainText("Chai did not answer.");
  await expect(planOf(page).getByRole("listitem")).toHaveText([
    "Limit not known",
  ]);
});

for (const state of ["off", "nothing_waiting"] as const)
  test(`how full the plan is: another account has no numbers yet, with checks ${state}`, async ({
    page,
  }) => {
    await page.clock.install({ time: NOON });
    const account = "second@example.org";
    await showAi(page, { claude: program("signed_in", { account }) });
    await showChecks(page, state, {
      account: "reader@example.org",
      harness: "claude",
      plan: { held_by: null, short, long },
    });
    await showPlan(page, windows);
    await go(page, "settings?section=preparation");
    await expect(page.getByRole("main")).toContainText(account);
    await expect(planOf(page).getByRole("paragraph")).toHaveText([
      "Chai asks for this again once you allow the new account.",
    ]);
    await expect(planOf(page).getByRole("listitem")).toHaveCount(0);
  });

test("how full the plan is: nobody is asked before job checks are allowed", async ({
  page,
}) => {
  await showAi(page, { claude: program() });
  await showChecks(page, "off");
  const reads = await showPlan(page, windows);
  await go(page, "settings?section=preparation");
  await expect(planOf(page)).toContainText(
    "Chai asks for this once you allow job checks.",
  );
  expect(reads).toEqual([]);
});

test("Antigravity names what starts with each job check before the owner allows it", async ({
  page,
}) => {
  await showAi(page, {
    claude: program(),
    codex: program("signed_in", { cleanup_warning: true }),
    antigravity: antigravity({ cleanup_warning: true }),
  });
  await go(page, "settings?section=preparation");
  await expect(yourAi(page).getByRole("radio")).toHaveCount(4);
  await expect(page.getByText(/conversation may still be in/)).toHaveText([
    "A conversation may still be in Codex’s history on this computer.",
    "A conversation may still be in Antigravity’s history on this computer.",
  ]);
  await page.getByRole("radio", { name: /^Codex/ }).press("ArrowDown");
  await expect(page.getByRole("radio", { name: /^Antigravity/ })).toBeChecked();
  const allow = await readWhatGoes(page);
  const sheet = whatGoes(page);
  await expect(sheet).toContainText("Goes to Google");
  await expect(
    sheet.getByText(/Google stores what Antigravity gets/),
  ).toHaveCount(1);
  await expect(sheet).toContainText(
    "hook “BeforeTool”, tool server “Notes” and plugin “Calendar”",
  );
  await expect(sheet).toContainText(
    "Each check uses Gemini Helium (Medium) and counts",
  );
  await fitsViewport(page);
  const sent = page.waitForRequest(
    (r) => r.method() === "PATCH" && r.url().endsWith("/matching"),
  );
  await page.route("**/api/v1/matching", (route) =>
    route.request().method() === "PATCH" ? route.abort() : route.fallback(),
  );
  await allow.press("Enter");
  expect((await sent).postDataJSON()).toMatchObject({
    provider: "antigravity",
    login_version: "a".repeat(64),
    agreed: { model: "gemini-helium-medium", effort: null },
  });
});

test("Turn on shows what starts with Antigravity even when the email is unchanged", async ({
  page,
}) => {
  const current = antigravity({
    login_version: "b".repeat(64),
    startup: { hooks: ["AfterTool"], servers: [], plugins: [] },
  });
  await showAi(page, { antigravity: current });
  await showChecks(page, "off", {
    harness: "antigravity",
    account: current.account,
    background: true,
  });
  await go(page, "settings?section=preparation");
  const turnOn = page.getByRole("button", { name: "Turn on", exact: true });
  await expect(turnOn).toBeEnabled();
  await expect(page.getByText(/hook “AfterTool”/)).toBeVisible();
  const sent = page.waitForRequest(
    (r) => r.method() === "PATCH" && r.url().endsWith("/matching"),
  );
  await turnOn.press("Enter");
  expect((await sent).postDataJSON()).toMatchObject({
    allowed: true,
    login_version: current.login_version,
  });
});

test("Antigravity lists labels, keeps a missing choice visible and sends only the model name", async ({
  page,
}) => {
  const programs = await showAi(page, {
    antigravity: antigravity({ models: null }),
  });
  const checks = await showChecks(page, "off");
  checks.models.antigravity = "old-model";
  const changes: unknown[] = [];
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    const body = route.request().postDataJSON();
    changes.push(body);
    checks.models.antigravity = body.model;
    return route.fulfill({ json: checks });
  });
  const models = page.getByRole("region", { name: "Model", exact: true });
  const choice = models.getByLabel("Model for Checking new jobs, Antigravity");
  await go(page, "settings?section=preparation");
  await expect(choice).toHaveValue("old-model");
  await expect(models).not.toContainText("no longer listed");
  programs.antigravity.models = {
    "gemini-helium-medium": "Gemini Helium (Medium)",
  };
  await page.reload();
  await expect(choice).toHaveValue("old-model");
  await expect(models).not.toContainText("no longer listed");
  programs.antigravity = antigravity();
  await page.reload();
  await expect(choice).toHaveValue("old-model");
  await expect(models).toContainText(
    "This model is no longer listed. Choose another.",
  );
  await expect(models.getByRole("combobox")).toHaveCount(2);
  await expect(models).not.toContainText(/effort|Another one/);
  await choice.selectOption({ label: "Gemini Helium (High)" });
  await models.getByRole("button", { name: "Save" }).press("Enter");
  await expect
    .poll(() => changes)
    .toEqual([
      {
        provider: "antigravity",
        model: "gemini-helium-high",
        expected_version: 1,
      },
    ]);
  await fitsViewport(page);
});

test("Antigravity explains how to sign in and when more models may appear", async ({
  page,
}) => {
  const programs = await showAi(page, { antigravity: program("signed_out") });
  await go(page, "settings?section=preparation");
  await expect(page.getByText("agy login")).toBeVisible();
  programs.antigravity = antigravity({
    startup: null,
    models: { "gemini-helium-medium": "Gemini Helium (Medium)" },
  });
  await page.getByRole("button", { name: "Look again" }).press("Enter");
  await expect(
    page.getByText(
      /Other models may appear after you allow Antigravity to check jobs or look up companies/,
    ),
  ).toBeVisible();
  await readWhatGoes(page);
  await expect(whatGoes(page)).toContainText(
    "Chai could not see which hooks, tool servers or plugins start with Antigravity.",
  );
});
