import type { Schema } from "../src/api/client";
import { test, expect, type Page } from "./fixtures";
import {
  answerAt,
  call,
  findings,
  fitsViewport,
  go,
  settled,
  tabKey,
} from "./session";

const input = {
  url: "https://example.org/careers%3Apublic.xml",
  job_path: "/jobs%3Aopen",
};
/** The buttons that save a source. */
const KEEP = /^(Save|Follow)/;
type Result = Schema<"SitemapPreviewResult">;
const empty: Result = {
  status: "empty",
  automatic_collection: false,
  requests: 2,
  eligible: 0,
  attempted: 0,
  rejected: 0,
  filtered: 1,
  denied: 0,
  unavailable: 0,
  missing: 0,
  unsupported: 0,
  unchecked: 0,
  items: [],
  retry_at: null,
};
const posting = {
  title: "Pflegefachkraft",
  location: "Berlin",
  company: "Example Care",
  url: "https://example.org/jobs%3Aopen/1",
  description_complete: false,
};
const partial: Result = {
  ...empty,
  status: "partial",
  items: [posting],
  requests: 5,
  eligible: 6,
  attempted: 3,
  denied: 1,
  missing: 1,
  unavailable: 1,
  unchecked: 2,
  rejected: 1,
};

/** Restrict all traffic to reads from the synthetic server and intercepted previews. */
test.beforeEach(async ({ page, baseURL }) => {
  await page.route("**/*", async (route) => {
    const request = route.request();
    if (new URL(request.url()).origin === baseURL && request.method() === "GET")
      return route.continue();
    await route.abort();
    throw Error("Unexpected request from the sitemap editor");
  });
});

/** Intercept even the first preview, keeping the server away from the sample site. */
async function openPreview(
  page: Page,
  response: () => Promise<
    Result | { error: { code: string }; status: number }
  > = async () => empty,
  /** Open it there, as from another computer. */
  origin = "",
) {
  if (origin) {
    await go(page, "sources");
    await answerAt(page, origin);
  }
  const requests: unknown[] = [];
  await page.route("**/api/v1/sources/sitemap/preview", async (route) => {
    const request = route.request();
    requests.push({
      method: request.method(),
      body: request.postDataJSON(),
      csrf: request.headers()["x-csrf-token"],
    });
    const json = await response();
    await route.fulfill({ json, status: "error" in json ? json.status : 200 });
  });
  if (origin) await page.goto(`${origin}/#sources`);
  else await go(page, "sources");
  await page.getByRole("link", { name: "Add a source" }).first().click();
  const editor = page.getByRole("dialog", { name: "Add a source" });
  const expert = editor.getByRole("button", { name: /test a careers sitemap/ });
  await expert.click();
  const url = editor.getByLabel("Address of the sitemap");
  const path = editor.getByLabel("Path of the jobs");
  await url.fill(input.url);
  await path.fill(input.job_path);
  const button = editor.getByRole("button", { name: /^Test/ });
  const back = editor.getByRole("button", { name: "Back" });
  return { editor, requests, url, path, button, back, expert };
}

/** Close the form and open it again, on the test of a sitemap. */
async function reopen(page: Page) {
  const editor = page.getByRole("dialog", { name: "Add a source" });
  await editor.getByRole("button", { name: "Close" }).click();
  await expect(editor).toBeHidden();
  await page.getByRole("link", { name: "Add a source" }).first().click();
  await editor.getByRole("button", { name: /test a careers sitemap/ }).click();
}

test("owner tests a careers sitemap once without saving a source or job", async ({
  page,
}) => {
  const { editor, requests, path, button } = await openPreview(page);
  const sources = (await call(page, "/sources?limit=1")).total;
  const jobs = (await call(page, "/jobs?limit=1")).total;
  await expect(editor.getByRole("button", { name: KEEP })).toHaveCount(0);
  await expect(editor.locator("form, a")).toHaveCount(0);
  await path.press("Enter");
  await expect(path).toBeFocused();
  expect(requests).toEqual([]);
  await path.press(tabKey(page));
  await page.keyboard.press(tabKey(page));
  await expect(button).toBeFocused();
  await button.press("Space");
  await expect(editor).toContainText("No job page has this path");
  const session = await call(page, "/auth/session");
  expect(session.csrf_token).toBeTruthy();
  expect(requests).toEqual([
    { method: "POST", body: input, csrf: session.csrf_token },
  ]);
  expect((await call(page, "/sources?limit=1")).total).toBe(sources);
  expect((await call(page, "/jobs?limit=1")).total).toBe(jobs);
  await editor.getByRole("button", { name: "Close" }).click();
  await expect(editor).toBeHidden();
});

test("invalid addresses and paths stay local and the original source draft stays editable", async ({
  page,
}) => {
  const { editor, requests, url, path, button, back, expert } =
    await openPreview(page);
  for (const address of [
    "",
    "http://example.org",
    "https://@example.org/xml",
    input.url + "?",
    input.url + "#",
    input.url + "a".repeat(2000),
  ]) {
    await url.fill(address);
    await button.click();
    await expect(url).toBeFocused();
    await expect(url).toHaveValue(address);
    await expect(url).toHaveAttribute("aria-invalid", "true");
  }
  await url.fill(input.url);
  for (const value of [
    "",
    "/",
    "jobs",
    "//jobs",
    "/jobs/..",
    "/jobs?",
    "/jobs#",
    "/" + "a".repeat(2000),
  ]) {
    await path.fill(value);
    await button.click();
    await expect(path).toBeFocused();
    await expect(path).toHaveValue(value);
    await expect(path).toHaveAttribute("aria-invalid", "true");
  }
  expect(requests).toEqual([]);
  await back.click();
  await editor.getByRole("radio", { name: "Search job sites" }).check();
  await editor.getByRole("button", { name: "Go on" }).click();
  const query = editor.getByLabel("Words", { exact: true });
  await query.fill("Bäckerei");
  await back.click();
  await expert.click();
  await expect(url).toHaveValue("");
  await expect(path).toHaveValue("");
  await back.click();
  await editor.getByRole("button", { name: "Go on" }).click();
  await expect(query).toHaveValue("Bäckerei");
});

test("a second activation, edit, switch and reopen never duplicate or revive an old test", async ({
  page,
}) => {
  const first = Promise.withResolvers<Result>();
  const second = Promise.withResolvers<{
    status: number;
    error: { code: string };
  }>();
  const answers = [first.promise, second.promise, Promise.resolve(empty)];
  const { requests, editor, button, path, url, back, expert } =
    await openPreview(page, () => answers.shift()!);
  await button.evaluate((element) => {
    (element as HTMLButtonElement).click();
    (element as HTMLButtonElement).click();
  });
  await expect(button).toBeDisabled();
  await expect(editor).toContainText("20 seconds");
  await path.fill("/other");
  await path.fill(input.job_path);
  await expect(button).toBeDisabled();
  first.resolve(partial);
  await expect(button).toBeEnabled();
  await expect(editor).not.toContainText(posting.title);
  await button.press("Enter");
  await expect.poll(() => requests.length).toBe(2);
  await back.click();
  await expert.click();
  await expect(button).toBeDisabled();
  await reopen(page);
  await expect(url).toHaveValue("");
  await expect(button).toBeDisabled();
  await url.fill(input.url);
  await path.fill(input.job_path);
  second.resolve({ status: 409, error: { code: "recovery_required" } });
  await expect(button).toBeEnabled();
  await expect(editor).not.toContainText("recovery");
  await button.click();
  await expect(editor).toContainText("No job page has this path");
  expect(requests).toHaveLength(3);
});

test("a stalled sitemap test times out and releases Test across reopening", async ({
  page,
}) => {
  const delayed = Promise.withResolvers<Result>();
  const answers = [delayed.promise, delayed.promise, Promise.resolve(partial)];
  const { editor, button, requests, url, path } = await openPreview(page, () =>
    answers.shift()!,
  );
  // Expire only the preview deadline, once the browser actually sent the request.
  await page.evaluate(() => {
    const timeout = AbortSignal.timeout;
    AbortSignal.timeout = (milliseconds) => {
      if (milliseconds !== 180_000) return timeout(milliseconds);
      const controller = new AbortController();
      window.addEventListener(
        "expire-preview",
        () =>
          controller.abort(
            new DOMException("Deadline reached", "TimeoutError"),
          ),
        { once: true },
      );
      return controller.signal;
    };
  });
  const expire = () =>
    page.evaluate(() => window.dispatchEvent(new Event("expire-preview")));
  await button.click();
  await expect.poll(() => requests.length).toBe(1);
  await expire();
  await expect(editor).toContainText(
    "This took too long. Chai may still be working on it.",
  );
  await expect(button).toBeEnabled();
  await button.click();
  await expect.poll(() => requests.length).toBe(2);
  await reopen(page);
  await expect(button).toBeDisabled();
  await expire();
  await expect(button).toBeEnabled();
  await expect(editor).not.toContainText("too long");
  delayed.resolve(empty);
  await url.fill(input.url);
  await path.fill(input.job_path);
  expect(requests).toHaveLength(2);
  await button.click();
  await expect(editor).toContainText(posting.title);
  expect(requests).toHaveLength(3);
});

test("offline Test is never sent on reconnect", async ({ page, context }) => {
  const { button, editor, requests } = await openPreview(
    page,
    undefined,
    "http://chai.example.test",
  );
  await settled(page);
  await context.setOffline(true);
  await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(false);
  await button.click();
  await expect(editor).toContainText("offline");
  await context.setOffline(false);
  await settled(page);
  expect(requests).toEqual([]);
  await button.click();
  await expect(editor).toContainText("No job page has this path");
  expect(requests).toHaveLength(1);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("partial results wrap untrusted words and copy only the selected address", async ({
  page,
}) => {
  const long = "Schicht".repeat(26);
  const second = {
    ...posting,
    title: "<b>Night porter</b>" + long,
    location: long,
    company: long,
    url: posting.url + long,
    description_complete: true,
  };
  const { button, editor } = await openPreview(page, async () => ({
    ...partial,
    missing: 0,
    items: [posting, second],
  }));
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (value: string) => {
          document.body.dataset.copied = value;
        },
      },
    });
    document.execCommand = () => false;
  });
  await button.click();
  await expect(
    editor.getByRole("heading", { name: "Only some jobs could be read" }),
  ).toBeInViewport();
  for (const text of [
    "3 opened",
    "2 not opened",
    "1 forbidden by robots.txt",
    "1 with an address chai cannot use",
    "1 without an answer",
    "Its text was cut short",
    "Add a job",
    second.title,
  ])
    await expect(editor).toContainText(text);
  await expect(editor.locator("a,b")).toHaveCount(0);
  await fitsViewport(page);
  expect(
    await editor.evaluate((node) => node.scrollWidth <= node.clientWidth),
  ).toBe(true);
  expect(await findings(page)).toEqual([]);
  const copy = editor.getByRole("button", { name: /^(Copy|Copied|Mark)/ });
  await copy.nth(1).press("Enter");
  await expect(copy.nth(1)).toHaveText("Copied");
  expect(await page.evaluate(() => document.body.dataset.copied)).toBe(
    second.url,
  );
  await page.evaluate(() => {
    navigator.clipboard.writeText = async () => {
      throw Error("Denied");
    };
  });
  await copy.first().click();
  await expect(editor).toContainText(posting.url);
});

test("site refusals, unsupported listings and missing postings never look empty", async ({
  page,
}) => {
  let answer = empty;
  const { button, editor } = await openPreview(page, async () => answer);
  const cases: [Partial<Result>, string][] = [
    [{ status: "robots_invalid" }, "could not read the site’s robots.txt"],
    [{ status: "robots_unavailable" }, "robots.txt did not answer"],
    [{ status: "sitemap_unsupported" }, "only a plain XML sitemap"],
    [{ status: "sitemap_denied" }, "forbids this sitemap"],
    [{ status: "sitemap_unavailable" }, "The sitemap did not answer"],
    [
      { status: "unsupported", rejected: 3 },
      "3 with an address chai cannot use",
    ],
    [{ status: "denied", eligible: 1, denied: 1 }, "forbids these pages"],
    [
      { status: "unavailable", eligible: 1, attempted: 1, unavailable: 1 },
      "The job pages did not answer",
    ],
    [
      { status: "missing", eligible: 2, attempted: 2, missing: 2 },
      "2 without one clear job",
    ],
    [{ status: "provider_paused" }, "Tests of sitemaps are turned off"],
    [{ status: "provider_interval" }, "Settings, Job sites and version"],
    [
      {
        ...partial,
        status: "provider_cooldown",
        retry_at: "2032-01-03T22:17:48.000001+00:00",
      },
      "The site asked chai to wait",
    ],
  ];
  for (const [result, text] of cases) {
    answer = { ...empty, ...result };
    await button.click();
    await expect(editor).toContainText(text);
    await expect(editor).not.toContainText("No job page has this path");
  }
  await expect(editor).toContainText(posting.title);
  await expect(editor).toContainText(
    await page.evaluate(() =>
      new Date("2032-01-03T22:17:49Z").toLocaleString(),
    ),
  );
});

test("server validation, holds and permission errors show safe guidance", async ({
  page,
}) => {
  let code = "invalid_url";
  const { button, url, path, editor } = await openPreview(page, async () => ({
    status: code === "forbidden" ? 403 : code.startsWith("invalid") ? 422 : 409,
    error: { code, message: input.url },
  }));
  await button.click();
  await expect(url).toBeFocused();
  code = "invalid_job_path";
  await button.click();
  await expect(path).toBeFocused();
  for (const [reason, advice] of [
    ["recovery_required", "look at your data"],
    ["automation_paused", "Let it go on"],
    ["providers_closed", "may not open job sites"],
    ["forbidden", "Sign in again"],
    ["request_failed", "The test did not work"],
  ]) {
    code = reason;
    await button.click();
    await expect(editor).toContainText(advice);
    await expect(editor).not.toContainText(input.url);
  }
});

test("the test of a sitemap is absent for non-owners", async ({ page }) => {
  await page.route("/api/v1/workspace", (route) =>
    route.fulfill({ json: { actor: "agent:synthetic" } }),
  );
  await go(page, "sources/add");
  await settled(page);
  await expect(page.getByRole("radio", { name: "A feed" })).toBeVisible();
  await expect(page.getByRole("button", { name: /sitemap/ })).toHaveCount(0);
});

test("editing or copying a source never offers the test of a sitemap", async ({
  page,
}) => {
  await go(page, "sources");
  const [{ id }] = (await call(page, "/sources?limit=1")).items;
  for (const [change, title, button] of [
    ["edit", "Edit a source", "Save"],
    ["copy", "Add a source", "Test it"],
  ]) {
    await go(page, `sources/add?${change}=${id}`);
    const editor = page.getByRole("dialog", { name: title });
    await expect(editor.getByRole("button", { name: button })).toBeVisible();
    await expect(editor.getByRole("button", { name: /sitemap/ })).toHaveCount(
      0,
    );
    await editor.getByRole("button", { name: "Cancel" }).click();
    await expect(editor).toBeHidden();
  }
});

test("failed owner refresh leaves neither jobs nor a button that saves", async ({
  page,
}) => {
  const { button, editor, requests } = await openPreview(
    page,
    async () => partial,
  );
  await page.route("/api/v1/workspace", (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden" } } }),
  );
  await button.click();
  await expect(editor).toContainText("Sign in again");
  await expect(button).toBeDisabled();
  await expect(editor.getByRole("button", { name: KEEP })).toHaveCount(0);
  await expect(editor).not.toContainText(posting.title);
  expect(requests).toHaveLength(1);
});

test("switching to a sitemap stops further company detail requests", async ({
  page,
}) => {
  const { button, editor, back, expert, requests } = await openPreview(page);
  const listing = Promise.withResolvers<void>();
  const calls: string[][] = [];
  await page.route("/api/v1/sources/preview", async (route) => {
    calls.push(route.request().postDataJSON().only);
    await listing.promise;
    await route.fulfill({
      json: {
        kind: "greenhouse",
        total: 1,
        preview_limit: 20,
        items: [{ title: "Teacher", source_key: "school:1" }],
        diagnostics: [],
      },
    });
  });
  await back.click();
  await editor.getByRole("button", { name: "Go on" }).click();
  await editor
    .getByLabel("Their careers page")
    .fill("https://example.org/careers");
  await button.click();
  await expect.poll(() => calls).toEqual([[]]);
  await back.click();
  await back.click();
  await expert.click();
  listing.resolve();
  await settled(page);
  await expect(editor).not.toContainText("Teacher");
  expect(calls).toEqual([[]]);
  expect(requests).toEqual([]);
});
