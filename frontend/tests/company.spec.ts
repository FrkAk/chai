import { goTimed, hold, job, slip } from "./ads";
import { companyAd, companySearch, webProfile } from "./company";
import { expect, test } from "./fixtures";
import { allow, program, showChecks } from "./matching";
import { comeBack, findings, fitsViewport, go, settled } from "./session";

test("reading a job marked Fits looks its company up once, without a question", async ({
  page,
}) => {
  const { state, data, writes, id, section } = await companyAd(page);
  data.due = true;
  const { digest } = data;
  await goTimed(page, `jobs?job=${id}`);
  await expect(
    section.getByRole("button", { name: "Look up this company" }),
  ).toBeVisible();
  await expect(section.getByRole("status")).toHaveCount(0);
  expect(writes).toEqual([]);
  await page.clock.fastForward(5_000);
  await expect(section.getByRole("status")).toHaveText(
    "A company search is running.",
  );
  await expect(
    section.getByRole("button", { name: "Searching" }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(writes).toEqual([
    {
      action: "open",
      job_id: id,
      digest,
      provider: "codex",
      account: "reader@example.org",
      login_version: "c".repeat(64),
    },
  ]);
  state.profile = { ...webProfile(), program: "codex" };
  data.running = null;
  await page.clock.fastForward(2_000);
  await expect(section).toContainText("Codex found this on the web");
  await expect(
    section.getByRole("button", { name: "Look again" }),
  ).toBeVisible();
  await expect(section.getByRole("status")).toHaveCount(0);
  // A page that stays open starts no second search, whatever the server says then.
  data.due = true;
  await page.clock.fastForward(60_000);
  await settled(page);
  expect(writes).toHaveLength(1);
});

test("a job left before five seconds starts no company search", async ({
  page,
}) => {
  const { data, writes, id, section } = await companyAd(page);
  const next = await job(page, "Data analyst", { company: "Example Hills" });
  data.due = true;
  await goTimed(page, `jobs?job=${id}`);
  const look = section.getByRole("button", { name: "Look up this company" });
  await expect(look).toBeVisible();
  await page.clock.fastForward(3_000);
  await go(page, `jobs?job=${next.id}`);
  await expect(page.locator("h1")).toHaveText("Data analyst");
  await expect(look).toBeVisible();
  await page.clock.fastForward(3_000);
  await settled(page);
  expect(writes).toEqual([]);
  await page.clock.fastForward(3_000);
  await expect
    .poll(() => writes.map(({ action, job_id }) => [action, job_id]))
    .toEqual([["open", next.id]]);
});

test("a company search waits until the harness of the job checks is known", async ({
  page,
}) => {
  const { programs, data, writes, id, section } = await companyAd(page);
  programs.claude = program("signed_in", { account: "other@example.org" });
  await showChecks(page, "judging", { harness: "codex" });
  const known = hold();
  await page.route("**/api/v1/matching", async (route) => {
    await known.held;
    await route.fallback();
  });
  data.due = true;
  await page.clock.install();
  await page.goto("about:blank");
  const read = page.waitForResponse(/\/api\/v1\/ai(\?|$)/);
  await go(page, `jobs?job=${id}`);
  await read;
  await expect(section).toBeVisible();
  await page.clock.fastForward(6_000);
  await expect(section.getByRole("status")).toHaveCount(0);
  expect(writes).toEqual([]);
  known.release();
  await expect.poll(() => writes).toMatchObject([{ provider: "codex" }]);
});

test("opening a job starts nothing and asks nothing without a yes, or when nothing is due", async ({
  page,
}) => {
  const { programs, data, writes, id, section } = await companyAd(page);
  const look = section.getByRole("button", { name: "Look up this company" });
  await goTimed(page, `jobs?job=${id}`);
  await expect(look).toBeVisible();
  await page.clock.fastForward(6_000);
  await settled(page);
  expect(writes).toEqual([]);
  data.due = true;
  programs.codex.permission = null;
  await allow(page, "codex", null, false);
  const read = page.waitForResponse(/\/api\/v1\/ai(\?|$)/);
  await page.reload();
  await read;
  await expect(look).toBeVisible();
  await page.clock.fastForward(6_000);
  await settled(page);
  expect(writes).toEqual([]);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a press asks for the harness once, then looks the company up", async ({
  page,
}) => {
  const { programs, data, writes, id, section } = await companyAd(page);
  data.due = true;
  programs.codex.permission = null;
  await allow(page, "codex", null, false);
  await goTimed(page, `jobs?job=${id}`);
  const look = section.getByRole("button", { name: "Look up this company" });
  await look.press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Not now" }).click();
  await expect(dialog).toHaveCount(0);
  expect(writes).toEqual([]);
  await look.press("Enter");
  await page.clock.fastForward(6_000);
  await dialog.getByRole("button", { name: "Use Codex" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    section.getByRole("button", { name: "Searching" }),
  ).toBeVisible();
  expect(writes).toMatchObject([
    { action: "check", job_id: id, provider: "codex" },
  ]);
});

for (const [found, ends] of [
  ["the yes given elsewhere", "looks the company up"],
  ["no yes", "asks"],
  ["a failure", "asks"],
]) {
  test(`a press waits for a late look at the harness, and with ${found} it ${ends}`, async ({
    page,
  }) => {
    const { programs, writes, id, section } = await companyAd(page);
    programs.codex.permission = null;
    await goTimed(page, `jobs?job=${id}`);
    const look = section.getByRole("button", { name: "Look up this company" });
    await look.click();
    const dialog = page.getByRole("dialog");
    const question = dialog.getByRole("heading", {
      name: "May chai use Codex?",
    });
    await expect(question).toBeVisible();
    await dialog.getByRole("button", { name: "Not now" }).click();
    await expect(dialog).toHaveCount(0);

    if (found === "the yes given elsewhere") programs.codex = program();
    const late = hold();
    await page.route(/\/api\/v1\/ai(\?|$)/, async (route) => {
      await late.held;
      return found === "a failure"
        ? route.fulfill({ status: 403, json: {} })
        : route.fallback();
    });
    await comeBack(page);
    const text = page.waitForResponse("**/api/v1/profiles?**");
    await look.click();
    await (await text).finished();
    await expect(dialog).toContainText("Getting it ready");
    await page.clock.runFor(1_000);
    await expect(question).toHaveCount(0);
    expect(writes).toEqual([]);
    late.release();
    if (found === "the yes given elsewhere") {
      await expect(dialog).toHaveCount(0);
      expect(writes).toMatchObject([{ action: "check", job_id: id }]);
      return;
    }
    await expect(question).toBeVisible();
    expect(writes).toEqual([]);
  });
}

test("See what goes shows the exact words before a company search", async ({
  page,
}) => {
  const { programs, data, writes, id, section } = await companyAd(page);
  programs.claude = program("signed_in", { account: "other@example.org" });
  await go(page, `jobs?job=${id}`);
  await section.getByRole("button", { name: "See what goes" }).press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("group", { name: "The text chai sends" }),
  ).toHaveText(data.sent!);
  await expect(dialog).toContainText(
    "This uses your plan. Other sites may see the search words.",
  );
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  expect(writes).toEqual([]);
  await dialog.getByRole("button", { name: "Look it up" }).press("Enter");
  await expect(dialog).toHaveCount(0);
  await expect(section).toContainText("A company search is running.");
  expect(writes).toMatchObject([{ action: "check", digest: "a".repeat(64) }]);
});

test("a job says Searching only for its own company, and why it waits for another", async ({
  page,
}) => {
  const { data, writes, id, section } = await companyAd(page);
  for (const [running, button, reason] of [
    ["waiting", "Please wait", "A company search is waiting."],
    [
      "another",
      "Please wait",
      "Chai is searching for another company. You can look this one up after that.",
    ],
    [
      "busy",
      "Please wait",
      "Chai is busy for a moment. You can look this one up after that.",
    ],
    ["company", "Searching", "A company search is running."],
  ] as const) {
    data.running = running;
    await page.goto("about:blank");
    await go(page, `jobs?job=${id}`);
    await expect(section.getByRole("status")).toHaveText(reason);
    await section.getByRole("button", { name: button }).press("Enter");
  }
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("a failed company search says why and keeps earlier findings", async ({
  page,
}) => {
  const { state, data, id, section } = await companyAd(page);
  state.profile = webProfile();
  for (const [code, words] of [
    ["pending_quota", "reached the plan limit"],
    ["unusable_answer", "couldn’t use the results"],
    ["account_changed", "The sign-in changed"],
    ["something_new", "The last company search failed."],
  ]) {
    data.code = code;
    await page.goto("about:blank");
    await go(page, `jobs?job=${id}`);
    await expect(section.getByRole("status")).toContainText(words);
    await expect(section).toContainText("Claude Code found this on the web");
    await expect(
      section.getByRole("button", { name: "Look again" }),
    ).toBeVisible();
  }
});

test("a single ad can show dated sources without local facts and forget them only after a question", async ({
  page,
}) => {
  const away: string[] = [];
  await page.route(
    (url) => url.hostname !== "127.0.0.1",
    (route) => {
      away.push(route.request().url());
      return route.abort();
    },
  );
  const { state, id, section } = await companyAd(page);
  state.profile = webProfile();
  const hostile =
    "<img src=https://example.com/x>" + "Öffnungszeiten".repeat(13);
  state.profile.lines.push({
    kind: "office",
    text: hostile,
    url: "javascript:alert(1)",
    site: "Unsafe",
    date: null,
  });
  await go(page, `jobs?job=${id}`);
  await expect(section).toContainText(hostile);
  await expect(section).toContainText(
    /On 3 May(?: 2025)?, Claude Code found this on the web\. Open the source before relying on it\./,
  );
  await expect(section).toContainText("Out of date.");
  await expect(section.getByRole("link", { name: /Unsafe/ })).toHaveCount(0);
  const source = section.getByRole("link", { name: /example.org.*1 March/ });
  await expect(section.getByText("Sources")).toBeVisible();
  const marks = section.getByRole("button", { name: "Source 1, example.org" });
  await expect(marks).toHaveCount(2);
  await marks.last().press("Enter");
  await expect(source).toBeFocused();
  await expect(source).toBeInViewport();
  for (const target of [marks.first(), source]) {
    const box = await target.boundingBox();
    expect(Math.min(box!.width, box!.height)).toBeGreaterThanOrEqual(24);
  }
  await expect(source).toHaveAttribute("target", "_blank");
  await expect(source).toHaveAttribute("rel", "noreferrer noopener");
  await expect(source).toHaveAttribute("href", "https://example.org/about");
  await expect(
    section.getByRole("link", { name: /No date given/ }),
  ).toBeVisible();
  await fitsViewport(page);
  expect(await findings(page)).toEqual([]);
  expect(away).toEqual([]);
  const forget = section.getByRole("button", { name: "Forget this" });
  await forget.press("Enter");
  await expect(page.getByRole("dialog")).toContainText(
    "Remove web results and stop automatic searches for every employer with this name, in all cities? Your ads and notes stay.",
  );
  await page.getByRole("button", { name: "Keep it" }).press("Enter");
  await expect(forget).toBeFocused();
  expect(state.writes).toEqual([]);
  await forget.click();
  await page.getByRole("button", { name: "Forget it" }).click();
  await expect(
    section.getByRole("button", { name: "Look up this company" }),
  ).toBeVisible();
  expect(state.writes).toEqual([
    {
      action: "delete",
      job_id: id,
      digest: state.data.digest,
      expected_version: 1,
    },
  ]);
});

test("the demo keeps dated facts after an empty refresh without inviting a search", async ({
  page,
}) => {
  const { data, writes } = await companySearch(page);
  data.code = "demo";
  data.sent = data.digest = null;
  await go(page, "today");
  const { id } = await job(page, "Developer");
  const profile = { ...webProfile(), attempted_at: "2025-08-03T12:00:00Z" };
  await page.route(`**/jobs/${id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile } }),
  );
  await go(page, `jobs?job=${id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toContainText("Searched again on 3 August");
  await expect(section).toContainText("Claude Code found this on the web");
  await expect(section.getByRole("button", { name: /^Look/ })).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("a source number stays beside the last word and keeps the lines even", async ({
  page,
}) => {
  await companySearch(page);
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  const profile = webProfile();
  const [line] = profile.lines;
  // Some of these end at the edge of the column, whatever its width.
  profile.lines = Array.from({ length: 24 }, (_, i) => ({
    ...line,
    text: `They plan routes for buses ${"i".repeat(i)} home.`,
  }));
  await page.route(`**/jobs/${id}/employer`, async (route) => {
    const response = await route.fetch();
    const { employer } = await response.json();
    await route.fulfill({ json: { employer, profile } });
  });
  await go(page, `jobs?job=${id}`);
  const marks = page.getByRole("button", { name: "Source 1, example.org" });
  await expect(marks).toHaveCount(24);
  const uneven = await marks.evaluateAll((all) =>
    all.flatMap((mark) => {
      const line = mark.closest("p")!;
      const words = document.createRange();
      words.selectNodeContents(line.querySelector("bdi")!);
      const last = [...words.getClientRects()].at(-1)!;
      const box = mark.getBoundingClientRect();
      const beside = box.top < last.bottom && box.bottom > last.top;
      const rows =
        line.offsetHeight / parseFloat(getComputedStyle(line).lineHeight);
      return beside && Math.abs(rows - Math.round(rows)) < 0.05
        ? []
        : [line.textContent];
    }),
  );
  expect(uneven).toEqual([]);
  await fitsViewport(page);
});

test("one switch in Settings turns company searches off and on", async ({
  page,
}) => {
  const { programs, data, writes } = await companySearch(page);
  const { permission } = programs.codex;
  programs.codex.permission = null;
  await go(page, "settings?section=preparation");
  const promise = page.getByText(/a job marked Fits stays open for 5 seconds/);
  await expect(promise).toContainText("Once you allow a harness and a job");
  programs.codex.permission = permission;
  await page.reload();
  await expect(promise).toContainText("When a job marked Fits");
  const control = page.getByRole("switch", { name: "Look up companies" });
  await expect(control).toBeChecked();
  await expect(page.getByText("(9 left)")).toBeVisible();
  await control.press("Enter");
  await expect(control).not.toBeChecked();
  // A press while it is being saved does nothing.
  await expect(control).toHaveAttribute("aria-busy", "false");
  await control.press("Enter");
  await expect(control).toBeChecked();
  await expect(control).toHaveAttribute("aria-busy", "false");
  expect(writes).toEqual([{ action: "off" }, { action: "on" }]);
  expect(data.on).toBe(true);
  await page.route("**/api/v1/profiles", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 503, json: { error: { code: "unavailable" } } })
      : route.fallback(),
  );
  await control.press("Enter");
  await expect(slip(page)).toBeVisible();
  await expect(control).toBeChecked();
});
