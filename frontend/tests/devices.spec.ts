// A phone signed in with a code from Settings, and the list of these devices.
import { test, expect, type Browser, type Page } from "./fixtures";
import { findings, fitsViewport, go, heading } from "./session";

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

test("Settings speaks of other devices only where one can reach chai", async ({
  page,
}) => {
  await go(page, "settings?section=account");
  await expect(page.getByText("In every browser where")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Other devices" }),
  ).toHaveCount(0);
});
