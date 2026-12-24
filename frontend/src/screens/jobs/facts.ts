// What is known of the open job, in words: when it was seen and checked, and what it has
// in common with another one. No React and no requests: tested directly (tests/jobs.test.mjs).
import { ago, daysBetween, isoDay, named, plural } from "../../ui/format.ts";
import type { Job } from "./model.ts";
import { checkedBy, dayText } from "./summary.ts";

/** How long ago, in words: "just now", "2 hours ago", "on 17 December". */
function sinceWords(at: string, now = new Date()) {
  const minutes = Math.floor((now.getTime() - Date.parse(at)) / 60_000);
  if (minutes < 2) return "just now";
  if (minutes < 60) return `${minutes} minutes ago`;
  if (minutes < 6 * 60)
    return plural(Math.floor(minutes / 60), "hour") + " ago";
  const age = daysBetween(at, now);
  return age > 6 ? `on ${dayText(at, now)}` : ago(isoDay(new Date(at)), now);
}

/** Who checked a job and when, and whether that still holds. */
export function checkedLine(
  verdict: NonNullable<Job["verdict"]>,
  now = new Date(),
) {
  const by = checkedBy(verdict);
  const when = verdict.outdated
    ? ` on ${dayText(verdict.judged_at, now)}, before the ad, your search, your profile or chai changed`
    : `, ${sinceWords(verdict.judged_at, now)}`;
  return `Checked by ${by}${when}.${
    verdict.kept_at
      ? ` Kept by you, ${sinceWords(verdict.kept_at, now)}.`
      : verdict.outdated
        ? ""
        : " You decide."
  }`;
}

/** Whether the source still has the ad: "Still listed today". */
export function listedLine(job: Job, now = new Date()) {
  const { no_longer_listed, unlisted_at } = job.signals;
  if (no_longer_listed)
    return unlisted_at
      ? `No longer listed since ${sinceDay(unlisted_at, now)}`
      : "No longer listed";
  const seen = job.postings
    .filter((posting) => posting.source_id)
    .map((posting) => posting.last_seen_at)
    .sort()
    .at(-1);
  if (!seen) return "";
  return daysBetween(seen, now) <= 0
    ? "Still listed today"
    : `Last seen ${sinceWords(seen, now)}`;
}
/** A day after "since": "yesterday", "17 December". */
const sinceDay = (at: string, now = new Date()) => {
  const age = daysBetween(at, now);
  return age < 1 ? "today" : age === 1 ? "yesterday" : dayText(at, now);
};

/** The day something happened on: "yesterday", "on 16 December". */
export const onDay = (at: string, now = new Date()) =>
  sinceDay(at, now).replace(/^\d/, "on $&");

/** What two records have in common, word for word. */
const SAME: Record<string, string[]> = {
  apply_target: ["link to apply"],
  requisition_id: ["job number"],
  company_title: ["company", "role"],
  company: ["company"],
  title: ["role"],
  location: ["place"],
  posting_text: ["text"],
};
/** What is close, and not the same. */
const NEAR: Record<string, string> = {
  near_identical_text: "almost the same text",
  similar_text: "a similar text",
  similar_title: "a similar role",
};
const DIFFERENT: Record<string, string> = {
  apply_target: "a different link to apply",
  requisition_id: "a different job number",
  location: "a different place",
  seniority: "a different level",
  posting_text: "different text",
};
/** What else speaks against it, each as a sentence. */
const AGAINST: Record<string, string> = {
  posting_date: "They were posted months apart.",
  ambiguous: "One of them also looks like a third job.",
};
/** Why two records look like one job, in sentences, without a score. */
export function reasonsLine(reasons: unknown) {
  const value = (reasons ?? {}) as { matched?: string[]; conflicts?: string[] };
  const matched = value.matched ?? [];
  const same = matched.flatMap((key) => SAME[key] ?? []);
  const alike = [
    ...(same.length ? [`the same ${named(same, Infinity)}`] : []),
    ...matched
      .filter((key) => !SAME[key])
      .map((key) => NEAR[key] || key.replaceAll("_", " ")),
  ];
  const conflicts = value.conflicts ?? [];
  const apart = conflicts
    .filter((key) => !AGAINST[key])
    .map((key) => DIFFERENT[key] || key.replaceAll("_", " "));
  const parts = [];
  if (alike.length) parts.push(`Both have ${alike.join(", and ")}`);
  if (apart.length)
    parts.push(`${alike.length ? "but" : "They have"} ${apart.join(", ")}`);
  return [
    parts.length && `${parts.join(", ")}.`,
    ...conflicts.map((key) => AGAINST[key]),
  ]
    .filter(Boolean)
    .join(" ");
}
