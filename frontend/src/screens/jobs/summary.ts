// What Street says about a job in the same words as Jobs: its
// verdict and the dates of its ad. Its own module, so Street does not load
// Jobs. No React: tested directly.
import type { Schema } from "../../api/client";
import { OLDEST_CHECKED } from "../../shell/limit.ts";
import {
  ago,
  dayName,
  dayOf,
  daysBetween,
  isoDay,
  plural,
} from "../../ui/format.ts";
import { PROGRAMS, PROVIDERS } from "../ai/programNames.ts";

/** Unchecked ads in the current search, including those outside the queue. */
export function uncheckedLine({
  unchecked,
  unchecked_failed: failed,
  unchecked_old: old,
  unchecked_unlisted_fresh: gone,
}: Schema<"VerdictCounts">) {
  const waiting = unchecked - failed - old - gone;
  const lines = [];
  if (waiting)
    lines.push(
      `${plural(waiting, "ad is", "ads are")} waiting for a first check.`,
    );
  if (old) {
    lines.push(
      `${plural(old, "ad")} over ${OLDEST_CHECKED}\u00a0days old ${old === 1 ? "stays" : "stay"} unchecked.`,
    );
  }
  return lines.join(" ");
}

type Job = Pick<Schema<"JobSummary">, "ad_age">;

/** Who made a change: "by you", "by <token name>", "by a source". */
export function actorPhrase(label?: string | null) {
  if (!label) return "";
  if (label === "owner") return "by you";
  if (label === "system") return "by a source";
  if (label.startsWith("agent:"))
    return `by ${label.slice(6) || "an agent or script"}`;
  return `by ${label}`;
}

export const VERDICTS = {
  fits: "Fits",
  maybe: "Maybe",
  no_fit: "Doesn't fit",
} as const;

/** Only chai match puts the harness before its model. A key can state any model. */
export function checkedBy({ judged_by, model }: Schema<"Fit">) {
  const program =
    judged_by === "agent:chai" &&
    PROVIDERS.find((id) => id === model.split(" ")[0]);
  return program
    ? PROGRAMS[program].name
    : judged_by.replace(/^agent:/, "") || "AI";
}

type Points = Partial<
  Pick<Schema<"JobVerdict">, "points_met" | "points_total">
>;
/** How many points of the ad a person meets: "4 of 6 points". */
export const pointsLine = (verdict?: Points | null) =>
  verdict?.points_total
    ? `${verdict.points_met} of ${plural(verdict.points_total, "point")}`
    : "";

/** Name the most frequent checker once, with the first in reading order breaking ties. */
export function checksOf(jobs: { verdict?: Schema<"Fit"> | null }[]) {
  const counts = new Map<string, number>();
  for (const { verdict } of jobs) {
    if (!verdict) continue;
    const name = checkedBy(verdict);
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  const by = [...counts].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
  return { by, mixed: counts.size > 1 };
}

/** Whether a new job has a verdict: Jobs then has groups, Street what fits. */
export const isJudged = (verdicts: Schema<"VerdictCounts">) =>
  verdicts.relevant + verdicts.hidden > 0;

/**
 * The `lang` of an ad's words. An ad in two languages has none: nobody knows
 * which of its words is in which.
 */
export const langOf = ({ signals }: Pick<Schema<"JobSummary">, "signals">) =>
  signals.languages.length === 1 ? signals.languages[0] : undefined;

/**
 * An agent's or a posting's words with at most four marks on a letter, more
 * than any language stacks, so that they stay within their line.
 */
export const capMarks = (text: string) =>
  text.replace(/(\p{M}{4})\p{M}+/gu, "$1");

/** The age in a row, with the day found beside a posted date on the job. */
interface AdDate {
  label: Schema<"AdAge">["kind"] | "seen";
  at: string;
  renewed?: string | null;
  undated?: boolean;
}

/** The service weighs the evidence from all sources. */
export function adDates({ ad_age: age }: Job): AdDate[] {
  const dates: AdDate[] = [
    {
      label: age.kind,
      at: age.at,
      renewed: age.renewed_at,
      undated: age.undated,
    },
  ];
  if (age.kind === "posted" || age.kind === "new_since")
    dates.push({ label: "seen", at: age.found_at });
  return dates;
}

/** The day of a moment as chai writes it: "9 January". */
export const dayText = (value: Date | string, now = new Date()) =>
  dayName(isoDay(dayOf(value)), now);

/** Only a date from the ad can say "Posted today". */
export function adDateText(
  { label, at, renewed, undated }: AdDate,
  now = new Date(),
) {
  const day = isoDay(dayOf(at));
  const when = dayText(day, now);
  const renewal = renewed ? `. Date renewed on ${dayText(renewed, now)}` : "";
  if (label === "new_since") return `New since ${when}${renewal}`;
  if (label === "first_look")
    return `Online since ${when} or earlier${renewal}`;
  if (label === "found")
    return `Found on ${when}${undated ? ". No date given" : renewal}`;
  const age = daysBetween(day, now);
  const date = age < 0 || age > 6 ? `on ${when}` : ago(day, now);
  if (label === "seen") return `Found ${date}`;
  return `Posted ${date}${renewal}`;
}

/** The date and check status in an ad list. In date-found order, show that date first. */
export function ageOf(job: Schema<"JobSummary">, foundFirst = false) {
  const [age, seen] = adDates(job);
  const dates = foundFirst && seen ? [seen, age] : [age];
  return {
    at: dates[0].at,
    words:
      dates.map((date) => adDateText(date)).join(". ") +
      (job.group?.why === "failed" ? ". No opinion" : ""),
  };
}
