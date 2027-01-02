import type { Schema } from "../src/api/client";
import { expect, type Page } from "./fixtures";
import { comeBack, settled } from "./session";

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

/** Save or end the yes on the server of the open page too, which sees no harness itself. */
export async function allow(
  page: Page,
  provider: keyof Schema<"AIPrograms">,
  account: string | null = "reader@example.org",
  allowed = true,
) {
  const query = new URLSearchParams({
    provider,
    allowed: String(allowed),
    ...(account && { account }),
  });
  const address = `/__e2e__/harness?${query}`;
  // Only the browser knows an invented address. The tests' own server answers for it.
  const real = new URL(page.url()).hostname === "127.0.0.1";
  const saved = await page.request.post(
    real ? new URL(address, page.url()).href : address,
  );
  if (!saved.ok()) throw Error("Could not save the yes to the harness.");
}

/**
 * Answer `GET /ai` with invented programs: the tests' server finds none. The
 * returned object can be changed, for the next read. `PATCH /ai` changes the yes, which the
 * server knows as well.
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
  for (const provider of ["claude", "codex", "antigravity"] as const) {
    const { permission } = shown[provider];
    if (permission) await allow(page, provider, permission.account);
  }
  await page.route(/\/api\/v1\/ai(\?|$)/, async (route) => {
    if (route.request().method() === "PATCH") {
      const body: Schema<"HarnessPermission"> = route.request().postDataJSON();
      const { account = null, allowed, provider } = body;
      const at = new Date().toISOString();
      shown[provider].permission = allowed
        ? { account, at, current: true }
        : null;
      await allow(page, provider, account, allowed);
    }
    return route.fulfill({ json: shown });
  });
  return shown;
}

/** The switch of the job checks. */
export const checkNew = (page: Page) =>
  page.getByRole("switch", { name: "Check new jobs" });
/** Turn the job checks on as a person does. */
export async function turnOn(page: Page) {
  await checkNew(page).press("Enter");
  await expect(checkNew(page)).toBeChecked();
}
/** The text chai sends with each ad. */
export const whatGoes = (page: Page) =>
  page.getByRole("dialog", { name: /gets for each ad$/ });
/** Open it. */
export async function readWhatGoes(page: Page) {
  await page.getByRole("button", { name: "See what goes" }).press("Enter");
  return whatGoes(page);
}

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
