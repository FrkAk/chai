// How long the checks of the waiting jobs take, in words. No React:
// tests/shell.test.mjs runs it directly.
import { nearTime, plural } from "../ui/format.ts";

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
