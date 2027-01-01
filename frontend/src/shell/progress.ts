// How the job checks stand and how long they take, in words. No React:
// tests/shell.test.mjs runs it directly.
import { nearTime, plural } from "../ui/format.ts";
import { holdOf, notNow } from "./ai.ts";
import { nextTry } from "./aiWords.ts";
import { hasLeft, nameOf, noChecksBefore, onceMore } from "./limit.ts";
import { allowedOnce, needsYou, type Checks } from "./needs.ts";

const MINUTE = 60_000;
/** So many minutes ahead, hours are too rough. */
const SOON = 105;

/** "around 05:30", "tomorrow around 05:30": an estimate, so its minutes are round. */
export function around(at: string, now: Date) {
  const isSoon = Date.parse(at) - +now < SOON * MINUTE;
  const step = (isSoon ? 5 : 30) * MINUTE;
  const time = nearTime(Math.round(Date.parse(at) / step) * step, now, true);
  return /^\d\d:/.test(time)
    ? `around ${time}`
    : time.replace(" at ", " around ");
}

/** "25 minutes", "6 hours", "3 days", or nothing for the last few minutes. */
export function roughly(at: string, now: Date) {
  const minutes = (Date.parse(at) - +now) / MINUTE;
  if (minutes < 5) return null;
  if (minutes < SOON) return plural(Math.round(minutes / 5) * 5, "minute");
  const hours = Math.round(minutes / 60);
  return hours < 36
    ? plural(hours, "hour")
    : plural(Math.round(hours / 24), "day");
}

/**
 * How the job checks stand, or null where the numbers say it. The harness can do
 * something else meanwhile, so each sentence is about the checks and true below
 * whatever the header says.
 */
export function checksSay(checks: Checks, now: Date) {
  const { enabled, progress, resume_at, state, used_today, waiting } = checks;
  const name = nameOf(checks);
  const again = `try again ${nextTry(resume_at, now)}.`;
  if (progress.goes_on) return allowedOnce(checks) ? "The checks go on." : null;
  if (state === "automation_paused" || needsYou(checks))
    return notNow(holdOf({ ...checks, enabled: true })!, name);
  if (state === "pending_quota")
    return `The checks reached the ${name} limit. They ${again}`;
  if (state === "failed")
    return `The last check got no answer. The checks ${again}`;
  if (state === "helper_busy")
    return `The checks wait: another chai is using ${name}.`;
  if (!enabled || state === "off") return "Automatic checks are off.";
  if (state === "daily_limit")
    // Not "a day": after midnight nothing is checked today yet.
    return (
      `The daily limit is reached: ${plural(used_today, "check")} in the last 24 hours.` +
      (resume_at ? ` The checks go on ${onceMore(resume_at, now, true)}.` : "")
    );
  if (state === "quota_reserved")
    // While something is left, the limit itself stands below with its time.
    return hasLeft(checks)
      ? `The checks leave the rest of the ${name} limit for you.`
      : `The ${name} limit is used up. ${noChecksBefore(resume_at!, now)}.`;
  if (state === "settling")
    return `Jobs are checked again ${nextTry(resume_at, now)}.`;
  // `retry_later` also stands for the end of the last check while nothing else waits.
  if (progress.reading.length) return null;
  if (state === "retry_later" && waiting)
    return `Not all jobs could be checked. The checks ${again}`;
  return waiting ? "No check runs now." : "No new jobs to check.";
}
