// A phone signed in with a code from Settings, and the list of these devices.
import type { Schema } from "../src/api/client";
import { companyAd, webProfile } from "./company";
import { showWriting } from "./desk";
import { test, expect, type Browser, type Page } from "./fixtures";
import { showProposals } from "./proposals";
import {
  answerAt,
  call,
  comeBack,
  findings,
  fitsViewport,
  go,
  heading,
  isPhone,
  settled,
  syntheticPdf,
} from "./session";
import {
  checkNew,
  HELD,
  program,
  readWhatGoes,
  showAi,
  showChecks,
  turnOn,
} from "./matching";

const PHONE = "http://chai.example.test";
const HINT = /open Settings, then Mobile/;

// A picture may still be on its way when the last assertion passes.
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

/** Settings as somebody sees them who opens chai at an address of its own. */
async function openDevices(page: Page) {
  await page.route("**/api/v1/workspace", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), origin: PHONE },
    });
  });
  await go(page, "settings?section=mobile");
  return page.getByRole("main");
}

/** Another browser, which reaches the same server under another name. */
async function otherDevice(browser: Browser, server: string) {
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    userAgent:
      "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36",
  });
  const page = await context.newPage();
  const asked: string[] = [];
  await page.route(`${PHONE}/**`, async (route) => {
    const { pathname, search } = new URL(route.request().url());
    asked.push(route.request().url());
    const response = await route.fetch({
      url: server + pathname + search,
      headers: { ...route.request().headers(), origin: server },
    });
    await route.fulfill({ response });
  });
  return { page, asked };
}

test("a code from Settings signs a phone in, and Settings signs it out", async ({
  page,
  browser,
  server,
}) => {
  const devices = await openDevices(page);
  await devices.getByRole("button", { name: "New code" }).click();
  const code = await devices.getByText(/^[A-Z2-9]{4}-[A-Z2-9]{4}$/).innerText();
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);

  const { page: phone } = await otherDevice(browser, server.url);
  await phone.goto(PHONE);
  await expect(heading(phone)).toHaveText(/^Chai/);
  await expect(phone.getByLabel("Code")).toBeFocused();
  await expect(phone.getByText(HINT)).toBeVisible();
  await fitsViewport(phone);
  const door = phone.getByRole("button", { name: "Open the door" });
  await door.click();
  await expect(phone.getByRole("alert")).toHaveText(/Type the code\./);
  await phone.getByLabel("Code").fill("WRNG-CODE");
  await door.click();
  await expect(phone.getByRole("alert")).toHaveText(
    /This code does not work\./,
  );
  expect(await findings(phone)).toEqual([]);
  await phone.getByLabel("Code").fill(code);
  await door.click();
  await expect(heading(phone)).toHaveText("Street");

  // Settings notices it by itself, and the code is gone.
  const row = devices.getByRole("listitem");
  await expect(row).toContainText("Android phone");
  await expect(row).toContainText("Signed in today, used today");
  await expect(devices.getByText(code)).toHaveCount(0);

  // The next code waits for its device, whichever other one is signed out meanwhile.
  const next = devices.getByText(/^[A-Z2-9]{4}-[A-Z2-9]{4}$/);
  await devices.getByRole("button", { name: "New code" }).click();
  const { page: tablet } = await otherDevice(browser, server.url);
  await tablet.goto(`${PHONE}/#code=${await next.innerText()}`);
  await expect(row).toHaveCount(2);
  await expect(next).toHaveCount(0);
  await devices.getByRole("button", { name: "New code" }).click();
  await expect(next).toBeVisible();
  const signOut = devices.getByRole("button", {
    name: "Sign out: Android phone",
  });
  await signOut.first().click();
  await expect(row).toHaveCount(1);
  await expect(next).toBeVisible();

  await signOut.click();
  await expect(row).toHaveCount(0);
  for (const device of [phone, tablet]) {
    await device.reload();
    await expect(device.getByLabel("Code")).toBeVisible();
    await device.unrouteAll({ behavior: "ignoreErrors" });
    await device.context().close();
  }
});

test("an address with a code signs in at once and keeps the code to itself", async ({
  page,
  browser,
  server,
}) => {
  const devices = await openDevices(page);
  await devices.getByRole("button", { name: "New code" }).click();
  const code = await devices.getByText(/^[A-Z2-9]{4}-[A-Z2-9]{4}$/).innerText();

  const { page: phone, asked } = await otherDevice(browser, server.url);
  await phone.goto(`${PHONE}/#code=${code}`);
  await expect(heading(phone)).toHaveText("Street");
  expect(phone.url()).not.toContain(code);
  expect(asked.filter((url) => url.includes(code))).toEqual([]);

  // Opened again, the old address leads to Street and does not stay either.
  await phone.goto("about:blank");
  await phone.goto(`${PHONE}/#code=${code}`);
  await expect(heading(phone)).toHaveText("Street");
  await expect(phone).toHaveURL(/#today$/);

  // Somebody without a sign-in learns that the code is used up.
  const { page: late } = await otherDevice(browser, server.url);
  await late.goto(`${PHONE}/#code=${code}`);
  await expect(late.getByRole("alert")).toHaveText(/This code does not work\./);
  expect(late.url()).not.toContain(code);
  // The password still opens the door.
  await late.getByRole("button", { name: "Use your password" }).click();
  await late.locator("input[name=password]").fill("synthetic-browser-password");
  await late.getByRole("button", { name: "Open the door" }).click();
  await expect(heading(late)).toHaveText("Street");
  for (const device of [phone, late]) {
    await device.unrouteAll({ behavior: "ignoreErrors" });
    await device.context().close();
  }
});

/** What a device reads and a page with it, by the address of the page. */
async function everyPage(page: Page) {
  const app = (await call(page, "/applications?limit=1")).items[0].id;
  const look = (await call(page, "/templates")).items[0].id;
  const { items: jobs } = await call(page, "/jobs?limit=1");
  return [
    ...["today", "desk", "applications", `applications/${app}`],
    ...["jobs", `jobs?job=${jobs[0].id}`, "profile", "profile/facts"],
    ...["profile/import", "profile/questions", "preferences"],
    ...["preferences/writing", "templates", `templates/${look}`, "sources"],
    ...["sources/reviewed", "sources/add", "sources/names", "more"],
    ...["setup?step=ai", "setup?step=cv", "setup?step=jobs", "setup?step=done"],
    ...["preparation", "mobile", "data", "account", "advanced", "agents"].map(
      (section) => `settings?section=${section}`,
    ),
  ];
}

/** The test's own browser, signed in with a code from here on, at the address a phone uses. */
async function asDevice(page: Page) {
  await page.goto("/");
  const { code } = await call(page, "/devices/code", "POST");
  await page.context().clearCookies();
  await page.evaluate(
    (code) =>
      fetch("/api/v1/auth/device", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code }),
      }),
    code,
  );
  await answerAt(page, PHONE);
  await page.goto(PHONE);
}

/** A page of chai at the address a phone uses. */
async function goThere(page: Page, address: string) {
  await page.goto(`${PHONE}/#${address}`);
  await expect(heading(page)).toBeVisible();
}

const AT_COMPUTER = "This works only on the computer chai runs on.";

/** Every request from here on that only the computer may send. */
function refusals(page: Page) {
  const refused: string[] = [];
  page.on("response", (answer) => {
    if (answer.status() === 403) refused.push(answer.url());
  });
  return refused;
}

test("no page of a device asks for what only the computer may do", async ({
  page,
}) => {
  await asDevice(page);
  const refused = refusals(page);
  for (const address of await everyPage(page)) {
    await goThere(page, address);
    await settled(page);
    expect(refused, address).toEqual([]);
  }
});

test("a device leaves out what it may not do, or says where it works", async ({
  page,
}) => {
  await asDevice(page);
  const main = page.getByRole("main");
  const menu = page.getByRole("menu");

  await goThere(page, "settings?section=account");
  await expect(main.getByText("Only on this device")).toBeVisible();
  await expect(main.getByText("Change it")).toHaveCount(0);
  const list = isPhone(page)
    ? main.getByLabel("Settings").getByRole("option")
    : main.getByRole("navigation", { name: "Settings" }).locator("div");
  await expect(list).toHaveText([
    "AI",
    "Password and look",
    "Job sites and version",
  ]);
  await goThere(page, "more");
  await expect(
    main.getByText("Saved on the computer chai runs on"),
  ).toBeVisible();
  await expect(page.getByText("start chai again")).toHaveCount(0);
  for (const section of ["mobile", "data"]) {
    await goThere(page, `settings?section=${section}`);
    await expect(main.getByText(AT_COMPUTER)).toBeVisible();
    await expect(main.getByRole("button")).toHaveCount(0);
  }
  await goThere(page, "settings?section=advanced");
  await expect(main.getByText("Database")).toBeVisible();
  await expect(main.getByText("Stop and start")).toHaveCount(0);

  const [job] = (await call(page, "/jobs?limit=1")).items;
  await goThere(page, `jobs?job=${job.id}`);
  await main
    .getByRole("button", { name: /^More for / })
    .last()
    .click();
  await expect(menu.getByText("Correct details")).toBeVisible();
  await expect(menu.getByText("Merge with another job")).toHaveCount(0);
  await expect(menu.getByText("Forget for good")).toHaveCount(0);
  await page.keyboard.press("Escape");

  await goThere(page, "profile");
  await main
    .getByRole("button", { name: /^Edit Senior data engineer/ })
    .first()
    .click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("button", { name: "Keep it" })).toBeVisible();
  await expect(sheet.getByText("Delete this entry")).toHaveCount(0);
});

/** A new application without papers. */
async function shortlisted(page: Page): Promise<string> {
  const job = await call(page, "/jobs", "POST", {
    title: "Example role",
    company: "Example Labs",
    posting: "Build reliable services.",
  });
  const { items } = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: job.id }],
  });
  return items[0].result.id;
}

/** Claude Code as the computer has it, signed in and not allowed yet. */
const showClaude = (page: Page) =>
  showAi(page, { claude: program("signed_in", { permission: null }) });
const WHERE = "Do the same once on the computer chai runs on";

test("a CV begins on a device with the yes of the computer", async ({
  page,
}) => {
  await page.goto("/");
  const id = await shortlisted(page);
  await asDevice(page);
  const ai = await showClaude(page);
  const writing = await showWriting(page, id);
  const refused = refusals(page);
  await goThere(page, `applications/${id}`);
  await page.getByRole("button", { name: "Let chai put it together" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText("A wish for this CV").click();
  const wish = dialog.getByLabel(/bring forward/);
  await wish.fill("My work with customers.");
  const make = dialog.getByRole("button", { name: "Make it" });
  await make.click();
  await expect(dialog).toContainText(`${WHERE} and allow Claude Code there`);
  await expect(dialog.getByRole("button", { name: /^Use / })).toHaveCount(0);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  const again = dialog.getByRole("button", { name: "Look again" });
  await again.click();
  await expect(again).toBeEnabled();
  await dialog.getByRole("button", { name: "Not now" }).click();
  await expect(wish).toHaveValue("My work with customers.");
  await make.click();
  expect(writing.started).toBeNull();

  ai.claude = program();
  await again.click();
  await expect(page.locator("[aria-current=step]")).toHaveText(
    "Writing the CV",
  );
  expect(writing.started).toMatchObject({
    provider: "claude",
    account: "reader@example.org",
    wish: "My work with customers.",
  });
  expect(refused).toEqual([]);
});

test("a device writes to chai, and the words wait for the yes of the computer", async ({
  page,
}) => {
  await page.clock.install();
  await page.goto("/");
  const id = await shortlisted(page);
  await asDevice(page);
  const ai = await showClaude(page);
  const sent: string[] = [];
  const messages: object[] = [];
  const preview = {
    account: "reader@example.org",
    model: "opus",
    effort: "medium",
    sent: "The ad and my facts",
    second_look: "",
    digest: "a".repeat(64),
  };
  await page.route("**/chat/preview", (route) =>
    route.fulfill({
      json: { ...preview, as_sent: question, allowed: !!ai.claude.permission },
    }),
  );
  await page.route(/\/chat$/, (route) => {
    if (route.request().method() === "POST") {
      const { text } = route.request().postDataJSON();
      sent.push(text);
      const said = "They plan bus routes.";
      const all = { provider: "claude", model: "opus", state: "complete" };
      messages.push(
        { ...all, id: "m-1", number: 1, by: "person", text, parts: [] },
        {
          ...all,
          id: "m-2",
          by: "chai",
          parts: [{ kind: "talk", text: said }],
        },
      );
      const json = { version: 1, message_id: "m-2" };
      return route.fulfill({ status: 202, json });
    }
    return route.fulfill({
      json: { version: messages.length / 2, messages, kept: {} },
    });
  });
  await page.route("**/chat/m-2", (route) =>
    route.fulfill({ body: JSON.stringify(messages[1]) + "\n" }),
  );
  const refused = refusals(page);
  const question = "What does this team do?";
  const input = page.getByRole("textbox", { name: "Write to chai" });
  const send = page.getByRole("button", { name: "Send", exact: true });
  const talk = page.getByRole("region", { name: "Messages" });
  await goThere(page, `applications/${id}`);
  await page.getByRole("tab", { name: "Chai", exact: true }).click();
  await input.fill(question);
  await send.click();
  await expect(talk).toContainText(WHERE);
  await page.getByRole("button", { name: "Not now" }).click();
  await expect(input).toHaveValue(question);
  await page.reload();
  await page.getByRole("tab", { name: "Chai", exact: true }).click();
  await expect(input).toHaveValue(question);
  expect(sent).toEqual([]);

  await send.click();
  await expect(talk).toContainText(WHERE);
  ai.claude = program();
  await comeBack(page);
  await settled(page);
  await expect(
    talk.getByRole("heading", { name: "May chai use Claude Code?" }),
  ).toBeVisible();
  await expect(talk).toContainText(`${WHERE} and allow Claude Code there`);
  await page.getByRole("button", { name: "Look again" }).click();
  await expect(talk).toContainText("They plan bus routes.");
  expect(sent).toEqual([question]);
  await expect(input).toHaveValue("");
  expect(refused).toEqual([]);
});

test("a device goes on with a talk and leaves deleting it to the computer", async ({
  page,
}) => {
  await asDevice(page);
  await showAi(page);
  const all = { provider: "claude", model: "opus", state: "complete" };
  const messages = [
    { ...all, id: "p-1", number: 1, by: "person", text: "I use SQL." },
    { ...all, id: "m-1", number: 2, by: "chai", text: "Since when?" },
  ].map((one) => ({ ...one, delivered: true, code: null, changes: [] }));
  await page.route("**/career/chat", (route) =>
    route.fulfill({ json: { version: 2, messages, new_talk: null } }),
  );
  await goThere(page, "profile");
  await page.getByRole("button", { name: "Chat with chai" }).click();
  const talk = page.getByRole("region", { name: "Messages" });
  await expect(talk).toContainText("Since when?");
  await page
    .getByRole("button", { name: "See what goes", exact: true })
    .click();
  await expect(talk).toContainText("This talk and what you type");
  await expect(talk).not.toContainText("The harness keeps this talk");
  await expect(
    page.getByRole("button", { name: "Delete the talk" }),
  ).toHaveCount(0);
});

test("a device that read the yes of the computer still goes on with its press", async ({
  page,
}) => {
  await page.clock.install();
  await asDevice(page);
  const fake = await showProposals(page);
  const ai = await showClaude(page);
  await goThere(page, "sources/names");
  await page.getByRole("button", { name: "Find names of my work" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(WHERE);
  ai.claude = program();
  await comeBack(page);
  await settled(page);
  await expect(
    dialog.getByRole("heading", { name: "May chai use Claude Code?" }),
  ).toBeVisible();
  expect(fake.asked).toEqual([]);
  await dialog.getByRole("button", { name: "Look again" }).click();
  await expect(page.getByText("is looking for names")).toBeVisible();
  expect(fake.asked).toHaveLength(1);
});

/** Note each change of the job checks that the page sends, and let `data` show it. */
async function takeChanges(page: Page, data: Schema<"Matching">) {
  const sent: Schema<"MatchingUpdate">[] = [];
  await page.route("**/api/v1/matching", (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    const body: Schema<"MatchingUpdate"> = route.request().postDataJSON();
    sent.push(body);
    if (body.limit) Object.assign(data, { state: "judging", plan: null });
    if (body.start) data.before_start = null;
    if (typeof body.enabled === "boolean")
      Object.assign(data, {
        enabled: body.enabled,
        state: body.enabled ? "judging" : "off",
      });
    return route.fulfill({ json: data });
  });
  return sent;
}

for (const [press, answer] of [
  [/^Go on/, "go_on"],
  [/^Wait/, "stop"],
] as const)
  test(`a device answers the question about the plan with ${answer}`, async ({
    page,
  }) => {
    await page.clock.install({ time: new Date(2026, 11, 22, 9, 0) });
    await asDevice(page);
    const data = await showChecks(page, "quota_reserved", {
      plan: { ...HELD, long: null },
    });
    const sent = await takeChanges(page, data);
    const refused = refusals(page);
    const line = page.locator(".ch-line");
    await goThere(page, "more");
    await fitsViewport(page);
    await line.getByRole("button", { name: press }).click();
    await expect.poll(() => sent).toHaveLength(1);
    expect(Object.keys(sent[0]!)).toEqual(["limit"]);
    expect(sent[0]!.limit).toMatchObject({ limit: "short", step: 30, answer });
    expect(refused).toEqual([]);
  });

test("a device pauses the job checks and goes on, without their settings", async ({
  page,
}) => {
  await asDevice(page);
  await showAi(page, { claude: program() });
  const data = await showChecks(page, "judging");
  const sent = await takeChanges(page, data);
  const refused = refusals(page);
  const main = page.getByRole("main");
  await goThere(page, "settings");
  await expect(heading(page)).toHaveText("AI");
  await settled(page);
  await expect(
    main.getByText("You choose the harness, its model and the daily limit"),
  ).toBeVisible();
  for (const name of [/^Change$/, /^Save/, /^Take back/, /^Start chai/])
    await expect(main.getByRole("button", { name })).toHaveCount(0);
  await expect(main.getByRole("combobox", { name: /model/i })).toHaveCount(0);
  await expect(main.getByRole("spinbutton")).toHaveCount(0);
  expect(await findings(page)).toEqual([]);
  await checkNew(page).click();
  await expect(checkNew(page)).not.toBeChecked();
  await turnOn(page);
  expect(sent).toEqual([
    { expected_version: 1, enabled: false },
    { expected_version: 1, enabled: true },
  ]);

  const sheet = await readWhatGoes(page);
  await expect(sheet.getByRole("button", { name: /^Save/ })).toHaveCount(0);
  expect(refused).toEqual([]);
});

test("a paper stopped too late stays, and a device says where", async ({
  page,
}) => {
  await page.goto("/");
  const id = await shortlisted(page);
  await asDevice(page);
  const refused = refusals(page);
  let arrive = () => {};
  const held = new Promise<void>((done) => (arrive = done));
  await page.route("**/api/v1/documents", async (route) => {
    if (route.request().method() === "POST") await held;
    return route.fallback();
  });
  await goThere(page, `applications/${id}`);
  await page.getByLabel("Your CV as a PDF", { exact: true }).setInputFiles({
    name: "cv.pdf",
    mimeType: "application/pdf",
    buffer: syntheticPdf("CV"),
  });
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  arrive();
  await expect(
    page.getByText("The CV was added before it could be stopped."),
  ).toBeVisible();
  expect(refused).toEqual([]);
});

test("a device shows the photo and offers no other one", async ({ page }) => {
  await asDevice(page);
  await goThere(page, "profile");
  await settled(page);
  await expect(page.getByText("Add a photo")).toHaveCount(0);
  const png =
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
  await page.route("**/api/v1/career/photo", (route) =>
    route.fulfill({ json: { version: 1, png } }),
  );
  await page.reload();
  await expect(page.locator('main img[src^="data:image/png"]')).toBeVisible();
  await expect(page.getByText("Change photo")).toHaveCount(0);
});

test("the first steps start the search on a device and send it to no setting of the computer", async ({
  page,
}) => {
  await asDevice(page);
  await showAi(page, { claude: program() });
  const { items } = await call(page, "/sources?limit=500");
  const on = items.filter((site: Schema<"SourceView">) => site.enabled);
  const start = {
    collection_version: (await call(page, "/collection")).version,
    sources: Object.fromEntries(
      on.map(({ id, version }: Schema<"SourceView">) => [id, version]),
    ),
  };
  const data = await showChecks(page, "off", { before_start: start });
  const sent = await takeChanges(page, data);
  const refused = refusals(page);
  const main = page.getByRole("main");
  await goThere(page, "setup?step=done");
  await page.reload();
  await expect(heading(page)).toHaveText("Before chai starts");
  await expect(
    main.getByText("You can turn on job checks on the computer"),
  ).toBeVisible();
  await main.getByRole("button", { name: "Start looking" }).click();
  await expect.poll(() => sent).toEqual([{ expected_version: 1, start }]);

  await showChecks(page, "off", { harness: "claude" });
  for (const [step, says] of [
    ["ai", "for job checks"],
    ["done", "checks no new jobs yet"],
  ]) {
    await goThere(page, "setup?step=" + step);
    await page.reload();
    await expect(main.getByText(says)).toBeVisible();
    await expect(main.getByText("any time in")).toHaveCount(0);
  }
  expect(refused).toEqual([]);
});

test("another device learns where the setup code is", async ({ page }) => {
  await page.goto("/");
  await answerAt(page, PHONE);
  await page.route("**/api/v1/auth/session", (route) =>
    route.fulfill({
      json: { configured: false, setup_code: true, authenticated: false },
    }),
  );
  await page.goto(PHONE);
  await expect(page.getByRole("main")).toContainText(
    "On the computer chai runs on, type uv run chai again",
  );
});

test("opening a job on a device looks its company up", async ({ page }) => {
  const { state, data, writes, id, section } = await companyAd(page);
  await asDevice(page);
  // The routes of the computer's address are behind those of the device.
  await showAi(page, { claude: program() });
  data.due = true;
  state.profile = webProfile();
  await page.route("**/api/v1/profiles**", (route) => {
    if (route.request().method() === "POST") {
      writes.push(route.request().postDataJSON());
      data.due = false;
    }
    return route.fulfill({ json: data });
  });
  await page.route(`**/jobs/${id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile: state.profile } }),
  );
  const refused = refusals(page);
  await page.clock.install();
  await goThere(page, `jobs?job=${id}`);
  // A reader has to stay for a while.
  await settled(page);
  expect(writes).toEqual([]);
  await page.clock.fastForward(6_000);
  await expect.poll(() => writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({ action: "open", provider: "claude" });
  await expect(section).toContainText("route planners");
  await expect(section.getByText("Forget this")).toHaveCount(0);
  expect(refused).toEqual([]);
});

test("a CV pasted before is read on a device", async ({ page }) => {
  await asDevice(page);
  const ai = await showClaude(page);
  const read: Schema<"CVRead">[] = [];
  await page.route("**/career/import/read", (route) => {
    read.push(route.request().postDataJSON());
    const message = "The AI returned no usable answer.";
    const error = { code: "unusable_answer", message, details: null };
    return route.fulfill({ status: 409, json: { error } });
  });
  const refused = refusals(page);
  await goThere(page, "profile/import");
  const text = "Alex Morgan\nWard nurse";
  await page.getByLabel("The text of your CV").fill(text);
  await page.getByRole("button", { name: "Go on" }).click();
  await page.getByRole("button", { name: "Read it" }).click();
  const main = page.getByRole("main");
  await expect(main).toContainText(WHERE);
  expect(read).toEqual([]);
  ai.claude = program();
  await main.getByRole("button", { name: "Look again" }).click();
  await expect.poll(() => read).toHaveLength(1);
  expect(read[0]).toMatchObject({ provider: "claude", text });
  expect(refused).toEqual([]);
});

test("the password keeps every right on another device", async ({ page }) => {
  await page.goto("/");
  await answerAt(page, PHONE);
  await page.goto(`${PHONE}/#settings?section=data`);
  await expect(heading(page)).toHaveText("Your data");
  const main = page.getByRole("main");
  await expect(main.getByRole("button").first()).toBeVisible();
  await expect(main.getByText(AT_COMPUTER)).toHaveCount(0);

  // What needs a terminal says where that is.
  await page.goto(`${PHONE}/#settings?section=advanced`);
  await expect(main.getByText("Stop and start").locator("..")).toContainText(
    "in its folder on the computer chai runs on",
  );
  await page.route("**/api/v1/preferences", (route) => route.abort());
  await page.goto(`${PHONE}/#preferences`);
  await expect(main.getByRole("alert")).toContainText(
    "Is the computer that runs chai awake?",
  );
});

/** Settings at the computer itself, with what GET /phone answers in place of the fake server. */
async function openPhone(page: Page, answer?: object, status = 200) {
  if (answer)
    await page.route("**/api/v1/phone", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ status, json: answer })
        : route.fallback(),
    );
  await go(page, "settings?section=mobile");
  return page.getByRole("main");
}

/** A network as GET /phone names it. */
const network = (more: object = {}) => ({
  network: "192.168.50.0/24 02:00:5e:10:00:99",
  address: "192.168.50.20",
  interface: null,
  confirmed: false,
  url: null,
  problem: null,
  ...more,
});

test("one press opens chai for a phone and shows the code to scan", async ({
  page,
  browser,
  server,
}) => {
  const part = await openPhone(page);
  const press = part.getByRole("switch", { name: "Open chai on my phone" });
  await expect(press).toHaveAttribute("aria-checked", "false");
  await expect(part).toContainText(
    "This network, 192.168.50.20. Turn it on only if you trust this network.",
  );
  await expect(part.getByRole("button", { name: "New code" })).toHaveCount(0);
  const made = page.waitForResponse("**/api/v1/devices/code");
  await press.click();
  const { code, qr_codes } = await (await made).json();
  await expect(press).toHaveAttribute("aria-checked", "true");

  const url = "https://192.168.50.20:24240";
  const picture = part.getByRole("img", { name: /QR code/ });
  await expect(picture).toHaveAttribute("src", qr_codes[url]);
  expect(
    await picture.evaluate((image: HTMLImageElement) => image.naturalWidth),
  ).toBeGreaterThan(0);
  await expect(part).toContainText(url);
  await expect(part).toContainText(code);
  await expect(part).toContainText(
    "Go on only if the warning names 192.168.50.20.",
  );
  for (const words of ["visit this website", "Proceed to 192.168.50.20"])
    await expect(part).toContainText(words);
  await expect(part).toContainText(
    "None of this proves that this computer answered",
  );
  await expect(part).toContainText("must let port 24240 in");
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);

  // The phone signs in: its name appears, and the used code goes.
  const { page: phone } = await otherDevice(browser, server.url);
  await phone.goto(`${PHONE}/#code=${code}`);
  await expect(part.getByRole("list", { name: "Devices" })).toContainText(
    "Android phone",
  );
  await phone.context().close();
  await expect(picture).toHaveCount(0);
  await expect(part.getByRole("button", { name: "New code" })).toBeVisible();

  await press.click();
  await expect(press).toHaveAttribute("aria-checked", "false");
  await expect(part.getByRole("button", { name: "New code" })).toHaveCount(0);
});

test("the code to scan goes after its two minutes", async ({ page }) => {
  await page.clock.install();
  const part = await openPhone(page);
  await part.getByRole("switch", { name: "Open chai on my phone" }).click();
  const picture = part.getByRole("img", { name: /QR code/ });
  await expect(picture).toBeVisible();
  await page.clock.runFor(121_000);
  await expect(picture).toHaveCount(0);
  await part.getByRole("button", { name: "New code" }).click();
  await expect(picture).toBeVisible();
});

test("another network stays closed until a press of its own", async ({
  page,
}) => {
  const vpn = network({
    network: "100.101.102.103",
    address: "100.101.102.103",
    interface: "tailscale0",
  });
  const part = await openPhone(page, {
    on: true,
    // By cable and by Wi-Fi in the same network: it stands here once.
    networks: [network(), network({ address: "192.168.50.21" }), vpn],
  });
  const closed = part.getByRole("button", { name: "Open it here too" });
  await expect(closed).toHaveCount(2);
  await expect(part).toContainText("This network, 192.168.50.20");
  await expect(part).toContainText("tailscale0, 100.101.102.103");
  await expect(part).toContainText("Tailscale or another VPN");
  await expect(part.getByRole("button", { name: "New code" })).toHaveCount(0);
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);

  const asked = page.waitForRequest((request) => request.method() === "PATCH");
  await closed.last().click();
  expect((await asked).postDataJSON()).toEqual({ network: "100.101.102.103" });
});

test("with two open networks the person chooses the one of the phone", async ({
  page,
}) => {
  const home = "https://192.168.50.20:24240",
    vpn = "https://100.101.102.103:24240";
  await page.route("**/api/v1/devices/code", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        code: "ABCD-EFGH",
        expires_in: 120,
        qr_codes: {
          [home]:
            "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 2 2'/%3E",
          [vpn]:
            "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'/%3E",
        },
      },
    });
  });
  const part = await openPhone(page, {
    on: true,
    networks: [
      network({ confirmed: true, url: home }),
      network({
        network: "vpn",
        interface: "tailscale0",
        confirmed: true,
        url: vpn,
      }),
    ],
  });
  await part.getByRole("button", { name: "New code" }).click();
  await expect(part).toContainText(`Or open ${home} there`);
  await part.getByRole("button", { name: "tailscale0" }).click();
  await expect(part).toContainText(`Or open ${vpn} there`);
  await expect(part.getByRole("img")).toHaveAttribute(
    "src",
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1'/%3E",
  );
});

test("Settings says why chai is not open for a phone", async ({ page }) => {
  for (const [answer, status, words, switches] of [
    [
      { error: { code: "phone", message: "Chai runs in a container." } },
      409,
      "Chai runs in a container.",
      0,
    ],
    [
      { on: false, networks: [] },
      200,
      "This computer is in no private network. Connect it to your Wi-Fi first.",
      0,
    ],
    [
      { on: true, problem: "Chai could not look.", networks: [] },
      200,
      "Chai could not look.",
      1,
    ],
    [
      { on: true, networks: [] },
      200,
      "Chai opens again when it is back in one you opened it in.",
      1,
    ],
    [
      {
        on: true,
        networks: [
          network({
            confirmed: true,
            problem: "Chai could not open this address. It tries again.",
          }),
        ],
      },
      200,
      "Chai could not open this address. It tries again.",
      1,
    ],
  ] as const) {
    const part = await openPhone(page, answer, status);
    await expect(part).toContainText(words);
    await expect(
      part.getByRole("switch", { name: "Open chai on my phone" }),
    ).toHaveCount(switches);
    await expect(
      part.getByRole("button", { name: /Open it|New code/ }),
    ).toHaveCount(0);
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.reload();
  }
});

test("the demo has no page for the phone", async ({ page }) => {
  await page.route("**/api/v1/auth/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  const main = await openPhone(page);
  await expect(page.getByText("This is a demo.").first()).toBeVisible();
  await expect(heading(page)).toHaveText("AI");
  await expect(main.getByText("Mobile", { exact: true })).toHaveCount(0);
});

test("where chai takes only a code, the password is not offered", async ({
  browser,
  server,
}) => {
  const { page: phone } = await otherDevice(browser, server.url);
  const password = phone.getByRole("button", { name: "Use your password" });
  await phone.goto(PHONE);
  await expect(password).toBeVisible();
  await phone.route(`${PHONE}/api/v1/auth/session`, async (route) => {
    const response = await route.fetch({
      url: server.url + "/api/v1/auth/session",
    });
    await route.fulfill({
      json: {
        ...(await response.json()),
        computer: "lina-laptop",
        code_only: true,
      },
    });
  });
  await phone.reload();
  await expect(heading(phone)).toHaveText("Chai on lina-laptop");
  await expect(phone.getByLabel("Code")).toBeVisible();
  await expect(password).toHaveCount(0);
  await phone.context().close();
});
