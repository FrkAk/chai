import type { Schema } from "../../api/client";
import { holding } from "../../shell/ai.ts";
import {
  dailyQuestion,
  dailyStop,
  noChecksBefore,
  onceMore,
} from "../../shell/limit.ts";
import { asksForOne } from "../../shell/needs.ts";
import type { Pot } from "../../shell/plan.ts";
import { THERE } from "../../ui/computer.ts";
import {
  duration,
  named,
  formatNumber,
  formatTime,
  plural,
} from "../../ui/format.ts";
import { isHere, thisComputer } from "../../ui/computer.ts";
import {
  DETAILS,
  modelsOf,
  modelName,
  PROGRAMS,
  readyOf,
  reported,
  usesOf,
  type Provider,
} from "../ai/programs.ts";
import { DEFAULT_ORIGIN } from "./shared.ts";

// What the settings say of the AI on this computer and of its checks. No React:
// tests/settings.test.mjs runs it directly.

/** Match the addresses chai accepts in cli/client.py. URL normalizes IP literals. */
export function canStart({
  protocol,
  hostname,
}: Pick<URL, "protocol" | "hostname">) {
  return protocol === "https:" || (protocol === "http:" && isHere(hostname));
}

/** Set both variables for this command alone. Only browsers know the name of chai. */
export function matchCommand(token: string, origin: string) {
  const address = origin.replace("//chai.localhost", "//127.0.0.1");
  const url = address === DEFAULT_ORIGIN ? "" : `CHAI_URL=${address} `;
  return `${url}CHAI_TOKEN=${token} uv run chai match --watch --notify`;
}

type Programs = Schema<"AIPrograms">;
type Program = Schema<"AIProgram">;

/** The states in which the program's own sign-in helps. */
export const needsSignIn = (state: Program["state"]) =>
  state === "signed_out" || state === "unsupported_login";

/** What a new look at the harnesses found, in one sentence. */
export function signedInSummary(programs: Programs) {
  const names = readyOf(programs).map((id) => PROGRAMS[id].name);
  return names.length
    ? `Signed in: ${named(names)}.`
    : "No AI is signed in yet.";
}

/** Whether Codex sends global instructions, or runs where chai cannot see them. */
export const addsInstructions = (program: Program | undefined) =>
  !program ||
  program.state === "not_installed" ||
  program.adds_global_instructions;

type Checks = Schema<"Matching">;
/** The account that a permission is for: without one nothing can be allowed. */
export function permissionFor(
  checks: Checks,
  chosen: Provider | null,
  programs?: Programs,
) {
  const seen = chosen && programs?.[chosen].account;
  const allowed =
    chosen === checks.harness && checks.state !== "account_changed"
      ? checks.account
      : null;
  // One that is not known now is no other one than the allowed.
  const account = seen && reported(seen) ? seen : allowed;
  const same = !!account && account === allowed && checks.background;
  return { account, same };
}

/** A damaged history can reserve the full allowance without any recorded starts. */
export const usageLine = (used: number) =>
  `Chai counts ${plural(used, "check")} against your limit for the last 24 hours.`;

/** How many jobs wait and how much of the limit counts as used. */
export const counted = ({
  waiting,
  used_today,
}: Pick<Checks, "waiting" | "used_today">) =>
  `${formatNumber(waiting)} ${waiting === 1 ? "is" : "are"} waiting. ${usageLine(used_today)}`;

const WORKING: Checks["state"][] = [
  "judging",
  "starting",
  "nothing_waiting",
  "helper_busy",
  "daily_limit",
  "pending_quota",
  "quota_reserved",
  "retry_later",
  "settling",
];
/** Whether the checks go on without the person, now or at a later time. */
export const goesOnAlone = ({
  checking,
  state,
  resume_at,
}: Pick<Checks, "checking" | "state" | "resume_at">) =>
  checking || WORKING.includes(state) || (state === "failed" && !!resume_at);

/** The one thing a person can do about a state of the checks. */
type Step =
  | "retry"
  | "line"
  | "sign_in"
  | "install"
  | "preferences"
  | "sources"
  | "report";

/**
 * How the checks stand: what happens, what comes next and what helps.
 * `checking` comes first: while the last waiting job is read, the state is
 * already `retry_later`.
 */
export function standing(
  data: Omit<Checks, "version" | "runner" | "runner_seen_at">,
  now = new Date(),
  program?: Program,
): { lead: string; text?: string; step?: Step } {
  const { resume_at, waiting } = data;
  // One job the person asked for turns nothing on, but can meet what stops them.
  const state = data.enabled || !goesOnAlone(data) ? data.state : "off";
  const name = data.harness ? PROGRAMS[data.harness].name : "AI";
  const at = resume_at && onceMore(resume_at, now, true);
  const byItself = at ? `It goes on by itself ${at}.` : "It goes on by itself.";
  const goesOn = `${byItself} New jobs wait in Not checked.`;
  // The one the person asked for is next, also while the others wait for the plan.
  if (data.checking || (state === "judging" && asksForOne(data))) {
    const read = data.progress.reading.length;
    return {
      lead: `Checking ${read > 1 ? plural(read, "job") : "a job"} now`,
      text: counted(data),
    };
  }
  switch (state) {
    case "judging":
      return { lead: "Checking new jobs", text: counted(data) };
    case "off":
      return {
        lead: "Checking is off",
        text: waiting
          ? `${plural(waiting, "job")} ${waiting === 1 ? "waits" : "wait"} for a check.`
          : "New jobs will wait in Not checked.",
      };
    case "not_allowed":
      return {
        lead: "Checking waits for your permission",
        text: `${data.harness ? "What goes about you has changed. " : ""}Nothing is sent until you allow it.`,
      };
    case "account_changed":
      if (data.harness === "antigravity")
        return {
          lead: DETAILS.antigravity.changed.what,
          text: "Check what starts with each run. Nothing is sent until you allow it again.",
        };
      return {
        lead: `${name} does not show the sign-in you allowed`,
        text: `You allowed it only for ${reported(data.account)}. It can show another account or workspace now, or none. Nothing is sent until you allow it again.`,
      };
    case "providers_closed":
      return { lead: "This is a demo", text: "It asks no AI." };
    case "recovery_required":
      return {
        lead: "Checking waits for you",
        text: "First say whether chai goes on with this data.",
      };
    case "automation_paused":
      return {
        lead: "All checks are paused",
        text: "They go on when chai looks for jobs again.",
        step: "sources",
      };
    case "search_not_described":
      return {
        lead: "Chai does not know what you look for",
        text: `Write it down first. ${name} compares each new job with it.`,
        step: "preferences",
      };
    case "no_runner":
      return {
        lead: "Checking does not run yet",
        text: `Start it on the computer that has ${name}.`,
        step: "line",
      };
    case "starting":
      return {
        lead: "Checking starts now",
        text: "This takes a few seconds.",
      };
    case "helper_failed":
      return {
        lead: "Checking stopped several times",
        text: "Nothing is lost. If it stops again, tell us about it.",
        step: "retry",
      };
    case "helper_busy":
      return {
        lead: `Another chai on ${thisComputer()} uses ${name}`,
        text: "This one goes on by itself afterwards.",
      };
    case "nothing_waiting":
      return { lead: "No jobs are waiting for a check" };
    case "daily_limit":
      return {
        lead: dailyStop(data),
        text: data.daily_more
          ? `${byItself} ${dailyQuestion(data, true)}`
          : goesOn,
      };
    case "pending_quota":
      return { lead: "The limit of your plan is reached", text: goesOn };
    case "quota_reserved": {
      const limits = holding(data.plan).filter((l) => l.used_percent !== null);
      const both = limits.length > 1;
      const used = limits
        .map(({ minutes, used_percent }) => {
          const length = duration(minutes!);
          return `${used_percent}% of its limit for ${/^\d/.test(length) ? "" : "the "}${length}`;
        })
        .join(" and ");
      const rest = 100 - Math.max(...limits.map((l) => l.used_percent!));
      const left = !used
        ? "The rest of your plan is left for you."
        : `${used} ${both ? "are" : "is"} used.` +
          (rest
            ? ` ${both ? "Only" : "The other"} ${rest}% is left for you.`
            : "");
      return {
        lead: noChecksBefore(resume_at!, now),
        text: `${left} New jobs stay in Not checked.`,
      };
    }
    case "pending_login":
      return {
        lead: `${name} is signed out`,
        text: `Open a terminal${THERE}, paste this line and sign in. Then come back.`,
        step: "sign_in",
      };
    case "codex_warning":
      return {
        lead: "Job checks stopped because Codex reported a warning",
        text: "Check your Codex settings, then press Try again. Chai saved no new answer.",
        step: "retry",
      };
    case "cli_missing":
      return {
        lead: `Chai did not find ${name}`,
        text: `If it is gone, install it again. Chai looks for it again ${at || "soon"}.`,
        step: "install",
      };
    case "model_unavailable": {
      const id = data.harness!;
      const { model } = usesOf(data, id);
      return {
        lead: "Your account does not have this model",
        text: `Chai asked ${name} for ${modelName(id, model, program)}. Choose another model below. New jobs wait in Not checked.`,
      };
    }
    case "failed": {
      if (!at)
        return {
          lead: "Chai cannot read its list of past checks",
          text: "Turn the checks off, then tell us about it.",
          step: "report",
        };
      const { harness } = data;
      const lead = "The last check did not work";
      if (!harness) return { lead, text: goesOn };
      const { defaults } = data;
      const { model, effort } = usesOf(data, harness);
      const named = model !== defaults.models[harness];
      const changed = effort !== null && effort !== defaults.effort;
      if (!named && !changed)
        return {
          lead,
          text: `${goesOn} If this keeps happening, check for updates to ${name} and check which models your plan includes.`,
        };
      const chosen = [
        named && `the model “${modelName(harness, model, program)}”`,
        changed && `${effort} effort`,
      ].filter(Boolean);
      const other = named
        ? `take ${modelName(harness, defaults.models[harness], program)} again`
        : `try ${defaults.effort} effort`;
      return {
        lead,
        text: `You chose ${chosen.join(" with ")}. ${
          named && harness !== "antigravity" && !modelsOf(harness).has(model)
            ? "Look at its name, or"
            : "If it goes on like this,"
        } ${other}. ${goesOn}`,
      };
    }
    case "retry_later":
      return {
        lead: "Some jobs could not be checked yet",
        text: `Chai tries them again ${at || "soon"}.`,
      };
    case "settling":
      return {
        lead: "Checking waits for your changes",
        text: `You changed what ${name} compares jobs with. If you change nothing else, it checks jobs again ${at}.`,
      };
  }
}

/**
 * Whether another account is signed in than the allowed one. The checks notice
 * it only when they check. An account that is not known is no other one.
 */
export const isOtherAccount = (
  { account, state }: Pick<Checks, "account" | "state">,
  program: Program | undefined,
) =>
  state === "account_changed" ||
  !!(account && program?.account && account !== program.account);

/** Why chai does not know now how much of the plan is used. */
function notKnown(
  data: Pick<Checks, "account" | "harness" | "state">,
  program: Program | undefined,
  plan: Schema<"Plan"> | undefined,
) {
  const { harness, state } = data;
  if (!harness) return "Chai asks for this once you allow job checks.";
  if (isOtherAccount(data, program))
    return harness === "antigravity"
      ? "Chai asks for this again once you renew permission for job checks."
      : "Chai asks for this again once you allow the new account.";
  const { name } = PROGRAMS[harness];
  if (state === "pending_login" || program?.state === "signed_out")
    return `${name} is signed out, so chai cannot ask it.`;
  if (state === "cli_missing" || program?.state === "not_installed")
    return `Chai did not find ${name}, so it cannot ask it.`;
  if (plan?.state === "update_required")
    return `This version of ${name} does not tell chai. A newer one does.`;
  return plan?.read_at
    ? `${name} did not say how much is used. Chai asks again later.`
    : `Chai cannot ask ${name} now.`;
}

/**
 * Where the checks stop by themselves, or past where the person let them. A
 * limit that is used up is no part of it: nothing goes on there.
 */
function usedByItself({ enabled, plan }: Pick<Checks, "enabled" | "plan">) {
  const limits = [plan?.short, plan?.long].flatMap((limit) =>
    limit?.minutes && limit.used_percent !== 100
      ? [{ ...limit, minutes: limit.minutes }]
      : [],
  );
  if (!enabled || limits.some(({ answer }) => answer === "stop")) return [];
  const past = limits.filter(({ goes_past }) => goes_past);
  const ahead = limits.filter(({ goes_past }) => !goes_past);
  const first = ahead.filter(({ stops_at }) => stops_at < 85);
  const upcoming = first.map(
    (l) => `at ${l.stops_at}% of the ${duration(l.minutes)}`,
  );
  if (ahead.length === 2) {
    upcoming.push(upcoming.length ? "at 85% of each" : "at 85% of each limit");
  } else if (ahead.length === 1) {
    const limit = ahead[0];
    upcoming[0] = `at ${first.length ? `${limit.stops_at}% and at ` : ""}85% of the ${duration(limit.minutes)}`;
  }
  const stops =
    upcoming.length === 3
      ? `${upcoming.slice(0, 2).join(", ")}, and ${upcoming[2]}`
      : upcoming.join(" and ");
  return [
    ahead.length && `Automatic checks stop ${stops}, unless you press Go on.`,
    past.length &&
      `You let chai go on past 85% of the ${past.map((l) => duration(l.minutes)).join(" and the ")}.`,
  ].filter((text) => !!text) as string[];
}

/** The plan hold shown in the status box, including a Stop with no jobs waiting. */
export function planHold({ state, plan }: Pick<Checks, "state" | "plan">) {
  return state === "quota_reserved" || state === "nothing_waiting"
    ? (plan?.held_by ?? null)
    : null;
}

/** What else is true of the limits of the plan, a sentence each. */
export function aboutPlan(
  data: Pick<Checks, "account" | "enabled" | "harness" | "plan" | "state">,
  program: Program | undefined,
  plan: Schema<"Plan"> | undefined,
  limits: Pot[],
) {
  const known = limits.filter(({ level }) => level !== "closed");
  if (!known.length) return [notKnown(data, program, plan)];
  const { name } = PROGRAMS[data.harness!];
  const windows = plan?.state === "known" ? plan.windows : [];
  // The checks can have a different reading if the program gave no number this time.
  const isThisOne = [data.plan?.short, data.plan?.long].every(
    (limit) =>
      typeof limit?.used_percent !== "number" ||
      windows.some(
        ({ minutes, used_percent }) =>
          minutes === limit.minutes &&
          Math.floor(used_percent) === limit.used_percent,
      ),
  );
  return [
    `${name} counts everything you do on this account, not only what chai asks for.`,
    known.some(({ level }) => level === "empty") &&
      `Until a used-up limit starts again, ${name} can refuse all work, also what you start yourself.`,
    ...usedByItself(data),
    limits.length === 1 &&
      windows.length === 1 &&
      `${name} names no other limit.`,
    (isThisOne ? `Read at ${formatTime(plan!.read_at!)}. ` : "") +
      "Chai asks at most every 15 minutes.",
  ].filter((text) => !!text) as string[];
}
