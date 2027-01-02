// A phone signed in with a code from Settings, and the list of these devices.
import { test, expect, type Browser, type Page } from "./fixtures";
import {
  answerAt,
  call,
  findings,
  fitsViewport,
  go,
  heading,
  isPhone,
  settled,
} from "./session";
import { program, showAi } from "./matching";

const PHONE = "http://chai.example.test";
const HINT = /open Settings, then Password and look/;

/** Settings as somebody sees them who opens chai at an address of its own. */
async function openDevices(page: Page) {
  await page.route("**/api/v1/workspace", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), origin: PHONE },
    });
  });
  await go(page, "settings?section=account");
  return page.getByRole("region", { name: "Other devices" });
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
  await phone.context().close();
  await late.context().close();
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
    ...["preparation", "data", "account", "advanced", "agents"].map(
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

  await goThere(page, "settings");
  await expect(heading(page)).toHaveText("Password and look");
  await expect(main.getByText("Only on this device")).toBeVisible();
  await expect(main.getByText("Change it")).toHaveCount(0);
  const list = isPhone(page)
    ? main.getByLabel("Settings").getByRole("option")
    : main.getByRole("navigation", { name: "Settings" }).locator("div");
  await expect(list).toHaveText(["Password and look", "Job sites and version"]);
  await goThere(page, "more");
  await expect(
    main.getByText("Saved on the computer chai runs on"),
  ).toBeVisible();
  await expect(page.getByText("start chai again")).toHaveCount(0);
  await goThere(page, "settings?section=data");
  await expect(main.getByText(AT_COMPUTER)).toBeVisible();
  await expect(main.getByRole("button")).toHaveCount(0);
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
  await page.keyboard.press("Escape");

  await goThere(page, "profile/import");
  await expect(main.getByText(AT_COMPUTER)).toBeVisible();
  await expect(main.getByRole("link", { name: "Type my facts" })).toBeVisible();
});

test("no press of a device asks a harness", async ({ page }) => {
  await page.goto("/");
  const job = await call(page, "/jobs", "POST", {
    title: "Example role",
    company: "Example Labs",
    posting: "Build reliable services.",
  });
  const { items } = await call(page, "/applications/batch", "POST", {
    items: [{ job_id: job.id }],
  });
  await asDevice(page);
  await showAi(page, { claude: program() });
  const refused = refusals(page);
  const dialog = page.getByRole("dialog");
  for (const [address, press] of [
    [`applications/${items[0].result.id}`, "Let chai put it together"],
    ["profile", "Group skills"],
    ["profile", "See what goes to group skills"],
    ["sources/names", "Find names of my work"],
    ["sources/names", "See what goes"],
  ] as const) {
    await goThere(page, address);
    await page.getByRole("button", { name: press, exact: true }).click();
    await expect(dialog).toContainText(AT_COMPUTER);
    await dialog.getByRole("button", { name: "Close" }).last().click();
    await expect(dialog).toHaveCount(0);
  }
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
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("Settings speaks of other devices only where one can reach chai", async ({
  page,
}) => {
  await go(page, "settings?section=account");
  await expect(page.getByText("In every browser where")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Other devices" }),
  ).toHaveCount(0);
});
