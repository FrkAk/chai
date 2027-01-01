// What the AI does now, in words. No React: tests/shell.test.mjs runs it directly.
import { formatNumber, plural } from "../ui/format.ts";
import { holding, holdOf, type Hold } from "./ai.ts";
import { hasLeft, nameOf, NAMES, noChecksBefore, onceMore } from "./limit.ts";
import { allowedOnce, needsYou, type Checks } from "./needs.ts";

type Run = Checks["runs"][number];

/** With the names that Settings has for each kind of work. */
const DOES: Record<Run["purpose"], string> = {
  chat: "is answering you",
  web_search: "is searching the web",
  make_cv: "is making a CV",
  read_cv: "is reading a CV",
  propose_searches: "is finding names for searches",
  check_job: "is checking new jobs",
};

/** A run that the person allowed once: "Codex is making a CV". */
export const runSays = ({ program, purpose }: Run) =>
  `${NAMES[program]} ${DOES[purpose]}`;

/** When it tries again or goes on, "soon" where that is not known. */
export const nextTry = (at: string | null, now: Date) =>
  at ? onceMore(at, now) : "soon";

export interface Now {
  /** The sentence: "Claude is checking new jobs". */
  does: string;
  /** What else is true: how many wait, when it goes on, what helps. */
  more?: string;
  /** `more` says nothing that the sheet does not show by itself. */
  counts?: boolean;
  works?: boolean;
  /** The person has to do something: why, and where. */
  needs?: Hold;
}

/** What the AI does now, or null without an AI for the checks. */
export function aiNow(checks: Checks, now = new Date()): Now | null {
  const { asked, enabled, harness, plan, resume_at, runs, state } = checks;
  // While the checks are off, only what the person asked for waits.
  const waiting = enabled
    ? checks.waiting
    : asked.filter((job) => job.state !== "failed").length;
  const says = (does: string, more?: string): Now => ({
    does: `${nameOf(checks)} ${does}`,
    more,
  });
  const once = allowedOnce(checks);
  if (once)
    return {
      does: runSays(once),
      more: checks.progress.goes_on ? "The checks go on" : undefined,
      works: true,
    };
  if (state === "automation_paused")
    return says("is paused", "Until chai looks for jobs again");
  if (state === "off")
    return harness && says("is off", "It checks no new jobs");
  const needs = holdOf({ ...checks, enabled: true });
  if (needs?.why) return { ...says("needs you", needs.act), needs };
  if (state === "providers_closed") return null;
  const at = nextTry(resume_at, now);
  // Where chai does not know when the limit ends, it asks again after an hour.
  if (state === "pending_quota")
    return says("limit reached", `Tries again ${at}`);
  const own = asked.find((job) => job.state === "running");
  if (own && runs[0]?.subject === own.job_id)
    return { ...says("is checking one job", "You asked for it"), works: true };
  // The last job of a day is still read when its limit is reached already.
  if (runs[0])
    return {
      ...says(
        DOES[runs[0].purpose],
        waiting
          ? `${formatNumber(waiting)} ${waiting === 1 ? "is" : "are"} waiting`
          : undefined,
      ),
      counts: true,
      works: true,
    };
  // "Goes on Monday" has its "on" already.
  if (state === "daily_limit")
    return says("is resting", `Goes on ${at.replace("on ", "")}`);
  if (state === "quota_reserved") {
    // Of two limits the fuller one says how much the person still has.
    const used = Math.max(
      ...holding(plan).map((limit) => limit.used_percent ?? -1),
    );
    return {
      does: noChecksBefore(resume_at!, now, false),
      more: hasLeft(checks)
        ? `${used < 0 ? "The rest" : `${100 - used}%`} is left for you`
        : "Its limit is used up",
    };
  }
  if (state === "settling")
    return says("is resting", `Checks jobs again ${at}`);
  if (state === "failed") return says("did not answer", `Tries again ${at}`);
  if (state === "retry_later" && enabled)
    return says("could not check all jobs", `Tries again ${at}`);
  if (state === "helper_busy")
    return says("is resting", "Another chai is using it");
  // Jobs that wait are no work yet: nothing says that somebody reads them.
  return waiting
    ? {
        ...says(`has ${plural(waiting, "job")} to check`, "No check runs now"),
        counts: checks.progress.goes_on, // the next one begins in a moment
      }
    : says("is resting", "No new jobs to check");
}

/** Instead of the last answer, once it is too old to be about now. */
export const noNews = (checks: Checks): Now => ({
  does: `No news from ${nameOf(checks)}`,
  more: "Chai does not answer",
});

/** The same in one line: "Claude is checking new jobs. 12 are waiting". */
export function aiLine({ does, more, needs }: Now) {
  return [does, needs?.why ?? more].filter(Boolean).join(". ");
}

/** What a screen reader has heard of the AI without asking. */
interface News {
  /** What keeps the AI from its work since then, or nothing. */
  stop: string;
  /** What is said now. */
  text: string;
}

/**
 * The news after another answer: that the AI needs the person, has reached a
 * limit, or works again after that. Everything else is quiet, also how it is
 * when chai opens.
 */
export function news(before: News | undefined, checks: Checks, now: Now): News {
  const { state } = checks;
  const stop = needsYou(checks) || state === "pending_quota" ? state : "";
  if (!before) return { stop, text: "" };
  // What the person allowed once can run although the checks are held.
  const isNews = stop ? stop !== before.stop && !now.works : now.works;
  const text = aiLine(now);
  if (isNews && stop !== before.stop) return { stop, text };
  // What was said goes when it is no longer true.
  return before.text && before.text !== text ? { ...before, text: "" } : before;
}
