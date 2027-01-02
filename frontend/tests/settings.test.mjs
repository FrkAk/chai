import { test } from "node:test";
import assert from "node:assert/strict";
// Node strips the types of the source file; it has no React.
const settings = {
  ...(await import("../src/screens/settings/model.ts")),
  ...(await import("../src/screens/settings/shared.ts")),
  ...(await import("../src/screens/settings/ai.ts")),
};
const { chooseAi, HINT, notReady, planWords, problemOf, reported } =
  await import("../src/screens/ai/programs.ts");

// An address agents reach that is not the default: another host and port.
const ORIGIN = "https://chai.example.test:18443/";

test("the clients: Claude Code, Codex and JSON", () => {
  assert.deepEqual(
    settings.CLIENTS.map((client) => client.label),
    ["Claude Code", "Codex", "JSON"],
  );
});

test("claude mcp add names the address and a single-quoted header", () => {
  assert.equal(
    settings.connectSnippet("claude", ORIGIN),
    "claude mcp add --transport http chai-mcp https://chai.example.test:18443/mcp/ \\\n  --header 'Authorization: Bearer ${CHAI_TOKEN}'",
  );
});

test("Codex reads the token from its variable", () => {
  assert.equal(
    settings.connectSnippet("codex", "http://127.0.0.1:18080"),
    "codex mcp add chai-mcp --url http://127.0.0.1:18080/mcp/ \\\n  --bearer-token-env-var CHAI_TOKEN",
  );
});

test("any client: JSON with the address and the header", () => {
  assert.deepEqual(JSON.parse(settings.connectSnippet("json", ORIGIN)), {
    mcpServers: {
      "chai-mcp": {
        type: "http",
        url: "https://chai.example.test:18443/mcp/",
        headers: { Authorization: "Bearer ${CHAI_TOKEN}" },
      },
    },
  });
});

test("only the one-time sheet exports a token, and only a different address needs a line", () => {
  assert.equal(settings.exportLines("http://127.0.0.1:24240/"), "");
  assert.equal(
    settings.exportLines(ORIGIN),
    "export CHAI_URL=https://chai.example.test:18443",
  );
  assert.equal(
    settings.exportLines("http://127.0.0.1:18080", "chai_synthetic"),
    "export CHAI_TOKEN=chai_synthetic\nexport CHAI_URL=http://127.0.0.1:18080",
  );
  assert.equal(
    settings.exportLines("http://127.0.0.1:24240/", "chai_synthetic"),
    "export CHAI_TOKEN=chai_synthetic",
  );
});

test("the first session: three prompts in order", () => {
  assert.deepEqual(
    settings.FIRST_SESSION.map((step) => step.prompt),
    [
      "Go through my new jobs",
      "Prepare the CV and letter for Carbon Ledger",
      "Undo what you did yesterday",
    ],
  );
});

const { matchCommand } = settings;
test("the one-time command names the dashboard only away from the default", () => {
  const command = "CHAI_TOKEN=chai_example uv run chai match --watch --notify";
  assert.equal(matchCommand("chai_example", settings.DEFAULT_ORIGIN), command);
  assert.equal(
    matchCommand("chai_example", "http://chai.localhost:24240"),
    command,
  );
  const remote = "https://chai.example.org";
  assert.equal(
    matchCommand("chai_example", remote),
    `CHAI_URL=${remote} ${command}`,
  );
});

test("plain HTTP start commands are local only", () => {
  for (const host of ["127.0.0.1", "127.1.2.3", "[::1]", "localhost"])
    assert.ok(settings.canStart(new URL(`http://${host}:8080`)));
  for (const host of [
    "192.168.1.5",
    "127.example.org",
    "localhost.example.org",
  ]) {
    assert.equal(settings.canStart(new URL(`http://${host}`)), false);
    assert.ok(settings.canStart(new URL(`https://${host}`)));
  }
});

test("each state of the checks says what happens and what helps, once a job is read that comes first", () => {
  const { standing } = settings;
  const now = new Date("2026-03-08T03:30:00");
  const data = {
    enabled: true,
    harness: "codex",
    account: "reader@example.org",
    checking: false,
    asked: [],
    runs: [],
    progress: { reading: [] },
    waiting: 12,
    used_today: 34,
    daily_limit: 150,
    resume_at: "2026-03-08T14:00:00",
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
  };
  const goesOn = "It goes on by itself at 14:00. New jobs wait in Not checked.";
  const retry = (name) =>
    `${goesOn} If this keeps happening, check for updates to ${name} and check which models your plan includes.`;
  const counts =
    "12 are waiting. Chai counts 34 checks against your limit for the last 24 hours.";
  const states = {
    off: ["Checking is off", "12 jobs wait for a check."],
    account_changed: [
      "Codex does not show the sign-in you allowed",
      "You allowed it only for reader@example.org. It can show another account or workspace now, or none. Nothing is sent until you allow it again.",
    ],
    not_allowed: [
      "Checking waits for your permission",
      "What goes about you has changed. Nothing is sent until you allow it.",
    ],
    providers_closed: ["This is a demo", "It asks no AI."],
    recovery_required: [
      "Checking waits for you",
      "First say whether chai goes on with this data.",
    ],
    automation_paused: [
      "All checks are paused",
      "They go on when chai looks for jobs again.",
      "sources",
    ],
    search_not_described: [
      "Chai does not know what you look for",
      "Write it down first. Codex compares each new job with it.",
      "preferences",
    ],
    no_runner: [
      "Checking does not run yet",
      "Start it on the computer that has Codex.",
      "line",
    ],
    starting: ["Checking starts now", "This takes a few seconds."],
    helper_failed: [
      "Checking stopped several times",
      "Nothing is lost. If it stops again, tell us about it.",
      "retry",
    ],
    helper_busy: [
      "Another chai on this computer uses Codex",
      "This one goes on by itself afterwards.",
    ],
    judging: ["Checking new jobs", counts],
    nothing_waiting: ["No jobs are waiting for a check", undefined],
    daily_limit: ["Your limit of 150 checks a day is reached", goesOn],
    pending_login: [
      "Codex is signed out",
      "Open a terminal, paste this line and sign in. Then come back.",
      "sign_in",
    ],
    pending_quota: ["The limit of your plan is reached", goesOn],
    quota_reserved: [
      "No automatic checks before 14:00",
      "The rest of your plan is left for you. New jobs stay in Not checked.",
    ],
    cli_missing: [
      "Chai did not find Codex",
      "If it is gone, install it again. Chai looks for it again at 14:00.",
      "install",
    ],
    model_unavailable: [
      "Your account does not have this model",
      "Chai asked Codex for Terra. Choose another model below. New jobs wait in Not checked.",
    ],
    failed: ["The last check did not work", retry("Codex")],
    retry_later: [
      "Some jobs could not be checked yet",
      "Chai tries them again at 14:00.",
    ],
    settling: [
      "Checking waits for your changes",
      "You changed what Codex compares jobs with. If you change nothing else, it checks jobs again at 14:00.",
    ],
  };
  for (const [state, [lead, text, step]] of Object.entries(states)) {
    const said = standing(
      {
        ...data,
        state,
        used_today: state === "daily_limit" ? 150 : data.used_today,
      },
      now,
    );
    assert.deepEqual([said.lead, said.text, said.step], [lead, text, step]);
    assert.doesNotMatch(`${lead} ${text}`, /CLI|runner|helper|harness|docs/);
    // While chai reads the last waiting job, the state already says retry_later.
    assert.deepEqual(standing({ ...data, state, checking: true }, now), {
      lead: "Checking a job now",
      text: counts,
    });
  }
  const progress = { reading: [{}, {}, {}] };
  assert.equal(
    standing({ ...data, progress, state: "judging", checking: true }, now).lead,
    "Checking 3 jobs now",
  );
  // One job the person asked for does not turn the checks on, but it can need them.
  const off = { ...data, enabled: false };
  for (const state of ["judging", "pending_quota", "failed"])
    assert.equal(standing({ ...off, state }, now).lead, states.off[0]);
  assert.equal(
    standing({ ...off, state: "pending_login" }, now).lead,
    states.pending_login[0],
  );
  // It is next while the plan holds the others, so they are not said to go on.
  const asked = [{ job_id: "JOB-1", state: "waiting" }];
  assert.equal(
    standing({ ...data, asked, state: "judging" }, now).lead,
    "Checking a job now",
  );
  const limited = (plan) =>
    standing({ ...data, state: "quota_reserved", plan }, now).text;
  // The limit is named by its length, and what is left by its percent.
  for (const [minutes, limit] of [
    [5, "5 minutes"],
    [300, "5 hours"],
    [1440, "the day"],
    [10080, "the week"],
    [43200, "the month"],
  ])
    assert.equal(
      limited({ long: { minutes, used_percent: 61, holds: true } }),
      `61% of its limit for ${limit} is used. The other 39% is left for you. New jobs stay in Not checked.`,
    );
  // The end can lie days ahead, and a program names it a second earlier or later.
  const until = (day, hour, second = 0) =>
    standing(
      {
        ...data,
        state: "quota_reserved",
        resume_at: new Date(2026, 8, day, hour, 0, second).toISOString(),
      },
      new Date(2026, 8, 14, 12),
    ).lead;
  assert.equal(until(14, 18, -1), "No automatic checks before 18:00");
  assert.equal(until(15, 9), "No automatic checks before tomorrow at 09:00");
  assert.equal(until(18, 9), "No automatic checks before Friday at 09:00");
  assert.equal(
    until(30, 9),
    "No automatic checks before 30 September at 09:00",
  );
  for (const [short, long, says] of [
    [
      95,
      61,
      "95% of its limit for 5 hours and 61% of its limit for the week are used. Only 5% is left for you.",
    ],
    [
      100,
      61,
      "100% of its limit for 5 hours and 61% of its limit for the week are used.",
    ],
    [null, 100, "100% of its limit for the week is used."],
  ])
    assert.equal(
      limited({
        short: { minutes: 300, used_percent: short, holds: true },
        long: { minutes: 10080, used_percent: long, holds: true },
      }),
      `${says} New jobs stay in Not checked.`,
    );
  // A mistyped name needs a different next step than the default.
  const failed = (harness, model, effort) =>
    standing(
      {
        ...data,
        state: "failed",
        harness,
        models: { [harness]: model },
        efforts: { [harness]: effort },
      },
      now,
    ).text;
  assert.equal(failed("antigravity", null, null), retry("Antigravity"));
  const changed = { ...data, harness: "antigravity", state: "account_changed" };
  assert.match(standing(changed, now).lead, /what starts with Antigravity/);
  assert.deepEqual(settings.aboutPlan(changed, undefined, undefined, []), [
    "Chai asks for this again once you renew permission for job checks.",
  ]);
  assert.equal(
    failed("claude", "sonet"),
    `You chose the model “sonet”. Look at its name, or take Sonnet again. ${goesOn}`,
  );
  assert.equal(
    failed("claude", "opus"),
    `You chose the model “Opus”. If it goes on like this, take Sonnet again. ${goesOn}`,
  );
  assert.match(
    failed("codex", "example"),
    /Look at its name, or take Terra again\./,
  );
  assert.match(failed("codex", "gpt-6.2-sol"), /^You chose the model “Sol”\./);
  assert.equal(failed("claude", "sonnet"), retry("Claude Code"));
  assert.equal(failed("codex", "gpt-6.1-terra", "medium"), retry("Codex"));
  for (const model of [null, "sonnet"])
    assert.equal(
      failed("claude", model, "high"),
      `You chose high effort. If it goes on like this, try medium effort. ${goesOn}`,
    );
  assert.match(
    failed("claude", "opus", "high"),
    /^You chose the model “Opus” with high effort\. .* take Sonnet again\./,
  );
  // A history that cannot be read has no time at which it goes on.
  assert.equal(
    standing({ ...data, state: "failed", resume_at: null }, now).step,
    "report",
  );
});

const ai = (claude, codex) => ({
  claude: { state: claude },
  codex: { state: codex },
  antigravity: { state: "not_installed" },
});

test("one signed-in AI is used, two are a choice, and none allows nothing", () => {
  const none = { chosen: null, ready: false, elsewhere: false };
  // One: no question.
  for (const other of ["not_installed", "signed_out", "failed"])
    assert.deepEqual(chooseAi(ai(other, "signed_in"), null), {
      ...none,
      chosen: "codex",
      ready: true,
    });
  // Two: nothing is picked for the person, and a saved choice stays.
  const both = ai("signed_in", "signed_in");
  assert.deepEqual(chooseAi(both, null), none);
  assert.deepEqual(chooseAi(both, "claude"), {
    ...none,
    chosen: "claude",
    ready: true,
  });
  // None: every other answer keeps the permission out of reach.
  for (const state of [
    "signed_out",
    "unsupported_login",
    "timeout",
    "failed",
    "demo",
    "update_required",
  ]) {
    assert.deepEqual(chooseAi(ai(state, state), null), none);
    assert.equal(chooseAi(ai(state, state), "claude").ready, false);
  }
  // A saved AI that is signed out is never swapped for the other unasked.
  assert.deepEqual(chooseAi(ai("signed_out", "signed_in"), "claude"), {
    ...none,
    chosen: "claude",
  });
});

test("an unknown answer allows nothing, and a chai elsewhere needs a saved choice", () => {
  assert.equal(chooseAi(undefined, "codex").ready, false);
  assert.equal(chooseAi(undefined, "codex").chosen, "codex");
  assert.equal(chooseAi(undefined, null).chosen, null);
  const nothing = ai("not_installed", "not_installed");
  assert.deepEqual(chooseAi(nothing, null), {
    chosen: null,
    ready: false,
    elsewhere: true,
  });
  assert.equal(chooseAi(nothing, "codex").ready, true);
});

test("each answer about an AI is a sentence, and a check names who is signed in", () => {
  const { signedInSummary } = settings;
  for (const state of Object.keys(HINT)) {
    const { title, text } = problemOf("claude", state);
    assert.ok(title);
    assert.match(text, /^[^{]+\.$/);
    // The questions say the same as Settings.
    assert.deepEqual(notReady({ state }, "claude"), {
      what: `${title}.`,
      help: text,
    });
  }
  // Missing and signed out are told apart.
  assert.match(problemOf("codex", "not_installed").text, /install it/);
  assert.match(problemOf("codex", "signed_out").text, /Sign in/);
  assert.equal(
    signedInSummary(ai("signed_in", "signed_out")),
    "Signed in: Claude Code.",
  );
  assert.equal(
    signedInSummary(ai("signed_in", "signed_in")),
    "Signed in: Claude Code and Codex.",
  );
  assert.equal(
    signedInSummary({
      ...ai("signed_in", "signed_in"),
      antigravity: { state: "signed_in" },
    }),
    "Signed in: Claude Code, Codex and Antigravity.",
  );
  assert.equal(
    signedInSummary(ai("signed_out", "timeout")),
    "No AI is signed in yet.",
  );
});

test("a reported account keeps its letters and loses what moves the text around it", () => {
  assert.equal(reported("reader@example.org"), "reader@example.org");
  assert.equal(
    reported("\u202eread\u0000er\u2066@exam\nple.org\u2069\u200b\u2028"),
    "reader@example.org",
  );
  assert.equal(reported("قارئ@example.org"), "قارئ@example.org");
  for (const empty of [null, "", " \u202e\t "])
    assert.equal(reported(empty), "");
});

test("a plan reads as a plan", () => {
  assert.equal(planWords("max"), "Max plan");
  assert.equal(planWords("Example plan"), "Example plan");
  assert.equal(planWords(null), "");
});

test("the note on global instructions shows when they exist or cannot be seen", () => {
  const { addsInstructions } = settings;
  const program = (state, adds_global_instructions) => ({
    state,
    adds_global_instructions,
  });
  assert.equal(addsInstructions(program("signed_in", true)), true);
  assert.equal(addsInstructions(program("signed_in", false)), false);
  // Codex runs on another computer, so nobody could look.
  assert.equal(addsInstructions(program("not_installed", false)), true);
  assert.equal(addsInstructions(undefined), true);
});

test("the program and raw account must both match the permission", () => {
  const saved = {
    harness: "claude",
    account: "reader@example.org",
    background: true,
    state: "off",
  };
  const programs = {
    claude: { account: saved.account },
    codex: { account: saved.account },
  };
  assert.equal(settings.permissionFor(saved, "claude", programs).same, true);
  assert.equal(settings.permissionFor(saved, "codex", programs).same, false);
  assert.equal(
    settings.permissionFor(
      { ...saved, state: "account_changed" },
      "claude",
      programs,
    ).same,
    false,
  );
  // An earlier yes did not cover the background.
  const earlier = { ...saved, background: false };
  assert.equal(settings.permissionFor(earlier, "claude", programs).same, false);
  // A sign-in that cannot be read now changes nothing, but allows nothing new.
  const unread = { claude: { account: null }, codex: { account: null } };
  assert.deepEqual(settings.permissionFor(saved, "claude", unread), {
    same: true,
    account: saved.account,
  });
  for (const [checks, chosen] of [
    [saved, "codex"],
    [{ ...saved, state: "account_changed" }, "claude"],
    [{ ...saved, account: null, state: "not_allowed" }, "claude"],
  ])
    assert.deepEqual(settings.permissionFor(checks, chosen, unread), {
      same: false,
      account: null,
    });
  programs.claude.account = "reader\u202e@example.org";
  assert.deepEqual(settings.permissionFor(saved, "claude", programs), {
    same: false,
    account: programs.claude.account,
  });
});

test("the pages of the settings: an address names one, else the first", () => {
  assert.equal(settings.sectionOf("data").label, "Your data");
  assert.equal(settings.sectionOf("skills").label, "AI");
  assert.equal(settings.sectionOf(null).label, "AI");
});

test("sizes, days and moments read as people write them", () => {
  assert.deepEqual(
    [512, 934_000, 1_400_000, 146_520_264_704].map(settings.bytes),
    ["512 bytes", "934 KB", "1.4 MB", "147 GB"],
  );
  const now = new Date("2026-12-22T18:05:00");
  assert.deepEqual(
    [
      settings.moment("2026-12-22T11:08:00", false, now),
      settings.moment("2026-12-22T11:08:00", true, now),
      settings.moment("2026-12-21T11:07:00", false, now),
      settings.moment("2026-12-20T11:07:00", true, now),
    ],
    ["Today, 11:08", "today, 11:08", "Yesterday, 11:07", "20 December, 11:07"],
  );
});

test("a key says what it may do and when it was used", () => {
  const now = new Date("2026-12-22T18:05:00");
  const key = { kind: "agent", created_at: "2026-12-22T09:00:00" };
  assert.equal(settings.keyWords(key, now), "Help me. Made today, never used");
  assert.equal(
    settings.keyWords(
      {
        kind: "owner",
        created_at: "2026-12-01T09:00:00",
        last_used_at: "2026-12-21T09:00:00",
      },
      now,
    ),
    "Everything. Made on 1 December, used yesterday",
  );
  assert.equal(
    settings.keyWords({ ...key, scope: "matching" }, now),
    "Checks jobs only. Made today, never used",
  );
});

test("a job site says how it stands, and takes sensible seconds", () => {
  const now = new Date("2026-12-22T12:00:00");
  const provider = (policy, runtime = {}, capability = { supported: true }) =>
    settings.gateOf({ capability, policy, runtime }, now);
  const on = { enabled: true };
  assert.equal(provider(on), "Ready");
  assert.equal(provider({ enabled: false }), "Off");
  assert.equal(
    provider(on, { next_allowed_at: "2026-12-23T09:00:00" }),
    "Can visit again tomorrow at 09:00",
  );
  assert.equal(provider(on, {}, { supported: false }), "Chai cannot read it");
  assert.equal(
    provider(on, { cooldown_until: "2026-12-22T14:00:00" }),
    "Asked us to wait until 14:00",
  );
  assert.equal(
    provider(on, { cooldown_until: "2026-12-22T11:00:00" }),
    "Ready",
  );
  const next = "2026-12-23T00:00:00";
  assert.equal(
    settings.gateOf(
      {
        id: "career_ops",
        capability: { supported: true },
        policy: on,
        runtime: { next_allowed_at: next, cooldown_until: next },
      },
      now,
    ),
    "Can visit again tomorrow at 00:00",
  );
  assert.deepEqual(
    ["5", "0", "2,5", "", "-1", "4000", "x"].map(settings.spacing),
    [5, 0, 2.5, null, null, null, null],
  );
});

test("what is said beside the limits of the plan is true in every state", () => {
  const read_at = new Date(2026, 8, 14, 12).toISOString();
  const limit = (minutes, used_percent, stops_at, more = {}) => ({
    answer: null,
    goes_past: false,
    holds: used_percent >= stops_at,
    minutes,
    stops_at,
    used_percent,
    ...more,
  });
  const says = ({
    long = null,
    short = null,
    names = [short, long].filter(Boolean).length,
    account = null,
    program = { account, state: "signed_in" },
    state = "judging",
    ...more
  } = {}) =>
    settings.aboutPlan(
      {
        account,
        enabled: true,
        harness: "codex",
        plan: { short, long },
        state,
      },
      program,
      {
        state: names ? "known" : "unknown",
        read_at,
        windows: names
          ? [short, long].filter((l) => l?.used_percent != null)
          : [],
        ...more,
      },
      [short, long].filter(Boolean).map(({ used_percent: used }) => ({
        level: used === null ? "closed" : used === 100 ? "empty" : "half",
      })),
    );
  const all =
    "Codex counts everything you do on this account, not only what chai asks for.";
  const read = "Read at 12:00. Chai asks at most every 15 minutes.";
  const hours = (used, more) => limit(300, used, 30, more);
  const week = (used, more) => limit(10_080, used, 60, more);
  const until = (what) =>
    `Automatic checks stop ${what}, unless you press Go on.`;

  assert.deepEqual(says({ short: hours(12), long: week(41) }), [
    all,
    until("at 30% of the 5 hours, at 60% of the week, and at 85% of each"),
    read,
  ]);
  assert.deepEqual(says({ long: limit(43_200, 41, 60) }), [
    all,
    until("at 60% and at 85% of the month"),
    "Codex names no other limit.",
    read,
  ]);
  assert.equal(
    says({ short: hours(45, { stops_at: 85 }), long: week(41) })[1],
    until("at 60% of the week and at 85% of each"),
  );
  assert.equal(
    says({
      short: hours(45, { stops_at: 85 }),
      long: week(72, { stops_at: 85 }),
    })[1],
    until("at 85% of each limit"),
  );
  // "Go on" before the stop does not lead past it, and past it less can be used
  // for a while. The service knows, the percent does not.
  const goOn = { answer: "go_on", holds: false };
  const past = { ...goOn, goes_past: true };
  assert.deepEqual(
    says({ short: hours(45, past), long: week(41, goOn) }).slice(1, 3),
    [
      until("at 60% and at 85% of the week"),
      "You let chai go on past 85% of the 5 hours.",
    ],
  );
  for (const used of [41, 59, 60, 72])
    assert.equal(
      says({ long: week(used, past) })[1],
      "You let chai go on past 85% of the week.",
    );
  const stop = { answer: "stop", holds: true };
  assert.deepEqual(says({ short: hours(12), long: week(41, stop) }), [
    all,
    read,
  ]);
  assert.deepEqual(says({ short: hours(100), long: week(41) }), [
    all,
    "Until a used-up limit starts again, Codex can refuse all work, also what you start yourself.",
    until("at 60% and at 85% of the week"),
    read,
  ]);
  // The checks know a newer number, or one from before an answer without any.
  const some = "Chai asks at most every 15 minutes.";
  const newer = [{ minutes: 10_080, used_percent: 58.4 }];
  assert.equal(says({ long: week(60), windows: newer }).at(-1), some);
  assert.equal(says({ long: week(58), windows: newer }).at(-1), read);
  assert.equal(says({ long: week(60), names: 0 }).at(-1), some);

  const silent = "Codex did not say how much is used. Chai asks again later.";
  assert.deepEqual(says(), [silent]);
  assert.deepEqual(says({ short: hours(null) }), [silent]);
  for (const [more, text] of [
    [{ read_at: null }, "Chai cannot ask Codex now."],
    [
      { state: "account_changed" },
      "Chai asks for this again once you allow the new account.",
    ],
    [{ state: "pending_login" }, "Codex is signed out, so chai cannot ask it."],
    [
      { program: { account: null, state: "signed_out" } },
      "Codex is signed out, so chai cannot ask it.",
    ],
    [{ state: "cli_missing" }, "Chai did not find Codex, so it cannot ask it."],
    [
      { program: { account: null, state: "not_installed" }, state: "off" },
      "Chai did not find Codex, so it cannot ask it.",
    ],
    // The checks look at the sign-in only when they check.
    ...["off", "nothing_waiting"].map((state) => [
      {
        account: "reader@example.org",
        program: { account: "second@example.org", state: "signed_in" },
        state,
      },
      "Chai asks for this again once you allow the new account.",
    ]),
    // An account that cannot be seen is no other one.
    [
      {
        account: "reader@example.org",
        program: { account: null, state: "signed_in" },
      },
      silent,
    ],
  ])
    assert.deepEqual(says(more), [text]);
  const nobody = { enabled: false, harness: null, plan: null, state: "off" };
  assert.deepEqual(settings.aboutPlan(nobody, undefined, undefined, []), [
    "Chai asks for this once you allow job checks.",
  ]);
  const old = { state: "update_required", read_at, windows: [] };
  const checks = { ...nobody, harness: "codex" };
  assert.deepEqual(
    settings.aboutPlan(checks, { state: "signed_in" }, old, []),
    ["This version of Codex does not tell chai. A newer one does."],
  );
});

test("a retry rounds to the same minute as the header, even at midnight", () => {
  const now = new Date("2026-03-08T09:21:56");
  const resume = (resume_at) =>
    settings.standing({ enabled: true, state: "pending_quota", resume_at }, now)
      .text;
  assert.match(resume("2026-03-08T10:21:56"), /at 10:22\./);
  assert.match(resume("2026-03-08T23:59:56"), /tomorrow at 00:00\./);
});
