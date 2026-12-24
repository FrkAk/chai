// What the page of a job says about a check that the person asked for. Pure:
// tests/jobs.test.mjs.
import { ApiError } from "../../api/client.ts";
import { holdOf, type Hold } from "../../shell/ai.ts";
import { nextTry } from "../../shell/aiWords.ts";
import { nameOf } from "../../shell/limit.ts";
import type { Checks } from "../../shell/needs.ts";

/** A sentence, and the page that helps where there is one. */
interface Said {
  text: string;
  hold?: Hold;
}

const limit = (checks: Checks, resumes: string | null, now: Date) =>
  `${nameOf(checks)} has reached its limit. It tries again ${nextTry(resumes, now)}.`;

/** chai lets go of what the person asked for after a day (judging/wishes.py). */
const DAY_MS = 86_400_000;

/** What keeps the program from every check, if the person can do something about it. */
function stopped(checks: Checks, when: "now" | "yet"): Said | null {
  const hold = holdOf({ ...checks, enabled: true });
  if (!hold?.why) return null;
  return {
    text: `${nameOf(checks)} cannot read this ad ${when}. ${hold.why}`,
    hold,
  };
}

/** What becomes of the check that the person asked for. */
export function askedLine(
  checks: Checks,
  { job_id, state }: Checks["asked"][number],
  now = new Date(),
): Said {
  const name = nameOf(checks);
  if (state === "failed")
    return { text: "The check gave no opinion. Nothing has changed here." };
  if (state === "running") return { text: `${name} is reading this ad.` };
  const { resume_at } = checks;
  const isNext =
    checks.asked.find((job) => job.state === "waiting")?.job_id === job_id;
  // It can wait for hours and then begin by itself, so it says how long.
  const then = `This ad ${isNext ? "is next then" : "comes after another one then"}, unless that takes more than a day.`;
  if (checks.state === "pending_quota") {
    const late = resume_at && Date.parse(resume_at) - +now > DAY_MS;
    return {
      text: `${limit(checks, resume_at, now)} ${late ? "That is more than a day away, so ask again then." : then}`,
    };
  }
  if (checks.state === "failed" && resume_at)
    return {
      text: `${name} did not answer. It tries again ${nextTry(resume_at, now)}. ${then}`,
    };
  if (checks.state === "helper_busy")
    return { text: `Another chai is using ${name}. ${then}` };
  const stop = stopped(checks, "yet");
  return stop
    ? { ...stop, text: `${stop.text} ${then}` }
    : {
        text: `${name} reads this ad ${isNext ? "next" : "after another one you asked for"}.`,
      };
}

/** Why the press was refused. The code is what stops every check now. */
export function refusedLine(checks: Checks, error: ApiError, now = new Date()) {
  const state = error.code as Checks["state"];
  const { resume_at = null } = (error.details ?? {}) as {
    resume_at?: string | null;
  };
  if (state === "pending_quota") return { text: limit(checks, resume_at, now) };
  return (
    stopped({ ...checks, state, resume_at: null }, "now") ?? {
      text: error.message,
    }
  );
}
