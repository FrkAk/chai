// What the pages of the sources read out of a source, a check and the schedule.
// Pure functions without React, so they are tested on their own
// (tests/sources.test.mjs).
import { ApiError, type Schema } from "../../api/client.ts";
import type { components } from "../../api/schema";
import { capital, plural } from "../../ui/format.ts";

/** A source as the screen reads it: the API's Source. */
export type SourceView = components["schemas"]["Source"];

/** A collection run (a check) as Recent checks reads it. */
export type CheckView = components["schemas"]["CollectionRun"];

/** The kinds a person chooses between. */
export type SourceKind = "search" | "company" | "feed" | "hn" | "arbeitnow";

export function kindOf(source: { kind: string }): SourceKind {
  if (source.kind === "sites") return "search";
  if (source.kind === "rss") return "feed";
  if (source.kind === "hnhiring") return "hn";
  if (source.kind === "arbeitnow") return "arbeitnow";
  return "company";
}

/** The job sites a search asks, by id, in the order of the form. */
export const SITES: [string, string][] = [
  ["linkedin", "LinkedIn"],
  ["indeed", "Indeed"],
  ["glassdoor", "Glassdoor"],
  ["arbeitsagentur", "Arbeitsagentur"],
  ["eleman", "Eleman.net"],
  ["kariyer", "Kariyer.net"],
];

/** The terms notes of the given job sites whose terms are a risk, in the schemas' order. */
export const siteRisks = (
  terms: components["schemas"]["SiteTerms"][],
  sites: string[],
) =>
  terms.filter(
    (site) => site.status === "risk" && sites.includes(String(site.site)),
  );

// The markets Indeed and Glassdoor have a site for: the stored value (the
// collector's name for it) and the name a person reads.
const MARKETS = [
  "argentina", "australia", "austria", "bahrain", "belgium", "brazil",
  "canada", "chile", "china", "colombia", "costa rica", "czech republic",
  "denmark", "ecuador", "egypt", "finland", "france", "germany", "greece",
  "hong kong", "hungary", "india", "indonesia", "ireland", "israel", "italy",
  "japan", "kuwait", "luxembourg", "malaysia", "mexico", "morocco",
  "netherlands", "new zealand", "nigeria", "norway", "oman", "pakistan",
  "panama", "peru", "philippines", "poland", "portugal", "qatar", "romania",
  "saudi arabia", "singapore", "south africa", "south korea", "spain",
  "sweden", "switzerland", "taiwan", "thailand", "türkiye", "ukraine",
  "united arab emirates", "uk", "usa", "uruguay", "venezuela", "vietnam",
]; // prettier-ignore
const MARKET_NAMES: Record<string, string> = {
  uk: "United Kingdom",
  usa: "United States",
};
export const marketName = (value: string) =>
  MARKET_NAMES[value] ??
  value.replace(/(^|\s)\p{L}/gu, (letter) => letter.toUpperCase());
/** The countries a search can name, by the name a person reads. */
export const COUNTRIES: [value: string, label: string][] = MARKETS.map(
  (value): [string, string] => [value, marketName(value)],
).sort((a, b) => a[1].localeCompare(b[1], "en"));

/** The country a free-text location names ("Zurich, Switzerland"), if any. */
export function countryIn(location: string) {
  const words = location.toLowerCase();
  return (
    COUNTRIES.find(([value, label]) =>
      new RegExp(
        `(^|[\\s,(])(${value}|${label.toLowerCase()})($|[\\s,)])`,
        "u",
      ).test(words),
    )?.[0] ?? ""
  );
}

export const siteName = (id: string) =>
  SITES.find(([key]) => key === id)?.[1] ?? capital(id);

/** Names in a sentence: "A, B and C". */
export const together = (names: string[]) =>
  names.length < 2
    ? names.join("")
    : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/** "boards.greenhouse.io/northstar" from a URL, without the scheme. */
export function shortUrl(url: string) {
  try {
    const parsed = new URL(url);
    const path = parsed.pathname.replace(/\/$/, "");
    return parsed.host.replace(/^www\./, "") + path;
  } catch {
    return url;
  }
}

export const text = (value: unknown) =>
  typeof value === "string" ? value.trim() : "";
export const list = (value: unknown) =>
  Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];

const ACTIVE = ["queued", "running"];
export const isActive = (state: unknown) =>
  typeof state === "string" && ACTIVE.includes(state);

export const number = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) ? value : 0;

// The schedule. Each source keeps its own; the screen shows and sets one
// interval for all of them.
export const INTERVALS = [15, 30, 60, 180, 360, 720, 1440];

/** A source's interval in minutes; null for daily times. */
export function intervalOf(schedule: Record<string, unknown>) {
  if (schedule.kind === "daily") return null;
  return number(schedule.minutes) || 1440;
}

/** How often a day chai looks into a source on its own. */
function timesADay({ schedule }: Pick<SourceView, "schedule">) {
  const minutes = intervalOf(schedule);
  if (minutes !== null) return 1440 / minutes;
  return Array.isArray(schedule.times) ? schedule.times.length : 1;
}

/** The sources that chai would look into less often with this interval. */
export const slowedBy = (sources: SourceView[], minutes: number) =>
  sources.filter((source) => timesADay(source) > 1440 / minutes);

/** The interval every source shares, or null when they differ. */
export function commonInterval(sources: SourceView[]) {
  const values = new Set(sources.map((source) => intervalOf(source.schedule)));
  if (values.size !== 1) return null;
  return [...values][0];
}

/** Only a complete, unambiguous list can supply a shared schedule or bulk targets. */
export function completeSources(sources: SourceView[], total?: number) {
  return (
    sources.length === total &&
    new Set(sources.map((source) => source.id)).size === total &&
    sources.every(
      ({ id, version }) =>
        typeof id === "string" &&
        id.trim() &&
        Number.isSafeInteger(version) &&
        version > 0,
    )
  );
}

/** How much of a refusal is said after the counts, which matter more. */
const REASON_LETTERS = 200;

/** Send one frozen selection in order. Only count a batch with a matching receipt. */
export async function applySources(
  selection: { items: Schema<"SourceVersion">[]; minutes?: number },
  send: (body: Schema<"SourceBulk">) => Promise<Schema<"BatchResult">>,
  offline = () => false,
) {
  const { items: targets, minutes } = selection;
  const configure = minutes !== undefined;
  let succeeded = 0;
  let failed = 0;
  let unknown = 0;
  let reason = "";
  for (let start = 0; start < targets.length; start += 200) {
    if (offline()) break;
    const items = targets.slice(start, start + 200);
    unknown = items.length;
    const result = await send(
      configure
        ? {
            action: "configure",
            items,
            patch: { schedule: { kind: "interval", minutes } },
          }
        : { action: "run", items },
    ).catch(() => null);
    if (
      !result ||
      result.total !== items.length ||
      !Array.isArray(result.items) ||
      result.items.length !== items.length ||
      !result.items.every(
        (item, index) =>
          item?.index === index &&
          item.id === items[index].id &&
          typeof item.ok === "boolean",
      )
    )
      break;
    const refused = result.items.filter((item) => !item.ok);
    if (
      result.failed !== refused.length ||
      result.succeeded !== items.length - refused.length
    )
      break;
    unknown = 0;
    succeeded += result.succeeded;
    failed += result.failed;
    const message = refused[0]?.error?.message;
    if (typeof message === "string") reason ||= message;
  }

  const unsent = targets.length - succeeded - failed - unknown;
  const messages = [];
  if (succeeded)
    messages.push(
      configure
        ? `Changed ${plural(succeeded, "source")}.`
        : `Checking ${plural(succeeded, "source")} now.`,
    );
  if (failed)
    messages.push(
      `Could not ${configure ? "change" : "check"} ${plural(failed, "source")}.`,
    );
  if (unknown) messages.push(`No answer for ${plural(unknown, "source")}.`);
  if (unsent) messages.push(`Nothing sent for ${plural(unsent, "source")}.`);
  if (unknown || unsent)
    messages.push("Look at the list before you try again.");
  if (reason)
    messages.push(
      reason.length > REASON_LETTERS
        ? `${reason.slice(0, REASON_LETTERS)}…`
        : reason,
    );
  return {
    message: messages.join(" "),
    tone:
      failed || unknown || unsent ? ("error" as const) : ("success" as const),
  };
}

/** The country most searches use, to prefill a new one. */
export function usualCountry(sources: SourceView[]) {
  const seen = new Map<string, number>();
  for (const source of sources) {
    const country = text(source.config.country);
    if (country) seen.set(country, (seen.get(country) ?? 0) + 1);
  }
  return [...seen].sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
}

/** The job sites the sources ask, as provider ids of the request gate. */
export function sitesInUse(sources: SourceView[]) {
  const ids = new Set<string>();
  for (const source of sources) {
    if (source.kind === "sites")
      for (const site of list(source.config.providers)) ids.add(site);
    else ids.add(source.kind);
  }
  return ids;
}

/** The failed tasks of a check, to queue them again. */
export function failedTasks(check: CheckView) {
  return (check.tasks ?? [])
    .filter((task) => task.state === "failed" && typeof task.id === "string")
    .map((task) => task.id as string);
}

/** Whether a previewed posting came with its text. */
export const hasText = (item: Record<string, unknown>) =>
  typeof item.posting === "string" && item.posting.trim() !== "";

type Previewed = {
  items: Record<string, unknown>[];
  diagnostics?: Record<string, unknown>[];
};

/** A Test's list with the text that the answer for one posting brought, and what the site said. */
export function withText<T extends Previewed>(before: T, answer: Previewed): T {
  const id = (item: Record<string, unknown>) =>
    String(item.source_key ?? item.url);
  const arrived = new Map(
    answer.items.filter(hasText).map((item) => [id(item), item]),
  );
  return {
    ...before,
    items: before.items.map((item) => arrived.get(id(item)) ?? item),
    diagnostics: answer.diagnostics,
  };
}

/** A place where a company has jobs, or one that somebody chose. */
export interface Place {
  name: string;
  /** Left out where chai cannot tell how many jobs a chosen place has. */
  jobs?: number;
  /** The person looks for work there. */
  yours: boolean;
  /** A large city, which stands for the towns around it too. */
  around: boolean;
  /** Its text in the filter: somebody may have written "Munich" for "München". */
  text: string;
  /** It was chosen in one of the answers. Then it stays, though it is not on the list. */
  chosen: boolean;
}

type Listed = Pick<Schema<"SourcePreviewResult">, "whole_list" | "places">;

/** The places of an answer. `before` are those of the answer it replaces. */
export function placesOf(
  { whole_list, places = [] }: Listed,
  before: Place[] = [],
): Place[] {
  const old = new Map(before.map((place) => [place.name, place]));
  // When no ad names a place, nobody knows how many jobs are in the chosen ones.
  const nowhere = places.every(({ chosen, jobs }) => chosen !== null && !jobs);
  const now = places.map(({ name, jobs, yours, around, chosen }) => {
    const known = old.get(name);
    const sure =
      chosen === null || known?.jobs !== undefined || (whole_list && !nowhere);
    // "Munich" and "München" are both saved, and only "Munich" is still ticked:
    // it stays the tick of its own.
    const other =
      known && before.some((one) => one !== known && one.text === chosen);
    return {
      name,
      jobs: sure ? jobs : undefined,
      yours,
      around,
      text: (other ? null : chosen) ?? known?.text ?? name,
      chosen: chosen !== null || !!known?.chosen,
    };
  });
  const gone = ({ name, text }: Place) =>
    now.every((place) => place.name !== name && place.text !== text);
  return [...now, ...before.filter((place) => place.chosen && gone(place))];
}

/** Why a change to a source was not kept, and what to do about it. */
export function refusal(error: unknown) {
  if (!(error instanceof ApiError))
    return "Chai did not answer, so it is not certain that this was done. Look at the list before you try again.";
  if (error.status === 409)
    return "This source changed somewhere else meanwhile. Look at it, then try again.";
  return error.fields[0] || error.message;
}
