// When something was or comes, in a sentence, and what a check waits for. No
// React: tests/where.test.mjs and tests/sources.test.mjs run it directly.
import type { components } from "../../api/schema";
import {
  ago,
  daysBetween,
  formatDay,
  formatTime,
  plural,
} from "../../ui/format.ts";

const UNITS = { m: "minute", h: "hour", d: "day" };

/** "2 hours ago", "yesterday", "on 9 Jan": a past moment in a sentence. */
export const longAgo = (value: Date | string, now = new Date()) =>
  ago(value, now).replace(
    /^(\d+)([mhd])\b/,
    (_, count, unit: keyof typeof UNITS) => plural(Number(count), UNITS[unit]),
  );

/** "at 21:08", "tomorrow at 03:30", "on 9 Jan at 14:00": a coming moment. */
export function atTime(value: string, now = new Date()) {
  const words = clock(value, now);
  if (!words) return "soon";
  if (!words.includes(" ")) return `at ${words}`;
  const day = words.slice(0, words.lastIndexOf(" "));
  return `${day === "tomorrow" ? day : `on ${day}`} at ${formatTime(value)}`;
}

/** "14:00" today, "tomorrow 03:30", or "13 Nov 14:00": a coming moment. */
export function clock(value: string | Date, now = new Date()) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const time = formatTime(date);
  const days = daysBetween(now, date);
  if (date.getTime() <= now.getTime() || days === 0) return time;
  if (days === 1) return `tomorrow ${time}`;
  return `${formatDay(date, now)} ${time}`;
}

/** The reads that say why a queued check does not start. */
export interface Gate {
  collection?: Pick<components["schemas"]["Collection"], "enabled">;
  automation?: Pick<components["schemas"]["Automation"], "paused" | "recovery">;
  providers?: Pick<
    components["schemas"]["Provider"],
    "id" | "name" | "policy" | "runtime"
  >[];
}

/** Recovery after an unproven stop leaves collection running (Recovery.cause). */
const COLLECTING = ["unclean_stop", "marker_missing"];

/** Whether recovery holds every job site, so nothing can be confirmed. */
export const inRecovery = ({ automation }: Gate) =>
  !!automation?.recovery && !COLLECTING.includes(automation.recovery.cause);

/** Why a check of this provider waits, as the end of "Waiting to start: …". */
export function waitingReason(kind: string, gate: Gate, now = new Date()) {
  if (inRecovery(gate)) return "Chai waits until you have looked at your data";
  if (gate.automation?.paused) return "all automatic work is paused";
  if (gate.collection?.enabled === false) return "all checks are paused";
  const provider = gate.providers?.find(({ id }) => id === kind);
  if (!provider) return "";
  if (!provider.policy.enabled) return `requests to ${provider.name} are off`;
  const until = provider.runtime.cooldown_until;
  if (!until || !(new Date(until) > now)) return "";
  return kind === "career_ops"
    ? `chai can visit the Map again ${atTime(until, now)}`
    : `${provider.name} asked chai to wait until ${clock(until, now)}`;
}

/** That chai may not ask `name` before `until`. */
export const waits = (until: string, name: string) =>
  `Chai has to wait until ${clock(until)} before it asks ${name} again.`;
