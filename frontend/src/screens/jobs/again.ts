// When jobs with an answer from before a change are checked again, in words.
// No React: tests/jobs.test.mjs runs it directly.
import { holdOf, notNow } from "../../shell/ai.ts";
import { nameOf } from "../../shell/limit.ts";
import type { Checks } from "../../shell/needs.ts";
import { formatNumber, nearTime, plural } from "../../ui/format.ts";

/**
 * That jobs have an answer from before a change, and when they are checked again.
 * The server says how many are read now and before which time no other is: here
 * nothing is worked out from the limits.
 */
export function againLine(checks: Checks, now = new Date()) {
  const { jobs, next_at, now: read, settling } = checks.again;
  const name = nameOf(checks);
  const hold = holdOf(checks);
  const them = jobs === 1 ? "it" : "them";
  const when = () => {
    if (hold) return notNow(hold, name);
    if (read === jobs)
      return `${name} checks ${them} again${jobs === 1 ? "" : ", those worth a look first"}.`;
    if (!next_at) return "No check runs now.";
    const time = nearTime(next_at, now, true);
    const others = jobs - read;
    if (read)
      return `${name} can check ${formatNumber(read)} of them again now, the other ${others === 1 ? "one" : formatNumber(others)} not before ${time}.`;
    return settling
      ? `${name} waits at least until ${time}, in case you change more.`
      : `${name} does not check ${them} again before ${time}.`;
  };
  return {
    says: `${plural(jobs, "job")} ${jobs === 1 ? "has" : "have"} an answer from before a change. ${when()}`,
    hold,
  };
}
