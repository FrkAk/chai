// What chai asks about a limit of the AI plan, and what the checks do meanwhile.
// No React: tests/shell.test.mjs runs it directly.
import {
  PROGRAMS,
  PROVIDERS,
  type Provider,
} from "../screens/ai/programNames.ts";
import type { Schema } from "../api/client";
import {
  capital,
  duration,
  formatNumber,
  nearTime,
  plural,
} from "../ui/format.ts";
import { asksForOne, needsYou, type Checks } from "./needs.ts";

type LimitAnswer = Schema<"LimitAnswerInput">;
export type LimitKind = LimitAnswer["limit"];

/** The programs, as people call them in a sentence. */
export const NAMES = Object.fromEntries(
  PROVIDERS.map((id) => [id, PROGRAMS[id].short]),
) as Record<Provider, string>;

/** The name of the one that checks jobs, or "AI" where none is chosen. */
export const nameOf = ({ harness }: Checks) =>
  harness ? NAMES[harness] : "AI";

/** The oldest ad in days that the AI checks by itself, as the server counts it. */
export const OLDEST_CHECKED = 14;

/** What to show before the first verdict arrives on Street and Jobs. */
export function firstCheck(checks?: Checks) {
  if (!checks) return "";
  if (!checks.checking)
    return checks.state === "judging" ? "Waiting for the first answer." : "";
  const waiting = plural(checks.waiting, "job is", "jobs are");
  return `${nameOf(checks)} is checking a job.${checks.waiting ? ` ${waiting} waiting for an answer.` : ""}`;
}

/** When something starts again, as `nearTime` has it: "at 18:00", "tomorrow", "on Tuesday". */
export function onceMore(at: string, now: Date, exact = false) {
  const time = nearTime(at, now, exact);
  if (time.startsWith("tomorrow")) return time;
  return `${/^\d\d:/.test(time) ? "at" : "on"} ${time}`;
}

/** Whether the checks stand still for a reason that no answer about a limit changes. */
const stands = (checks: Checks) =>
  !checks.enabled ||
  needsYou(checks) ||
  ["automation_paused", "pending_quota", "providers_closed"].includes(
    checks.state,
  );

/** The later of some times, or nothing without one. */
const latest = (...times: (string | null | undefined | false)[]) =>
  times
    .filter((at) => !!at)
    .sort()
    .at(-1) as string | undefined;

/**
 * Until when new jobs wait, or nothing while they are checked. `retry_later` and
 * `settling` have the time at which jobs are tried or checked again, and new ones
 * do not wait for it.
 */
const waitsUntil = ({ plan, resume_at, state }: Checks) =>
  latest(
    plan?.held_by && plan[plan.held_by]!.until,
    !["retry_later", "settling"].includes(state) && resume_at,
  );

/**
 * How long chai checks no job by itself. One the person asks for is still read.
 * Another limit or a newer reading can put it off, so it says no time at which
 * the checks go on.
 */
export const noChecksBefore = (at: string, now: Date, exact = true) =>
  `No automatic checks before ${nearTime(at, now, exact)}`;

/** Whether the program still works: it can refuse everything while one limit is used up. */
export const hasLeft = ({ plan }: Checks) =>
  [plan?.short, plan?.long].every((limit) => limit?.used_percent !== 100);

/**
 * `goesOn` where a job is checked now or as its turn comes, and a limit is not
 * in the way. One the person asked for says nothing about the others.
 */
const atWork = (checks: Checks, goesOn: string) =>
  (checks.checking || checks.state === "judging") &&
  !asksForOne(checks) &&
  hasLeft(checks)
    ? goesOn
    : "Job checks are on.";

/** The daily stop, including checks the owner already let go on. */
export function dailyStop({
  daily_limit,
  used_today,
}: Pick<Checks, "daily_limit" | "used_today">) {
  return used_today === daily_limit
    ? `Your limit of ${plural(daily_limit, "check")} a day is reached`
    : `You reached ${plural(used_today, "check")} in a day`;
}

/** What the next press allows. */
export const dailyQuestion = (
  checks: Pick<Checks, "daily_limit">,
  now = false,
) => `Go on${now ? " now" : ""} with ${formatNumber(checks.daily_limit)} more?`;

/** An answer about a limit, with the words of its button. */
type Answer = [LimitAnswer["answer"], string];

/**
 * What can be answered about a limit. Nothing is left of one that is used up,
 * so no button there sounds as if more would come.
 */
export function answersTo({ asks, holds, used_percent }: Schema<"PlanLimit">) {
  const goOn: Answer = ["go_on", holds ? "Go on" : "Ignore"];
  const stop: Answer = ["stop", holds ? "Wait" : "Stop"];
  const [change, leave] = holds ? [goOn, stop] : [stop, goOn];
  return [
    ...((asks || holds) && used_percent !== 100 ? [change] : []),
    ...(asks ? [leave] : []),
  ];
}

/** The limits with something to answer now: the week before the hours. */
export const openLimits = (checks: Checks) =>
  (["long", "short"] as const).filter((kind) => {
    const limit = checks.plan?.[kind];
    return (
      !!limit &&
      checks.state !== "daily_limit" &&
      !stands(checks) &&
      answersTo(limit).length > 0
    );
  });

/** The limit chai asks about, which the person has not answered yet. */
export const askedOf = (checks: Checks): LimitKind | null =>
  openLimits(checks).find((kind) => checks.plan![kind]!.asks) ?? null;

/** Which limit it is: "this week's Claude limit", "the Claude limit for these 5 hours". */
export function limitName({ harness, plan }: Checks, kind: LimitKind) {
  const length = duration(plan![kind]!.minutes!);
  const name = `${NAMES[harness!]} limit`;
  return /^\d/.test(length)
    ? `the ${name} for these ${length}`
    : `this ${length}'s ${name}`;
}

/** The open question for the small line in the header: "41% of the week is used". */
export function inShort(checks: Checks) {
  const kind = askedOf(checks);
  if (!kind) return null;
  const { minutes, used_percent } = checks.plan![kind]!;
  return `${used_percent}% of the ${duration(minutes!)} is used`;
}

/** What is used of that limit, and what the checks do. */
export function question(checks: Checks, kind: LimitKind, now = new Date()) {
  const { holds, until, used_percent } = checks.plan![kind]!;
  const limit = limitName(checks, kind);
  // Only the person's Stop holds a limit whose use is not known.
  if (used_percent === null)
    return {
      then: `${noChecksBefore(until!, now)} because of ${limit}.`,
    };
  const isUp = used_percent === 100;
  const end = waitsUntil(checks);
  return {
    used: isUp
      ? `${capital(limit)} is used up.`
      : `${used_percent}% of ${limit} is used.`,
    then: [
      isUp &&
        !holds &&
        `It starts again ${onceMore(until!, now, true)} at the latest.`,
      end
        ? `${noChecksBefore(end, now)}.`
        : !isUp && atWork(checks, "Chai still checks new jobs."),
      !isUp &&
        (holds
          ? "The rest is left for you."
          : `Stop lasts until ${nearTime(until!, now, true)}.`),
    ]
      .filter(Boolean)
      .join(" "),
  };
}

/** What is true now, or nothing where the checks stand still anyway. */
export function outcome(checks: Checks, now = new Date()) {
  if (stands(checks)) return null;
  const end = waitsUntil(checks);
  return end
    ? `${noChecksBefore(end, now)}.`
    : atWork(checks, "Chai goes on checking new jobs.");
}
