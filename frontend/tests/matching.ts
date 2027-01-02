import type { Schema } from "../src/api/client";
import { expect, type Locator, type Page } from "./fixtures";
import { call, comeBack, settled } from "./session";

type Program = Schema<"AIProgram">;

/** What `GET /ai` says of a program: by default signed in with an invented, allowed account. */
export const program = (
  state: Program["state"] = "signed_in",
  more: Partial<Program> = {},
): Program => ({
  version: state === "not_installed" ? null : "1.2.3",
  state,
  auth_method: null,
  account: state === "signed_in" ? "reader@example.org" : null,
  account_unanswered: false,
  plan: state === "signed_in" ? "Example plan" : null,
  adds_global_instructions: false,
  models: null,
  cleanup_warning: false,
  startup: null,
  permission:
    state === "signed_in"
      ? {
          account: more.account ?? "reader@example.org",
          at: "2026-12-01T09:00:00+00:00",
          current: true,
        }
      : null,
  ...more,
});

/**
 * Answer `GET /ai` with invented programs: the tests' server finds none. The
 * returned object can be changed, for the next read. `PATCH /ai` changes the yes.
 */
export async function showAi(
  page: Page,
  programs: Partial<Schema<"AIPrograms">> = {
    claude: program(),
    codex: program(),
  },
) {
  const shown: Schema<"AIPrograms"> = {
    claude: program("not_installed"),
    codex: program("not_installed"),
    antigravity: program("not_installed"),
    ...programs,
  };
  await page.route(/\/api\/v1\/ai(\?|$)/, (route) => {
    if (route.request().method() === "PATCH") {
      const body: Schema<"HarnessPermission"> = route.request().postDataJSON();
      const { account = null, allowed, provider } = body;
      const at = new Date().toISOString();
      shown[provider].permission = allowed
        ? { account, at, current: true }
        : null;
    }
    return route.fulfill({ json: shown });
  });
  return shown;
}

/** All that goes with a job check, which stands beside the yes to it. */
export const whatGoes = (page: Page) =>
  page.getByRole("dialog", { name: /gets for each ad$/ });
/** Read what goes, and the button that allows it. */
export async function readWhatGoes(page: Page) {
  await page.getByRole("button", { name: "See what goes" }).press("Enter");
  return whatGoes(page).getByRole("button", { name: "Allow and turn on" });
}
/** Allow the job checks as a person does. */
export async function allowChecks(page: Page) {
  await (await readWhatGoes(page)).press("Enter");
  await expect(whatGoes(page)).toHaveCount(0);
}
/** The yes to all that goes as it stands, for a grant without the page. */
export const agreed = async (
  page: Page,
  provider: keyof Schema<"AIPrograms"> = "claude",
) => ({
  model: {
    claude: "sonnet",
    codex: "gpt-6.1-terra",
    antigravity: "gemini-helium-medium",
  }[provider],
  effort: provider === "antigravity" ? null : "medium",
  person_version: (await call(page, "/career/background")).person_version,
});

/** While a new job is checked: only then the AI works. */
export const CHECKING: Partial<Schema<"Matching">> = {
  checking: true,
  runs: [
    {
      purpose: "check_job",
      program: "claude",
      model: "sonnet",
      effort: "medium",
      subject: "JOB-1",
      since: "2026-12-22T09:00:00+00:00",
    },
  ],
};

/** What `GET /matching` says of the work on all waiting jobs: by default the checks stand still. */
export const progress = (
  more: Partial<Schema<"CheckProgress">> = {},
): Schema<"CheckProgress"> => ({
  checked_today: 34,
  reading: [],
  goes_on: false,
  ends_at: null,
  goes_on_at: null,
  later: 0,
  ...more,
});

/** 30 percent of the 5 hours and 41 of the week are used, so the checks wait. */
export const HELD: Schema<"PlanLimits"> = {
  held_by: "short",
  short: {
    minutes: 300,
    used_percent: 30,
    until: "2026-12-22T10:00:00+00:00",
    step: 30,
    asks: true,
    holds: true,
    stops_at: 30,
    goes_past: false,
    answer: null,
    version: 0,
  },
  long: {
    minutes: 10080,
    used_percent: 41,
    until: "2026-12-26T10:00:00+00:00",
    step: 40,
    asks: true,
    holds: false,
    stops_at: 60,
    goes_past: false,
    answer: null,
    version: 0,
  },
};

/**
 * A synthetic status of the checks without running a model or contacting a provider.
 * The frame reads it with every page: load one that is open already again.
 */
export async function showChecks(
  page: Page,
  state: Schema<"Matching">["state"],
  more: Partial<Schema<"Matching">> = {},
) {
  const harness = state === "off" || state === "not_allowed" ? null : "claude";
  const since = "2026-12-22T09:00:00+00:00";
  const asked = ![
    "no_runner",
    "starting",
    "helper_failed",
    "helper_busy",
  ].includes(state);
  const data: Schema<"Matching"> = {
    version: 1,
    harness,
    state,
    enabled: state !== "off",
    daily_limit: 150,
    daily_more: null,
    account: harness ? "reader@example.org" : null,
    background: !!harness,
    models: { claude: null, codex: null, antigravity: null },
    efforts: { claude: null, codex: null, antigravity: null },
    defaults: {
      models: {
        claude: "sonnet",
        codex: "gpt-6.1-terra",
        antigravity: "gemini-helium-medium",
      },
      effort: "medium",
    },
    since,
    resume_at: "2026-12-22T10:00:00+00:00",
    waiting: state === "nothing_waiting" ? 0 : 12,
    recheck: null,
    again: { jobs: 0, now: 0, next_at: null, settling: false },
    asked: [],
    used_today: state === "off" ? 0 : state === "daily_limit" ? 150 : 34,
    progress: progress(),
    runner: asked ? "chai" : null,
    checking: false,
    runs: [],
    runner_seen_at: asked ? since : null,
    plan: null,
    ...more,
  };
  await page.route("**/api/v1/matching", (route) =>
    route.fulfill({ json: data }),
  );
  return data;
}

/** How much of the plan is used, invented: `reads` are the programs asked about. */
export async function showPlan(
  page: Page,
  windows: Schema<"Window">[],
  reads: (string | null)[] = [],
  read_at = new Date(),
) {
  await page.route("**/api/v1/ai/plan?*", (route) => {
    reads.push(new URL(route.request().url()).searchParams.get("program"));
    const json: Schema<"Plan"> = {
      state: windows.length ? "known" : "unknown",
      read_at: read_at.toISOString(),
      windows,
    };
    return route.fulfill({ json });
  });
  return reads;
}

const own = program("signed_in", { account: "own@example.org" });
const other = program("signed_in", { account: "other@example.org" });

/** What can happen elsewhere while a page asks whether something may go to Codex. */
export const MEANWHILE = [
  {
    what: "the other AI is chosen for the job checks",
    ai: { claude: other, codex: own },
    harness: "codex",
    then: { harness: "claude" },
  },
  {
    what: "the other AI is the only one signed in",
    ai: { claude: program("signed_out"), codex: own },
    harness: null,
    then: { ai: { claude: other, codex: program("signed_out") } },
    says: "Codex is signed out.",
    goOn: { role: "radio", name: /^Claude Code/ },
    account: "other@example.org",
  },
  {
    what: "the AI is signed in with another account",
    ai: { claude: program("signed_out"), codex: own },
    harness: null,
    then: { ai: { codex: other } },
    says: "Codex does not show the same account any more.",
    goOn: { role: "radio", name: /^Codex/ },
    account: "other@example.org",
  },
  {
    what: "the AI has new instructions for all its work",
    ai: { claude: program("signed_out"), codex: own },
    harness: null,
    then: { ai: { codex: { ...own, adds_global_instructions: true } } },
    says: "Your instructions for Codex have changed.",
    goOn: { role: "button", name: "Look again" },
    account: "own@example.org",
  },
  {
    what: "another model and effort are chosen",
    ai: { claude: program("signed_out"), codex: own },
    harness: null,
    then: { model: "big-model" },
    says: "Your choice for Codex has changed. It uses big-model with low effort now.",
    goOn: { role: "button", name: "Look again" },
    account: "own@example.org",
  },
] as const;

/**
 * Open a question, let something happen elsewhere, and press where the button
 * `allow` has the focus, by key and by mouse. What a person allows is what
 * they read: this AI and account get it, or nobody does.
 */
export async function allowMeanwhile(
  page: Page,
  { ai, harness, then, ...ends }: (typeof MEANWHILE)[number],
  open: () => Promise<Locator>,
  allow: string,
  sent: () => unknown[],
) {
  const programs = await showAi(page, ai);
  const checks = await showChecks(page, "off", { harness });
  const chosen: Schema<"Preparation"> = {
    version: 1,
    harness: null,
    models: { claude: null, codex: null, antigravity: null },
    efforts: { claude: null, codex: "low", antigravity: null },
    defaults: {
      models: {
        claude: "opus",
        codex: "gpt-6.2-sol",
        antigravity: "gemini-helium-medium",
      },
      effort: "medium",
    },
  };
  await page.route("**/api/v1/preparation", (route) =>
    route.fulfill({ json: chosen }),
  );
  await page.clock.install();
  await page.reload();
  const question = await open();
  const button = question.getByRole("button", { name: allow });
  await expect(question).toContainText("own@example.org");
  const { x, y, width, height } = (await button.boundingBox())!;
  await button.focus();

  if ("ai" in then) Object.assign(programs, then.ai);
  else if ("model" in then) chosen.models.codex = then.model;
  else checks.harness = then.harness;
  const heard = ["ai", "matching", "preparation"].map((path) =>
    page.waitForResponse(
      (answer) => new URL(answer.url()).pathname === `/api/v1/${path}`,
    ),
  );
  await comeBack(page);
  await Promise.all(heard);
  await page.evaluate(
    () =>
      new Promise((drawn) =>
        requestAnimationFrame(() => requestAnimationFrame(drawn)),
      ),
  );

  await page.keyboard.press("Enter");
  if (!("goOn" in ends)) {
    await expect
      .poll(sent)
      .toMatchObject([{ provider: "codex", account: "own@example.org" }]);
    return;
  }
  await expect(question).toContainText(ends.says);
  await expect(button).toHaveCount(0);
  // Beside a dialog that got smaller, this closes it.
  await page.mouse.click(x + width / 2, y + height / 2);
  await settled(page);
  expect(sent()).toEqual([]);
}

/** One program reported cached input. Another ended without a count. */
export async function showUsage(page: Page) {
  const none = { runs: 0, tokens: 0, cached_input_tokens: 0, unreported: 0 };
  const today = { ...none, runs: 1, tokens: 960 };
  const checks = {
    ...none,
    runs: 11,
    tokens: 239200,
    cached_input_tokens: 180100,
  };
  const total = { today, week: { ...checks, runs: 12, tokens: 240160 } };
  const unknown = { ...none, runs: 2, unreported: 2 };
  const reading = { today: unknown, week: unknown };
  const json: Schema<"AIUsage"> = {
    programs: [
      {
        program: "claude",
        total,
        work: {
          check_job: { today: none, week: checks },
          make_cv: { today, week: today },
        },
      },
      { program: "codex", total: reading, work: { read_cv: reading } },
      {
        program: "antigravity",
        total: { today, week: today },
        work: { chat: { today, week: today } },
      },
    ],
  };
  await page.route("**/api/v1/ai/usage", (route) => route.fulfill({ json }));
}

/** One account with named additions and the model labels its harness returned. */
export const antigravity = (more: Partial<Program> = {}) =>
  program("signed_in", {
    login_version: "a".repeat(64),
    models: {
      "gemini-helium-medium": "Gemini Helium (Medium)",
      "gemini-helium-high": "Gemini Helium (High)",
    },
    startup: {
      hooks: ["BeforeTool"],
      servers: ["Notes"],
      plugins: ["Calendar"],
    },
    ...more,
  });
