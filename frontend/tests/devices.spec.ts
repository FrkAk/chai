// A phone signed in with a code from Settings, and the list of these devices.
import { companyAd } from "./company";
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
  syntheticPdf,
} from "./session";
import { HELD, program, showAi, showChecks } from "./matching";

const PHONE = "http://chai.example.test";
const HINT = /open Settings, then Password and look/;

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

test("no press of a device asks a harness", async ({ page }) => {
  await page.goto("/");
  const id = await shortlisted(page);
  await asDevice(page);
  await showAi(page, { claude: program() });
  const refused = refusals(page);
  const dialog = page.getByRole("dialog");
  for (const [address, press] of [
    [`applications/${id}`, "Let chai put it together"],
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
  for (const [address, role, press] of [
    ["profile", "button", "Chat with chai"],
    [`applications/${id}`, "tab", "Chai"],
  ] as const) {
    await goThere(page, address);
    await page.getByRole(role, { name: press, exact: true }).first().click();
    await expect(page.getByText(AT_COMPUTER)).toBeVisible();
    await expect(
      page.getByRole("textbox", { name: "Write to chai" }),
    ).toHaveCount(0);
  }
  expect(refused).toEqual([]);
});

test("a device can put the line about a plan limit away, without an answer", async ({
  page,
}) => {
  await page.clock.install({ time: new Date(2026, 11, 22, 9, 0) });
  await asDevice(page);
  await showChecks(page, "quota_reserved", { plan: HELD });
  const refused = refusals(page);
  const line = page.locator(".ch-line");
  await goThere(page, "more");
  await expect(line).toContainText(AT_COMPUTER);
  await expect(line.getByRole("button")).toHaveText(["Close"]);
  await line.getByRole("button").click();
  await expect(line).toHaveCount(0);
  await goThere(page, "jobs");
  await settled(page);
  await expect(line).toHaveCount(0);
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

test("the first steps send a device to no setting of the computer", async ({
  page,
}) => {
  await asDevice(page);
  // A device cannot give the yes, so the page only reads it.
  const ai = await showAi(page, {
    claude: program("signed_in", { permission: null }),
  });
  ai.claude = program();
  await showChecks(page, "off", {
    before_start: { collection_version: 0, sources: {} },
  });
  const refused = refusals(page);
  const main = page.getByRole("main");
  await goThere(page, "setup?step=done");
  await expect(heading(page)).toHaveText("Before chai starts");
  await expect(main.getByText(AT_COMPUTER)).toBeVisible();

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

test("opening a job on a device looks no company up", async ({ page }) => {
  const { data, writes, id, section } = await companyAd(page);
  data.due = true;
  await asDevice(page);
  const refused = refusals(page);
  await page.clock.install();
  await goThere(page, `jobs?job=${id}`);
  await settled(page);
  await page.clock.fastForward(6_000);
  await expect(section).toHaveCount(0);
  expect(writes).toEqual([]);
  expect(refused).toEqual([]);
});

test("a CV pasted before stays on a device, and nothing reads it there", async ({
  page,
}) => {
  await page.goto("/");
  await answerAt(page, PHONE);
  await showAi(page, { claude: program() });
  await goThere(page, "profile/import");
  const text = page.getByLabel("The text of your CV");
  await text.fill("Alex Morgan\nWard nurse");
  const goOn = page.getByRole("button", { name: "Go on" });
  await goOn.click();
  const readIt = page.getByRole("button", { name: "Read it" });
  await expect(readIt).toBeVisible();

  await asDevice(page);
  const refused = refusals(page);
  await goThere(page, "profile/import");
  const main = page.getByRole("main");
  await expect(main.getByText(AT_COMPUTER)).toBeVisible();
  await main.getByRole("button", { name: "Change the text" }).click();
  await expect(text).toHaveValue("Alex Morgan\nWard nurse");
  await goOn.click();
  await expect(main.getByText(AT_COMPUTER)).toBeVisible();
  await expect(readIt).toHaveCount(0);
  await expect(main.getByText("Compare")).toHaveCount(0);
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
  await go(page, "settings?section=account");
  return page.getByRole("region", { name: "Other devices" });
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
  await part.getByRole("switch").click();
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
    await expect(part.getByRole("switch")).toHaveCount(switches);
    await expect(
      part.getByRole("button", { name: /Open it|New code/ }),
    ).toHaveCount(0);
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.reload();
  }
});

test("the demo offers no other devices", async ({ page }) => {
  await page.route("**/api/v1/auth/session", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), demo: true },
    });
  });
  const part = await openPhone(page);
  await expect(page.getByText("This is a demo.")).toBeVisible();
  await expect(page.getByText("In every browser where")).toBeVisible();
  await expect(part).toHaveCount(0);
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
