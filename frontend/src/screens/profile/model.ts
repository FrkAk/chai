// The career record as a CV: which section an entry belongs to, how its dates read,
// where a new entry goes, and the skills of the whole record. Pure (no React,
// no client), so it is tested directly (tests/profile.test.mjs).
import { isRefusal } from "../../api/refusal.ts";

export type Kind =
  | "experience"
  | "project"
  | "course"
  | "education"
  | "award"
  | "publication"
  | "fact"
  | "skill"
  | "language"
  | "other";

export const KINDS: Record<Kind, string> = {
  experience: "Experience",
  education: "Education",
  course: "Course",
  project: "Project",
  award: "Award",
  publication: "Publication",
  language: "Language",
  skill: "Skill",
  fact: "Fact",
  other: "Other",
};

export interface Dates {
  kind: "single" | "period";
  start: string;
  end?: string | null;
  current?: boolean;
}

/** A key that sorts newer entries first: current, then the latest end. */
export function recency(dates?: Partial<Dates> | null) {
  if (!dates?.start) return "";
  const last = dates.current ? "9999-99" : dates.end || dates.start;
  return `${last.padEnd(7, "-99")}|${dates.start.padEnd(7, "-99")}`;
}

// --- The dates of the form: a start and an end, each a month and a year ---

export interface DateDraft {
  startMonth: string;
  startYear: string;
  endMonth: string;
  endYear: string;
  current: boolean;
}

export function dateDraft(dates?: Partial<Dates> | null): DateDraft {
  const [startYear = "", startMonth = ""] = (dates?.start || "").split("-");
  const [endYear = "", endMonth = ""] = (dates?.end || "").split("-");
  return {
    startYear,
    startMonth,
    endYear,
    endMonth,
    current: Boolean(dates?.current),
  };
}

const isYear = (text: string) => /^(?!0000)[0-9]{4}$/.test(text);

/**
 * The stored dates of a draft, or an error that says how to fix it and where:
 * at which of the two days, and in which of its two controls.
 * No start means no dates; a start alone is one date; an end or "until now"
 * makes a period. A month alone says too little.
 */
export function datesOf(
  draft: DateDraft,
):
  | { dates: Dates | null; error?: undefined }
  | { error: string; at: "start" | "end"; part: "month" | "year" } {
  const startYear = draft.startYear.trim(),
    endYear = draft.endYear.trim();
  if (!startYear) {
    if (draft.startMonth || endYear || draft.endMonth || draft.current)
      return {
        error: "Add the year it began, like 2021.",
        at: "start",
        part: "year",
      };
    return { dates: null };
  }
  const digits = "Write the year with four digits, like 2021.";
  if (!isYear(startYear)) return { error: digits, at: "start", part: "year" };
  const start = startYear + (draft.startMonth ? `-${draft.startMonth}` : "");
  if (draft.current) return { dates: { kind: "period", start, current: true } };
  if (!endYear && draft.endMonth)
    return {
      error: "Add the year it ended, like 2021.",
      at: "end",
      part: "year",
    };
  if (!endYear) return { dates: { kind: "single", start } };
  if (!isYear(endYear)) return { error: digits, at: "end", part: "year" };
  const end = endYear + (draft.endMonth ? `-${draft.endMonth}` : "");
  const from = start.length === 7 ? start : `${start}-01`;
  const to = end.length === 7 ? end : `${end}-12`;
  if (from > to)
    return {
      error: "This is before the day it began.",
      at: "end",
      part: startYear === endYear ? "month" : "year",
    };
  return { dates: { kind: "period", start, end, current: false } };
}

// --- Order: the stored position, chosen from the dates for a new entry ---

/** Group by a key, keeping the order. */
export function groups<Item, Key>(items: Item[], key: (item: Item) => Key) {
  const map = new Map<Key, Item[]>();
  for (const item of items) {
    const group = map.get(key(item));
    if (group) group.push(item);
    else map.set(key(item), [item]);
  }
  return map;
}
export const byPosition = <Item extends { position: number }>(
  items: Item[] = [],
) => [...items].sort((a, b) => a.position - b.position);

interface Placed {
  id: string;
  position: number;
  dates?: Partial<Dates> | null;
}

/**
 * The position of a new entry among the entries of its section (in their
 * shown order): before the first one it is newer than, otherwise last. When
 * there is no gap, the section is spread out first (`moves`).
 */
export function placeNew(section: Placed[], dates: Partial<Dates> | null) {
  const key = recency(dates);
  let index = section.length;
  if (key) index = section.findIndex((entry) => recency(entry.dates) < key);
  if (index < 0) index = section.length;
  return placeAt(section, index);
}

/** The position that puts an item at `index` of `list`, and any moves. */
function placeAt(list: Placed[], index: number) {
  const before = list[index - 1]?.position;
  const after = list[index]?.position;
  if (after === undefined)
    return { position: (before ?? -1) + 1, moves: [] as Placed[] };
  if (before === undefined && after > 0)
    return { position: after - 1, moves: [] as Placed[] };
  if (before !== undefined && after - before > 1)
    return {
      position: before + Math.floor((after - before) / 2),
      moves: [] as Placed[],
    };
  // No room: spread the list ten apart, leaving a gap at `index`.
  const base = list[0]?.position ?? 0;
  const moves: Placed[] = [];
  list.forEach((entry, at) => {
    const position = base + (at < index ? at : at + 1) * 10;
    if (position !== entry.position) moves.push({ ...entry, position });
  });
  return { position: base + index * 10, moves };
}

// --- Skills of the whole record ---

/** Every skill once (first spelling), the most used first. */
export function allSkills(entries: { skills?: string[] }[]) {
  const counts = new Map<string, { name: string; count: number; at: number }>();
  let at = 0;
  for (const entry of entries)
    for (const skill of entry.skills ?? []) {
      const key = skill.trim().toLowerCase();
      if (!key) continue;
      const found = counts.get(key);
      if (found) found.count++;
      else counts.set(key, { name: skill.trim(), count: 1, at: at++ });
    }
  return [...counts.values()]
    .sort((a, b) => b.count - a.count || a.at - b.at)
    .map((item) => item.name);
}

/** The text of a link: its label, or the address without the scheme. */
export function linkText(link: { label?: string; url?: string }) {
  return (
    link.label?.trim() ||
    (link.url || "").replace(/^https?:\/\//, "").replace(/\/$/, "")
  );
}

/** An address a person typed, made absolute: "example.org" → https://… */
export function linkHref(url: string) {
  const value = url.trim();
  if (!value) return "";
  if (/^(https?:|mailto:)/i.test(value)) return value;
  return `https://${value}`;
}

// --- Review: what a prepared CV may use, and what is still to check ---

/** What a review reads of an entry, or of a highlight (it has `approved`). */
export interface Fact {
  id: string;
  version: number;
  verified?: boolean;
  approved?: boolean;
  visibility: "visible" | "ask" | "hidden";
  /** Job checks can use it only after the person checks it. */
  needs_check?: boolean | null;
}

/** Whether a fact is a highlight rather than an entry. */
export const isHighlight = (fact: Fact) => fact.approved !== undefined;

/** Whether the person has checked this fact. */
export function checkOf(fact: Fact) {
  return (fact.approved ?? fact.verified) ? "verified" : "unverified";
}

/** The facts of an entry to check: a hidden one never reaches a CV. */
export function factsToCheck(entry: Fact, highlights: Fact[]) {
  if (entry.visibility === "hidden") return [];
  return [entry, ...highlights].filter(
    (fact) => fact.visibility !== "hidden" && checkOf(fact) !== "verified",
  );
}

export interface FactChange {
  verified?: boolean;
  visibility?: Fact["visibility"];
}

/** One item of a review, against the version of the fact that is shown. */
export const reviewOf = (fact: Fact, change: FactChange) => ({
  type: isHighlight(fact) ? ("highlight" as const) : ("entry" as const),
  id: fact.id,
  expected_version: fact.version,
  ...change,
});
export type ReviewItem = ReturnType<typeof reviewOf>;

/**
 * The change that takes `change` back: what the fact said of the same things
 * before.
 */
export const undoReview = (fact: Fact, change: FactChange): FactChange => ({
  ...(change.verified !== undefined && {
    verified: fact.approved ?? fact.verified,
  }),
  ...(change.visibility && { visibility: fact.visibility }),
});

/** Confirm the facts the person saw. */
export const verifying = (facts: Fact[]) =>
  facts.map((fact) => reviewOf(fact, { verified: true }));

/** The most items one review request takes. */
const REVIEW_LIMIT = 200;

/** A review in as many parts as it needs requests. */
export const batchesOf = (items: ReviewItem[]) =>
  Array.from({ length: Math.ceil(items.length / REVIEW_LIMIT) }, (_, at) =>
    items.slice(at * REVIEW_LIMIT, (at + 1) * REVIEW_LIMIT),
  );

/** What a failed request tells us about a possibly multi-step save. */
export function saveFailureTitle(error: Error, partial: boolean) {
  if (isRefusal(error))
    return partial ? "A part is kept, the rest is not." : "This was not kept.";
  return partial
    ? "A part is kept. Chai could not confirm the rest."
    : "Chai could not confirm that this was kept.";
}

/**
 * Send a review, one request after another. Each applies whole or not at
 * all; the first that fails ends the review, and the error says how many
 * facts were checked (only checking sends several) and what is unknown.
 */
export async function sendReview(
  items: ReviewItem[],
  send: (items: ReviewItem[]) => Promise<unknown>,
) {
  let done = 0;
  for (const batch of batchesOf(items))
    try {
      await send(batch);
      done += batch.length;
    } catch (error) {
      const some = done ? `${done} of ${items.length} facts are checked. ` : "";
      throw Error(
        isRefusal(error)
          ? `${some || (items.length > 1 ? "Nothing is checked. " : "")}${(error as Error).message}`
          : `${some}Chai could not confirm the ${some ? "rest" : items.length > 1 ? "answers" : "answer"}. Look at what the page shows now.`,
        { cause: error },
      );
    }
}
