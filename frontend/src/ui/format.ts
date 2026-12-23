// One format per kind of value. Dates are relative within a week, then
// "13 Nov", with the year only when it is not the current one. No date on the
// screen is written in ISO.
import { MONTHS, today } from "./days.ts";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** Stands where a value is missing. */
export const EMPTY = "—";

/** The short name of a date's month: "Nov". */
const shortMonth = (date: Date) => MONTHS[date.getMonth()].slice(0, 3);

/** Whether a value is a day without a time: "2026-11-12". */
const isDay = (value: Date | string | number): value is string =>
  typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);

/** A moment; a date-only "2026-11-12" is that local day, not UTC midnight. */
function toDate(value: Date | string | number) {
  if (value instanceof Date) return value;
  if (isDay(value)) {
    const [year, month, date] = value.split("-").map(Number);
    return new Date(year, month - 1, date);
  }
  return new Date(value);
}

/** The local calendar day of a moment or of "2026-11-12", at midnight. */
export function dayOf(value: Date | string | number) {
  const date = toDate(value);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

/**
 * The moment a local calendar day starts, as the API takes times: a bare
 * date would be read as midnight UTC.
 */
export function dayStart(day: string) {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(year, month - 1, date).toISOString();
}

/** "2026-11-14": the local calendar day, as the API takes dates. */
export { today as isoDay } from "./days.ts";

/** Whole calendar days from one day to another (negative when earlier). */
export function daysBetween(
  from: Date | string | number,
  to: Date | string | number,
) {
  return Math.round((dayOf(to).getTime() - dayOf(from).getTime()) / DAY);
}

/**
 * "13 Nov", or "13 Nov 2025" when the year is not the current one.
 */
export function formatDay(value: Date | string | number, now = new Date()) {
  const date = toDate(value);
  if (Number.isNaN(date.getTime())) return EMPTY;
  const thisYear = date.getFullYear() === now.getFullYear();
  const short = `${date.getDate()} ${shortMonth(date)}`;
  return thisYear ? short : `${short} ${date.getFullYear()}`;
}

/**
 * How long ago a past moment was, in steps: "now", minutes,
 * hours today, "yesterday", days within the week, else an older "day".
 */
function elapsed(
  value: Date | string | number,
  now: Date,
): ["now" | "m" | "h" | "yesterday" | "d" | "day", number] {
  const date = toDate(value);
  const diff = now.getTime() - date.getTime();
  const days = daysBetween(date, now);
  if (diff < MINUTE) return ["now", 0];
  if (diff < HOUR) return ["m", Math.floor(diff / MINUTE)];
  if (diff < DAY && days === 0) return ["h", Math.floor(diff / HOUR)];
  if (days === 1) return ["yesterday", 1];
  if (days < 7) return ["d", days];
  return ["day", days];
}

/**
 * "3h ago", "yesterday", "on 13 Nov": a past moment inside a sentence. A day without a time never gets an hour:
 * "today", "3 days ago", and "on 13 Nov" also when it is still to come.
 */
export function ago(value: Date | string | number, now = new Date()) {
  if (isDay(value)) {
    const days = daysBetween(value, now);
    if (days === 0) return "today";
    if (days < 0) return `on ${formatDay(value, now)}`;
    if (days > 1 && days < 7) return `${days} days ago`;
  }
  const [step, count] = elapsed(value, now);
  if (step === "now") return "just now";
  if (step === "yesterday") return "yesterday";
  if (step === "day") return `on ${formatDay(value, now)}`;
  return `${count}${step} ago`;
}

/** The time of day on the 24-hour clock: "14:05". */
export function formatTime(value: Date | string | number) {
  const date = toDate(value);
  if (Number.isNaN(date.getTime())) return EMPTY;
  return `${String(date.getHours()).padStart(2, "0")}:${String(
    date.getMinutes(),
  ).padStart(2, "0")}`;
}

/**
 * The full moment for a tooltip: "Fri 13 Nov 2026, 14:05". A day without a time has none: "Fri 13 Nov 2026".
 */
export function formatFull(value: Date | string | number) {
  const date = toDate(value);
  if (Number.isNaN(date.getTime())) return EMPTY;
  const full = `${WEEKDAYS[date.getDay()]} ${date.getDate()} ${shortMonth(
    date,
  )} ${date.getFullYear()}, ${formatTime(date)}`;
  return isDay(value) ? full.slice(0, full.lastIndexOf(",")) : full;
}

/**
 * A count with its noun: "1 job", "3 jobs", "2 entries".
 */
export function plural(count: number, one: string, many = `${one}s`) {
  return `${formatNumber(count)} ${count === 1 ? one : many}`;
}

/** How long something counts, give or take 5 percent: "5 hours", "week", "90 minutes". */
export function duration(minutes: number) {
  const days = (minutes * MINUTE) / DAY;
  if (days > 2) return days > 20 ? "month" : "week";
  if (days >= 0.95) return "day";
  const hours = Math.round(minutes / 60);
  const isWhole = Math.abs(minutes / 60 - hours) <= hours / 20;
  const text = isWhole ? plural(hours, "hour") : plural(minutes, "minute");
  return text.replace(/^1 /, "");
}

/** Names in a sentence: the `first` ones by name, "A, B and 4 more". */
export function named(names: string[], first = 2) {
  const some = names.length > first + 1;
  const shown = names.slice(0, some ? first : -1);
  const last = some ? `${names.length - first} more` : names.at(-1)!;
  return shown.length ? `${shown.join(", ")} and ${last}` : last;
}

/** Further away than this, a day needs its year. */
const YEAR_AFTER = 300;

/** "9 January", with the year only when it is far away. */
export function dayName(day: string, now = new Date()) {
  const far = Math.abs(daysBetween(now, day)) > YEAR_AFTER;
  return dayOf(day).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: far ? "numeric" : undefined,
  });
}

/** "yesterday", "today" and "tomorrow", "Sunday" within a week, else "9 January". */
export function nearDay(day: string, now = new Date()) {
  const days = daysBetween(now, day);
  if (Math.abs(days) <= 1) return ["yesterday", "today", "tomorrow"][days + 1];
  return days > 0 && days < 7 ? weekday(day) : dayName(day, now);
}

/**
 * A moment to come: "18:00", or on another day its day, since the hour alone
 * could read like one that has passed: "tomorrow", "Sunday". `exact` adds the
 * hour to the day: "tomorrow at 09:00". It is rounded to a minute.
 */
export function nearTime(
  value: string | number,
  now = new Date(),
  exact = false,
) {
  const at = new Date(Math.round(+toDate(value) / MINUTE) * MINUTE);
  const time = formatTime(at);
  if (daysBetween(now, at) <= 0) return time;
  const day = nearDay(today(at), now);
  return exact ? `${day} at ${time}` : day;
}

export const weekday = (day: string) =>
  dayOf(day).toLocaleDateString("en-GB", { weekday: "long" });

/** "Thursday 24 December". */
export const fullDay = (day: string, now = new Date()) =>
  `${weekday(day)} ${dayName(day, now)}`;

/**
 * Text from a PDF, an ad or an agent, as it may be drawn: a character that
 * forces a direction could turn the words around it, so it shows as U+FFFD.
 */
export const inert = (text: string) =>
  text.replace(/[\u202a-\u202e\u2066-\u2069]/g, "\ufffd");

/** The first letter of a sentence. */
export const capital = (text: string) =>
  text.charAt(0).toUpperCase() + text.slice(1);

const numbers = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });

/** A count or amount: "25,000". */
export const formatNumber = (value: number | null | undefined) =>
  value == null || Number.isNaN(value) ? EMPTY : numbers.format(value);
