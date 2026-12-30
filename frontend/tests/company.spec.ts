import { goTimed, job } from "./ads";
import { companySearch, notice, webProfile } from "./company";
import { expect, test, type Page } from "./fixtures";
import { antigravity, agreed, program, showChecks } from "./matching";
import {
  call,
  comeBack,
  findings,
  fitsViewport,
  go,
  poll,
  settled,
} from "./session";

test("a blank model draft still needs a name after company searches stop", async ({
  page,
}) => {
  const { data, programs } = await companySearch(page);
  data.allowed = "claude";
  programs.antigravity = antigravity();
  await showChecks(page, "judging", { harness: "codex" });
  await page.goto("/health");
  await call(page, "/preparation", "PATCH", {
    provider: "claude",
    model: "opus",
  });
  await go(page, "settings?section=preparation");
  const models = page.getByRole("region", { name: "Model and effort" });
  const claude = models.getByLabel(
    "Model for CVs, skills, chat, company searches and search suggestions, Claude Code",
  );
  await expect(
    models.getByText("Other harnesses on this computer"),
  ).toBeVisible();
  await expect(claude).toHaveValue("opus");
  await claude.selectOption("Another one…");
  await page.getByRole("button", { name: "Stop company searches" }).click();
  await expect(
    models.getByText("Other harnesses on this computer (unsaved changes)"),
  ).toBeVisible();
  const name = models.getByLabel("Name of the model");
  await expect(name).toBeHidden();
  await models.getByRole("button", { name: "Save", exact: true }).click();
  await expect(name).toBeFocused();
  expect((await call(page, "/preparation")).models.claude).toBe("opus");
  await name.fill("example-model");
  await models.getByRole("button", { name: "Save", exact: true }).click();
  await expect
    .poll(async () => (await call(page, "/preparation")).models.claude)
    .toBe("example-model");
});

test("the other model tables wait for company search status", async ({
  page,
}) => {
  const { data, programs } = await companySearch(page);
  data.allowed = "claude";
  programs.antigravity = antigravity();
  await showChecks(page, "judging", { harness: "codex" });
  const status = Promise.withResolvers<void>();
  const requested = Promise.withResolvers<void>();
  await page.route("**/api/v1/profiles", async (route) => {
    requested.resolve();
    await status.promise;
    await route.fallback();
  });
  try {
    await go(page, "settings?section=preparation");
    await requested.promise;
    const models = page.getByRole("region", { name: "Model and effort" });
    await expect(
      models.getByLabel("Model for Everything else, Codex"),
    ).toBeVisible();
    const fold = models.getByText("Other harnesses on this computer");
    await expect(fold).toHaveCount(0);
    status.resolve();
    await expect(fold).toBeVisible();
    await expect(
      models.getByRole("columnheader", { name: "Claude Code" }),
    ).toBeVisible();
    await expect(
      models.getByRole("columnheader", { name: "Antigravity" }),
    ).toHaveCount(0);
  } finally {
    status.resolve();
  }
  await page.route("**/api/v1/profiles", (route) =>
    route.fulfill({ status: 503, json: { error: { code: "unavailable" } } }),
  );
  await page.reload();
  await expect(
    page.getByText("Could not read the company search"),
  ).toBeVisible();
  await page.getByText("Other harnesses on this computer").click();
  const models = page.getByRole("region", { name: "Model and effort" });
  await expect(
    models.getByRole("columnheader", { name: "Claude Code" }),
  ).toBeVisible();
  await expect(
    models.getByRole("columnheader", { name: "Antigravity" }),
  ).toBeVisible();
});

test("permission from another window replaces a local choice and its account", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  await goTimed(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Claude/ }).check();
  await expect(section).toContainText("other@example.org");
  await expect(section).toContainText("Opus");
  await expect(section).not.toContainText(
    "tries once more within the daily limit",
  );
  data.allowed = "codex";
  await poll(page);
  await expect(section).toContainText("Company searches are on.");
  await expect(section).toContainText("Codex · Luna");
  await expect(section).toContainText("tries once more within the daily limit");
  await expect(section).toContainText("reader@example.org");
  await expect(section).toContainText(notice);
  await expect(section).not.toContainText(/Claude|Opus|other@example.org/);
});

test("changing the Claude model suspends its company searches and keeps Stop", async ({
  page,
}) => {
  const { data, writes } = await companySearch(page);
  data.allowed = "claude";
  await page.goto("/health");
  await call(page, "/matching", "PATCH", {
    expected_version: 0,
    enabled: true,
    allowed: true,
    provider: "codex",
    daily_limit: 150,
    account: "reader@example.org",
    agreed: await agreed(page, "codex"),
  });
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await expect(section).toContainText("Company searches are on.");
  const model = page.getByLabel(
    "Model for CVs, skills, chat, company searches and search suggestions, Claude Code",
  );
  await expect(model).toBeVisible();
  await expect(page.getByText("Other harnesses on this computer")).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("region", { name: "Model and effort" }),
  ).toContainText("Codex uses Luna for company searches");
  await model.selectOption("Sonnet");
  data.provider = "claude";
  data.allowed = null;
  data.code = "choice_changed";
  data.model = "sonnet";
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(section).toContainText("model or effort changed");
  await expect(section).toContainText("Claude Code · Sonnet");
  await expect(section).not.toContainText("Company searches are on.");
  await expect(
    section.getByRole("button", { name: "Allow company searches" }),
  ).toBeVisible();
  await section
    .getByRole("button", { name: "Stop company searches" })
    .press("Enter");
  await expect(section.getByText("Choose a harness")).toBeVisible();
  expect(writes).toEqual([{ action: "stop", digest: data.digest }]);
});

test("check the sign-in here even when only company searches use Codex", async ({
  page,
}) => {
  const { programs } = await companySearch(page);
  programs.codex = program("not_installed");
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await expect(section.getByRole("radio", { name: /^Codex/ })).toHaveCount(0);
  await expect(section.getByRole("link", { name: "Get Codex" })).toBeVisible();
  await expect(section).not.toContainText("Sign in");
  const check = section.getByRole("button", { name: "Look again" });
  programs.codex = program("signed_out");
  await check.press("Enter");
  await section.getByRole("radio", { name: /^Codex/ }).check();
  await expect(section).toContainText("Codex is signed out");
  await expect(section).toContainText("codex login");
  programs.codex = program();
  await check.press("Enter");
  await expect(
    section.getByRole("button", { name: "Allow company searches" }),
  ).toBeVisible();
});

test("the owner sees and allows an unnamed account explicitly", async ({
  page,
}) => {
  const { programs, writes, data } = await companySearch(page);
  programs.codex = program("signed_in", { account: null });
  await goTimed(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Codex/ }).check();
  const warning =
    "Codex does not show its account. This permission covers any account signed in to it.";
  await expect(section).toContainText(warning);
  const employer = "If this account comes from your employer";
  await expect(section).toContainText(employer);
  await section
    .getByRole("button", { name: "Allow company searches" })
    .press("Enter");
  await expect(section).toContainText("Company searches are on.");
  await expect(section).toContainText(warning);
  expect(writes).toEqual([
    {
      action: "allow",
      provider: "codex",
      account: null,
      login_version: null,
      notice,
      digest: data.digest,
    },
  ]);
  let answer = () => {};
  const waiting = new Promise<void>((done) => (answer = done));
  let reads = 0;
  await page.route(/\/api\/v1\/ai\?refresh=true$/, async (route) => {
    reads++;
    await waiting;
    await route.fallback();
  });
  // The page still reads the search after Allow. That read must not see the change below.
  await settled(page);
  programs.codex = program();
  data.provider = "codex";
  data.allowed = null;
  data.code = "account_changed";
  await poll(page);
  await expect(section).toContainText("does not show the sign-in you allowed");
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await expect(section).not.toContainText(warning);
  await expect(section).not.toContainText("reader@example.org");
  await expect(allow).toHaveCount(0);
  await expect(
    section.getByRole("button", { name: "Stop company searches" }),
  ).toBeEnabled();
  answer();
  await expect(section).toContainText("reader@example.org");
  await expect(section).not.toContainText(warning);
  await poll(page);
  await settled(page);
  expect(reads).toBe(1);
  await allow.press("Enter");
  await expect.poll(() => writes[1]?.account).toBe("reader@example.org");
});

test("a returning window asks again before allowing another company workspace", async ({
  page,
}) => {
  const { programs, writes } = await companySearch(page);
  await goTimed(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  const codex = section.getByRole("radio", { name: /^Codex/ });
  await codex.check();
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await expect(allow).toBeEnabled();
  programs.codex.login_version = "d".repeat(64);
  await comeBack(page);
  await expect(codex).not.toBeChecked();
  await expect(allow).toHaveCount(0);
  await codex.check();
  await allow.click();
  await expect.poll(() => writes[0]?.login_version).toBe("d".repeat(64));
});

test("a suspended company search can be renewed after another workspace change", async ({
  page,
}) => {
  const { programs, data, writes } = await companySearch(page);
  data.provider = "codex";
  data.code = "account_changed";
  await goTimed(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await expect(allow).toBeEnabled();
  programs.codex.login_version = "d".repeat(64);
  await comeBack(page);
  await expect(allow).toHaveCount(0);
  await section.getByRole("button", { name: "Use this sign-in" }).click();
  expect(writes).toEqual([]);
  await allow.click();
  await expect.poll(() => writes[0]?.login_version).toBe("d".repeat(64));
});

test("a workspace without an address keeps its own permission", async ({
  page,
}) => {
  const { programs, writes } = await companySearch(page);
  programs.codex = program("signed_in", {
    account: null,
    login_version: "e".repeat(64),
  });
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Codex/ }).check();
  await expect(section).toContainText(
    "This permission covers only this workspace.",
  );
  await section.getByRole("button", { name: "Allow company searches" }).click();
  await expect
    .poll(() => writes[0])
    .toMatchObject({ account: null, login_version: "e".repeat(64) });
});

test("a failed account check hides the old name until Look again succeeds", async ({
  page,
}) => {
  const { programs, data, writes } = await companySearch(page);
  data.allowed = "codex";
  await goTimed(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await expect(section).toContainText("Allowed for reader@example.org");
  await expect(section).toContainText("employer, they may see the searches.");
  programs.codex = program("signed_in", { account: "new@example.org" });
  data.allowed = null;
  data.provider = "codex";
  data.code = "account_changed";
  let reads = 0;
  await page.route(/\/api\/v1\/ai\?refresh=true$/, (route) =>
    ++reads === 1 ? route.fulfill({ status: 403, json: {} }) : route.fallback(),
  );
  await poll(page);
  await expect(section).toContainText("does not show the sign-in you allowed");
  await settled(page);
  await poll(page);
  await settled(page);
  expect(reads).toBe(1);
  await expect(section).not.toContainText(
    /@example.org|does not show its account/,
  );
  await expect(
    section.getByRole("button", { name: "Stop company searches" }),
  ).toBeEnabled();
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await expect(allow).toHaveCount(0);
  await section.getByRole("button", { name: "Look again" }).press("Enter");
  await expect(section).toContainText("new@example.org");
  await allow.press("Enter");
  await expect.poll(() => writes[0]?.account).toBe("new@example.org");
  expect(reads).toBe(2);
});

test("Claude Code can use a different model when a company search is refused", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  data.allowed = "claude";
  data.code = "model_unavailable";
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await expect(section).toContainText(
    "In Settings, choose another model in the Claude Code table.",
  );
  await expect(
    page.getByLabel("Model for Everything else, Claude Code"),
  ).toBeVisible();
});

test("a refused model leaves a way to switch programs without job checks", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  data.allowed = "codex";
  data.code = "model_unavailable";
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await expect(section).toContainText(
    "stop company searches and choose another harness",
  );
  expect(await call(page, "/matching")).toMatchObject({
    enabled: false,
    harness: null,
  });
  await section.getByRole("button", { name: "Stop company searches" }).click();
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Claude/ }).check();
  await expect(section).toContainText("Opus");
});

test("the permission covers the displayed account, model and notice, even after a conflict", async ({
  page,
}) => {
  const state = await companySearch(page);
  state.data.companies = 0;
  state.data.sent = "Companies: []";
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Codex/ }).check();
  await expect(section).toContainText("No companies are due.");
  await expect(section).toContainText("Codex · Luna");
  await expect(section).toContainText(
    "Chai asks Codex to use saved pages only.",
  );
  await expect(section.getByText(notice)).toBeVisible();
  await section.getByText("What chai would send").click();
  await expect(section.getByText(notice)).toHaveCount(2);
  await expect(section.getByText(/reader@example.org/)).toHaveCount(1);
  await expect(section.getByText(/Codex · Luna/)).toHaveCount(1);
  await expect(section).toContainText(state.data.sent);
  await fitsViewport(page);
  expect(state.writes).toEqual([]);
  state.refuse = true;
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await allow.press("Enter");
  await expect(page.getByText("Read the company search again.")).toBeVisible();
  await allow.press("Enter");
  const stop = section.getByRole("button", { name: "Stop company searches" });
  await expect(stop).toBeVisible();
  expect(state.writes[1]).toEqual({
    action: "allow",
    digest: "b".repeat(64),
    provider: "codex",
    account: "reader@example.org",
    login_version: "c".repeat(64),
    notice,
  });
  await stop.click();
  await expect(stop).toHaveCount(0);
  await expect(section.getByText("Choose a harness")).toBeVisible();
  expect(state.writes.map((w) => w.action)).toEqual(["allow", "allow", "stop"]);
});

test("Allow says how to resume when chai pauses after the preview", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  await page.route("**/api/v1/profiles**", (route) => {
    if (route.request().method() !== "POST" || !data.available)
      return route.fallback();
    data.available = false;
    return route.fulfill({
      status: 409,
      json: {
        error: {
          status: 409,
          code: "unavailable",
          message: "Resume chai on this computer first.",
        },
      },
    });
  });
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Codex/ }).check();
  const allow = section.getByRole("button", { name: "Allow company searches" });
  await allow.press("Enter");
  await expect(
    page.getByText("Resume chai on this computer first."),
  ).toBeVisible();
  await expect(allow).toHaveCount(0);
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
  const state = await companySearch(page);
  state.data.allowed = "codex";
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
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  await page.route(`**/jobs/${id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile: state.profile } }),
  );
  await go(page, `jobs?job=${id}`);
  const section = page.getByRole("region", { name: "At this employer" });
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
  await expect(section.getByText(/Luna|daily limit|company name/)).toHaveCount(
    0,
  );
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

/** An ad whose employer profile and company search are supplied by the test. */
async function companySearchAd(page: Page) {
  const state = await companySearch(page);
  state.data.allowed = "codex";
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  await page.route(`**/jobs/${id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile: state.profile } }),
  );
  const section = page.getByRole("region", { name: "At this employer" });
  return { state, id, section };
}

test("a company search shows what goes, then reports nothing found or a plan limit", async ({
  page,
}) => {
  const { state, id, section } = await companySearchAd(page);
  await goTimed(page, `jobs?job=${id}`);
  await section.getByText("What chai sends").click();
  await expect(section).toContainText("https://example.org/careers");
  await expect(section).toContainText("Codex · Luna");
  await expect(section).toContainText("outside the daily limit");
  await expect(section).toContainText("Chai sends the company name");
  await expect(section).not.toContainText("If you allow");
  const digest = state.data.digest;
  await section
    .getByRole("button", { name: "Look up this company" })
    .press("Enter");
  await expect(section).toContainText("A company search is running");
  const searching = section.getByRole("button", { name: "Searching" });
  await expect(searching).toBeFocused();
  expect(state.writes).toEqual([
    { action: "check", job_id: id, digest, expected_version: 0 },
  ]);
  state.profile = { ...webProfile(), program: "codex", lines: [] };
  state.data.digest = "d".repeat(64);
  state.data.running = null;
  // Let the running search poll before the employer’s regular refresh.
  await settled(page);
  await page.clock.fastForward(2_000);
  await expect(section).toContainText("Codex found nothing on the web");
  await expect(section).not.toContainText("Open the source");
  const again = section.getByRole("button", { name: "Look again" });
  await expect(again).toBeFocused();
  await again.press("Enter");
  await expect(section).toContainText("A company search is running");
  await expect(searching).toBeFocused();
  state.data.digest = "e".repeat(64);
  state.data.running = null;
  state.data.code = "pending_quota";
  await settled(page);
  await page.clock.fastForward(2_000);
  await expect(section).toContainText(
    "last company search reached the plan limit",
  );
  await expect(again).toBeFocused();
});

test("an unusable company search keeps earlier findings when there are any", async ({
  page,
}) => {
  const { state, id, section } = await companySearchAd(page);
  state.profile = webProfile();
  state.data.code = "unusable_answer";
  await go(page, `jobs?job=${id}`);
  await expect(section).toContainText("couldn’t use all the results");
  await expect(section).toContainText("Claude Code found this on the web");
  await expect(section).not.toContainText("found nothing on the web");
  state.profile = null;
  await page.reload();
  await expect(section).toContainText("couldn’t use all the results");
  await expect(section).not.toContainText(
    /found this on the web|found nothing on the web/,
  );
});

test("a company search explains when it was stopped or ran out of time", async ({
  page,
}) => {
  const { state, id, section } = await companySearchAd(page);
  state.data.code = "restricted_page";
  await go(page, `jobs?job=${id}`);
  await expect(section).toContainText(
    "stopped the company search because the agent tried to open Kununu, Glassdoor or LinkedIn",
  );
  await expect(section).toContainText("Look again");
  await expect(section).not.toContainText("Check the harness");
  await expect(
    section.getByRole("button", { name: "Look again" }),
  ).toBeEnabled();
  state.data.code = "tool_violation";
  await page.reload();
  await expect(section).toContainText("Check the harness before trying again");
  state.data.code = "timeout";
  await page.reload();
  await expect(section).toContainText("last company search timed out");
  await expect(section).not.toContainText(
    /found this on the web|found nothing on the web/,
  );
});

test("a company search explains why it could not start or finish", async ({
  page,
}) => {
  const { state, id, section } = await companySearchAd(page);
  for (const [code, words] of [
    ["model_unavailable", "couldn’t search the web with this model"],
    ["failed", "couldn’t finish the company search"],
    ["interrupted", "company search was interrupted"],
    ["conflict", "company search changed"],
    ["unavailable", "couldn’t start the company search"],
  ]) {
    state.data.code = code;
    await page.goto("about:blank");
    await go(page, `jobs?job=${id}`);
    await expect(section).toContainText(words);
  }
});

test("a company search points to Settings when the sign-in or permission needs attention", async ({
  page,
}) => {
  const { state, id, section } = await companySearchAd(page);
  state.data.code = "signed_out";
  await go(page, `jobs?job=${id}`);
  await expect(section).toContainText("signed out at the last company search");
  await expect(
    section.getByRole("link", { name: "Check the harness in Settings" }),
  ).toBeVisible();
  state.data.code = "account_changed";
  await page.reload();
  await expect(section).toContainText("Permission needs updating");
  await expect(section.getByRole("button", { name: /Look/ })).toHaveCount(0);
  state.data.code = "global_instructions";
  state.data.provider = "codex";
  state.data.allowed = null;
  await page.reload();
  await expect(
    section.getByRole("link", { name: "Allow company searches in Settings" }),
  ).toBeVisible();
  await expect(section).toContainText("Permission needs updating");
  await expect(section.getByRole("button", { name: /Look/ })).toHaveCount(0);
  state.data.code = null;
  await page.reload();
  await expect(section).toContainText("Permission needs updating");
});

test("the demo keeps dated facts after an empty refresh without inviting a search", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  data.code = "demo";
  data.available = false;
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
  await expect(section).not.toContainText(
    /Allow company searches|resume chai|Look again/,
  );
});

test("a second board with the same name has its own search", async ({
  page,
}) => {
  const state = await companySearch(page);
  await go(page, "today");
  const company = "Example Meadow";
  const first = await job(page, "Developer", {
    company,
    url: "https://boards.greenhouse.io/meadow/jobs/1",
  });
  const second = await job(page, "Designer", {
    company,
    url: "https://boards.greenhouse.io/field/jobs/2",
  });
  await page.route(`**/jobs/${first.id}/employer`, (route) =>
    route.fulfill({ json: { employer: null, profile: webProfile() } }),
  );
  await go(page, `jobs?job=${first.id}`);
  const section = page.getByRole("region", { name: "At this employer" });
  await expect(section).toContainText("Claude Code found this on the web");
  await go(page, `jobs?job=${second.id}`);
  await expect(section).toContainText("company name");
  await expect(section).toContainText("If you allow");
  await expect(section).not.toContainText(
    /found this on the web|found nothing on the web/,
  );
  await expect(section.getByText("Forget this")).toHaveCount(0);
  expect(state.writes).toEqual([]);
});

test("a link on the job arrives at the open choice of a harness for company searches", async ({
  page,
}) => {
  const { programs, data } = await companySearch(page);
  programs.claude = program("signed_out");
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  await go(page, `jobs?job=${id}`);
  const link = page.getByRole("link", {
    name: "Allow company searches in Settings",
  });
  await link.press("Enter");
  const section = page.getByRole("region", { name: "Company searches" });
  const heading = section.getByRole("heading", { name: "Company searches" });
  await expect(heading).toBeFocused();
  await settled(page);
  // At the top, so that the choice below it is in sight.
  expect((await heading.boundingBox())!.y).toBeLessThan(150);
  await expect(section.getByRole("radio", { name: /^Codex/ })).toBeInViewport();
  await expect(section.getByRole("radio", { name: /^Codex/ })).toBeChecked();
  await section.getByRole("button", { name: "Allow company searches" }).click();
  await expect(section).toContainText("Company searches are on.");
  await expect(section.getByText("Choose a harness")).toHaveCount(0);
  data.code = "signed_out";
  await go(page, `jobs?job=${id}`);
  await page
    .getByRole("link", { name: "Check the harness in Settings" })
    .press("Enter");
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport();
});

test("a job says Searching only for its own company, and why it waits for another", async ({
  page,
}) => {
  const { data, writes } = await companySearch(page);
  await go(page, "today");
  const { id } = await job(page, "Data engineer", {
    company: "Example Meadow",
  });
  const section = page.getByRole("region", { name: "At this employer" });
  const settings = page.getByRole("region", { name: "Company searches" });
  const waits = section.getByRole("button", { name: "Please wait" });
  data.running = "busy";
  await go(page, `jobs?job=${id}`);
  await expect(section).toContainText("If you allow");
  await expect(section).not.toContainText(/busy|running/);
  data.allowed = "codex";
  for (const [running, reason] of [
    ["another", "Chai is searching for another company."],
    ["busy", "Chai is busy for a moment."],
  ] as const) {
    data.running = running;
    await page.reload();
    await expect(section.getByRole("status")).toHaveText(
      `${reason} You can look this one up after that.`,
    );
    await waits.press("Enter");
    await expect(section.getByText("Searching", { exact: true })).toHaveCount(
      0,
    );
  }
  await go(page, "settings?section=preparation");
  await expect(settings).toContainText("Company searches are on.");
  await expect(settings).not.toContainText(/busy|is running/);
  data.running = "company";
  await page.reload();
  await expect(settings).toContainText("A company search is running.");
  expect(writes).toEqual([]);
});

test("a source number stays beside the last word and keeps the lines even", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  data.allowed = "codex";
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

test("a queued company search waits on the job and in Settings even while paused", async ({
  page,
}) => {
  const { data } = await companySearch(page);
  await go(page, "today");
  const { id } = await job(page, "Driver", { company: "Example Valley" });
  data.running = "waiting";
  data.allowed = "codex";
  for (const available of [true, false]) {
    data.available = available;
    data.companies = 1;
    await go(page, `jobs?job=${id}`);
    const section = page.getByRole("region", { name: "At this employer" });
    await expect(section).toContainText("A company search is waiting.");
    await expect(section).not.toContainText(/Searching|is running/);
    if (!available) await expect(section).toContainText("resume chai");
    data.companies = 0;
    await go(page, "settings?section=preparation");
    const settings = page.getByRole("region", { name: "Company searches" });
    await expect(settings).toContainText("A company search is waiting.");
    await expect(settings).not.toContainText(/is running|No companies are due/);
    if (!available) await expect(settings).toContainText("resume chai");
  }
});

test("Antigravity shows what starts with a company search and keeps its own permission", async ({
  page,
}) => {
  const { programs, data, writes } = await companySearch(page);
  programs.antigravity = antigravity();
  data.model = "gemini-helium-high";
  await go(page, "settings?section=preparation");
  const section = page.getByRole("region", { name: "Company searches" });
  await section.getByText("Choose a harness").click();
  await section.getByRole("radio", { name: /^Antigravity/ }).check();
  await expect(section).toContainText("Antigravity · Gemini Helium (High)");
  await expect(section).toContainText("tool server “Notes”");
  await section
    .getByRole("button", { name: "Allow company searches" })
    .press("Enter");
  await expect(section).toContainText("Company searches are on.");
  await expect(section).not.toContainText("Google stores");
  expect(writes[0]).toMatchObject({
    provider: "antigravity",
    login_version: programs.antigravity.login_version,
  });
});
