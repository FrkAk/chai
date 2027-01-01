// What the page of the reviewed sources proposes, asks and says. Pure functions without
// React, so they are tested on their own (tests/sources.test.mjs).
import { ApiError } from "../../api/client.ts";
import type { components } from "../../api/schema";
import { capital, named, plural } from "../../ui/format.ts";
import type { SourceView } from "./model.ts";

type Schemas = components["schemas"];
type Directory = Schemas["SourceDirectory"];
type Reviewed = Schemas["ReviewedSource"];
type Selection = Schemas["ConfirmedSelection"];
export type Choice = Schemas["SourceSelection"];
export type Review = Schemas["SelectionReview"];

/** One read of the directory, the saved choice and the review of a choice. */
export interface DirectoryRead {
  directory: Directory;
  state: Selection;
  nearby?: Schemas["NearbyOffices"];
  /** What was reviewed; none when the release has nothing to offer. */
  body?: Schemas["SelectionUpdate"];
  review?: Review;
  /** Why the service refused to review it. */
  refusal?: ApiError;
}

function unique<T>(items: T[]) {
  return [...new Set(items)];
}
const sameItems = (a: string[], b: string[]) =>
  a.length === b.length && a.every((item) => b.includes(item));
/** All of these names in a sentence. */
export const listed = (names: string[]) => named(names, Infinity);
/** Whether two choices name the same cities. Null is every city. */
const sameCities = (a: string[] | null, b: string[] | null) =>
  a && b ? sameItems(a, b) : a === b;

/** "Germany" for the directory's "DE". */
export const countryName = (code: string) =>
  new Intl.DisplayNames("en", { type: "region" }).of(code) ?? code;

/** How many cities one choice can name. */
export const MOST_CITIES = 20;

type Area = Schemas["Geography"] | Schemas["ConfirmedScope"];
type Entry = Directory["items"][number];
type Places = Record<string, string[] | null>;

/** Earlier confirmations had no country and covered Germany alone. */
export const places = (scope: Area): Places => ({
  [scope.country ?? "DE"]: scope.cities,
  ...scope.other_countries,
});

/** Each country where this board has offices. */
export const offices = (item: Entry) => ({
  [item.country]: item.cities,
  ...item.other_countries,
});

/** All named cities in a choice or on a board. */
export const namedCities = (scope: Area | Entry) =>
  [scope.cities ?? [], ...Object.values(scope.other_countries ?? {})].flatMap(
    (names) => names ?? [],
  );

/** Countries in which this board can supply the requested jobs. */
export function covered(item: Entry, scope: Area) {
  const wanted = places(scope);
  return Object.entries(offices(item)).filter(
    ([code, names]) =>
      code in wanted &&
      (!wanted[code] ||
        !names.length ||
        names.some((city) => wanted[code]!.includes(city))),
  );
}

/** Compare the whole area even if the country listed first changed. */
function samePlaces(a: Area, b: Area) {
  const left = places(a),
    right = places(b);
  return (
    JSON.stringify(a.circles ?? []) === JSON.stringify(b.circles ?? []) &&
    sameItems(Object.keys(left), Object.keys(right)) &&
    Object.keys(left).every((code) => sameCities(left[code], right[code]))
  );
}

/** Count a shared source once, even when two of its cities match. */
export const reach = (items: Entry[], cities: string[]) => ({
  there: items.filter((item) =>
    namedCities(item).some((city) => cities.includes(city)),
  ).length,
  everywhere: items.filter((item) => !item.cities.length).length,
});

/** Wished and saved cities first, then the original country before the others. */
export const cityChoices = (items: Entry[], first: string[]) => {
  const home = new Set(
    items.flatMap((item) => offices(item)[items[0].country] ?? []),
  );
  return unique([...first, ...items.flatMap(namedCities)])
    .map((name) => ({
      name,
      ahead: Number(first.includes(name)),
      sources: reach(items, [name]).there,
    }))
    .sort(
      (a, b) =>
        b.ahead - a.ahead ||
        (!a.ahead && Number(home.has(b.name)) - Number(home.has(a.name))) ||
        b.sources - a.sources ||
        a.name.localeCompare(b.name),
    );
};

/** Turn the city boxes into one selection, retaining the single-country form. */
export function area(
  directory: Directory,
  names: string[] | null,
  whole = false,
) {
  const home = directory.items[0]?.country ?? "DE";
  const groups: Places = {};
  if (!names) {
    groups[home] = null;
    for (const item of directory.items)
      for (const code of Object.keys(offices(item))) groups[code] = null;
  } else {
    const byCity = new Map<string, string>();
    for (const coverage of [
      directory.uncovered ?? {},
      ...directory.items.map(offices),
    ])
      for (const [code, cities] of Object.entries(coverage))
        for (const city of cities) byCity.set(city, code);
    for (const name of names)
      (groups[byCity.get(name) ?? home] ??= []).push(name);
    if (whole) groups[home] = null;
    else if (!names.length) groups[home] = [];
  }
  const country = home in groups ? home : Object.keys(groups)[0];
  const cities = groups[country];
  delete groups[country];
  return {
    country,
    cities,
    ...(Object.keys(groups).length ? { other_countries: groups } : {}),
  };
}

/** Propose the wished cities, or every country if none was recognized. */
export function proposal(
  directory: Directory,
  yours: Selection["yours"],
): Choice | null {
  if (!directory.items.length) return null;
  return {
    ...area(directory, yours && yours.slice(0, MOST_CITIES)),
    kinds: unique(directory.items.map((item) => item.kind)),
    excluded_keys: [],
  };
}

/** A new provider joins the proposal once, without changing any saved ticks. */
export function initialChoice({ directory, state }: DirectoryRead) {
  const saved = state.selection;
  if (!saved) {
    const choice = proposal(directory, state.yours);
    return choice && state.suggested
      ? { ...choice, other_countries: undefined, ...state.suggested }
      : choice;
  }
  const kinds = [...saved.kinds];
  if (state.confirmed?.map_added && !kinds.includes("career_ops"))
    kinds.push("career_ops");
  if (state.confirmed?.workday_added && !kinds.includes("workday"))
    kinds.push("workday");
  if (state.confirmed?.avature_added && !kinds.includes("avature"))
    kinds.push("avature");
  if (state.confirmed?.phenom_added && !kinds.includes("phenom"))
    kinds.push("phenom");
  return { ...saved, kinds };
}

/**
 * What can be chosen now, and the selection to review. A choice that the cities
 * do not offer stays in the draft but is not sent, because the service
 * refuses it. A saved kind or exclusion the release dropped can still go.
 */
export function options(
  directory: Directory,
  saved: Choice | null,
  draft: Choice,
) {
  const sources = directory.items.filter((item) => covered(item, draft).length);
  const kinds = unique<string>([
    ...sources.map((item) => item.kind),
    ...(saved && samePlaces(saved, draft) ? saved.kinds : []),
  ]);
  const excluded = saved?.excluded_keys ?? [];
  const keys = new Set([...sources.map((item) => item.key), ...excluded]);
  return {
    kinds,
    sources: sources.filter((item) => draft.kinds.includes(item.kind)),
    /** Exclusions of sources this release no longer lists. */
    unlisted: excluded.filter(
      (key) => !directory.items.some((item) => item.key === key),
    ),
    selection: {
      ...draft,
      kinds: draft.kinds.filter((kind) => kinds.includes(kind)),
      excluded_keys: draft.excluded_keys.filter((key) => keys.has(key)),
    },
  };
}

/** Whether two choices ask for the same sources. */
export const sameChoice = (a: Choice | null, b: Choice) =>
  !!a &&
  samePlaces(a, b) &&
  sameItems(a.kinds, b.kinds) &&
  sameItems(a.excluded_keys, b.excluded_keys);

/** Whether the confirmed scope is exactly this choice. */
const isScope = (scope: Selection["confirmed"], choice: Choice) =>
  !!scope &&
  sameItems(scope.kinds, choice.kinds) &&
  sameItems(scope.excluded_keys, choice.excluded_keys) &&
  samePlaces(scope, choice);

/** Whether the reviewed choice is what is confirmed, with nothing left to do. */
export const isConfirmed = ({ state, review }: DirectoryRead) =>
  !!review &&
  !state.confirmed?.map_added &&
  !state.confirmed?.workday_added &&
  !state.confirmed?.avature_added &&
  !state.confirmed?.phenom_added &&
  sameChoice(state.selection, review.selection) &&
  isScope(state.confirmed, review.selection) &&
  !review.stopping.length &&
  review.items.every((item) => item.effect === "none");

/** A frozen review and any later evidence about it. */
export interface Snapshot {
  read: DirectoryRead;
  /** An edit or explicit retry awaits a new review. */
  reviewing?: boolean;
  answer?: "accepted" | "lost" | ApiError;
  mismatch?: DirectoryRead;
}

/** A successful write replaces both the saved choice and the now obsolete plan. */
export function afterConfirmation(
  shown: Snapshot,
  result: Selection | Error,
): Snapshot {
  if (result instanceof Error) {
    const refused = result instanceof ApiError && result.status < 500;
    return { ...shown, answer: refused ? result : "lost" };
  }
  return {
    read: {
      directory: shown.read.directory,
      state: result,
      nearby: shown.read.nearby,
    },
    answer: "accepted",
  };
}

/** Keep the first mismatch until a requested review actually arrives. */
export function updateSnapshot(
  shown: Snapshot | null,
  fresh?: DirectoryRead,
): Snapshot | null {
  if (!fresh) return shown;
  if (!shown || shown.reviewing) return { read: fresh };
  if (fresh === shown.read || shown.mismatch) return shown;
  if (!shown.read.review && !shown.answer) return { read: fresh };
  // A new release may have dropped a provider from the draft.
  const choice = shown.read.review?.selection ?? shown.read.state.selection;
  if (
    fresh.review &&
    sameChoice(choice, fresh.review.selection) &&
    isConfirmed(fresh)
  )
    return shown.answer === "accepted"
      ? { ...shown, read: fresh }
      : { read: fresh };
  if (
    shown.answer === "accepted" ||
    shown.read.review?.review_digest !== fresh.review?.review_digest
  )
    return { ...shown, mismatch: fresh };
  return shown;
}

/** A retry keeps the comparison on screen. An edit invalidates the old plan. */
export function reviewStatus(shown: Snapshot | null, failed: boolean) {
  const edited = shown?.reviewing && !shown.mismatch && !shown.answer;
  return {
    reviewing: !!shown?.reviewing && !failed,
    current: edited ? undefined : shown?.read,
  };
}

/** "Arbeitnow, all of Germany" or "Personio, Munich and all of Germany". */
export function scopeLine(
  scope: Schemas["ConfirmedScope"] | Choice,
  labels: Record<string, string>,
  items: Directory["items"],
) {
  if (!scope.kinds.length) return "nothing";
  const kinds = scope.kinds.map((kind) => labels[kind] ?? capital(kind));
  const where = scope.circles?.length
    ? plural(scope.circles.length, "chosen city", "chosen cities")
    : listed(
        Object.entries(places(scope)).flatMap(([code, cities]) => {
          const all = `all of ${countryName(code)}`;
          if (!cities)
            return code === items[0]?.country ? all : countryName(code);
          if (!cities.length) return `only those for ${all}`;
          return code === items[0]?.country ? [...cities, all] : cities;
        }),
      );
  const excludedKeys = new Set(scope.excluded_keys);
  const excluded = items.filter(
    (item) =>
      scope.kinds.includes(item.kind) &&
      excludedKeys.has(item.key) &&
      covered(item, scope).length,
  ).length;
  const line = `${listed(kinds)}, ${where}`;
  return excluded
    ? `${line}, without ${plural(excluded, "source")} you took off`
    : line;
}

/** Whether confirming queues a check of this source. */
export const begins = ({ effect }: Pick<Reviewed, "effect">) =>
  effect === "start" || effect === "change";

/** What confirming does to one source; `live` is where a running one stands. */
export function effectLine(
  {
    status,
    effect,
    manual_sources,
  }: Pick<Reviewed, "status" | "effect" | "manual_sources">,
  live = "Stays on",
) {
  const own = manual_sources.some(({ enabled }) => enabled)
    ? "You follow it with a source of your own"
    : manual_sources.length
      ? "Your own source for it is paused"
      : "";
  if (effect === "start") return "Starts when you confirm";
  if (effect === "change")
    return "Reads other jobs than before once you confirm";
  if (effect === "stop")
    return ["Stops when you confirm", own].filter(Boolean).join(". ");
  if (status === "excluded") return own ? `Off here. ${own}` : "Off";
  return own || live;
}

/** What confirming the review will do, one sentence per kind of effect. */
export function reviewLines(
  { items, stopping }: Review,
  /** The name of a directory source, by key. */
  name: (key: string) => string,
  /** The names of the person's own sources, by id, as far as they are loaded. */
  own: Map<string, string>,
  held = false,
) {
  const count = (effect: Reviewed["effect"]) =>
    items.filter((item) => item.effect === effect).length;
  const lines = [];
  const starting = count("start");
  const changing = count("change");
  const stops = [
    ...items
      .filter((item) => item.effect === "stop")
      .map((item) => item.watch?.name ?? name(item.key)),
    ...stopping.map((watch) => watch.name),
  ];
  if (starting)
    lines.push(
      held
        ? `${plural(starting, "source")} to save.`
        : starting === 1
          ? "1 source starts when you confirm."
          : `${plural(starting, "source")} start when you confirm.`,
    );
  if (changing)
    lines.push(
      held
        ? `${plural(changing, "source")} to change.`
        : changing === 1
          ? "1 source reads other jobs than before. Chai looks there again."
          : `${plural(changing, "source")} read other jobs than before. Chai looks there again.`,
    );
  if (stops.length)
    lines.push(
      `${listed(stops)} ${stops.length === 1 ? "stops" : "stop"}. The jobs you already have stay.`,
    );
  if (!lines.length) lines.push("Nothing starts and nothing stops.");
  for (const { key, status, manual_sources } of items) {
    if (!manual_sources.length) continue;
    const names = listed(
      manual_sources.map(({ id, enabled }) => {
        const label = own.has(id) ? `“${own.get(id)}”` : "a source you added";
        return enabled ? label : `${label} (paused)`;
      }),
    );
    lines.push(
      status === "excluded"
        ? `${name(key)} is off on this list only. You follow it with ${names}, which stays as it is.`
        : `You already follow ${name(key)} with ${names}, so chai does not add it twice.`,
    );
  }
  return lines;
}

/** What differs between the review on screen and a newer one. */
export function reviewChanges(
  before: Review,
  after: Review,
  name: (key: string) => string,
) {
  const linesOf = ({ items, stopping }: Review) =>
    new Map([
      ...items.map(
        (item) => [item.key, [name(item.key), effectLine(item)]] as const,
      ),
      ...stopping.map(
        (watch) => [watch.id, [watch.name, "Stops when you confirm"]] as const,
      ),
    ]);
  const old = linesOf(before);
  const now = linesOf(after);
  const lines = unique([...now.keys(), ...old.keys()]).flatMap((key) => {
    const [label, line = "Not on the list"] = now.get(key) ?? [];
    const [oldLabel, oldLine = "Not on the list"] = old.get(key) ?? [];
    return line === oldLine
      ? []
      : [`${label ?? oldLabel}: ${line}. Before: ${oldLine}.`];
  });
  if (JSON.stringify(before.map_search) !== JSON.stringify(after.map_search))
    lines.unshift("The searches on the career-ops Map changed.");
  return lines.length
    ? lines
    : ["The same sources start and stop, but their details changed."];
}

/**
 * Where the checks of the confirmed sources stand: "1 being read now, 2
 * read, 5 new jobs". A source beyond the loaded list counts as not loaded.
 */
export function checksLine(sources: (SourceView | undefined)[]) {
  const words: Record<string, string> = {
    queued: "waiting for their first look",
    started: "waiting to go on",
    running: "being read now",
    succeeded: "read",
    partial: "partly read",
    failed: "did not work",
    cancelled: "stopped",
    unknown: "not loaded here",
  };
  const states = sources.map((source) => {
    if (!source) return "unknown";
    const run = source.last_run;
    if (
      run?.state === "succeeded" &&
      run.partial &&
      source.kind === "career_ops"
    )
      return "partial";
    return run?.state === "queued" && run.started_at ? "started" : run?.state;
  });
  const found = newJobs(sources);
  return [
    ...Object.entries(words)
      .map(([state, word]) => [states.filter((s) => s === state).length, word])
      .filter(([count]) => count)
      .map((part) => part.join(" ")),
    ...(found ? [plural(found, "new job")] : []),
  ].join(", ");
}

/** How many jobs the latest loaded checks of these sources added. */
const newJobs = (sources: (SourceView | undefined)[]) =>
  sources.reduce((sum, source) => {
    const counts = (source?.last_run?.counts ?? {}) as Record<string, unknown>;
    return sum + (Number(counts.created) || 0);
  }, 0);

/** Order the visible employers only. Keep the release order within each group. */
export function fieldFirst(
  entries: Directory["items"],
  roles: string,
  cities?: string[] | null,
) {
  const words = (text: string) =>
    text.toLowerCase().match(/[\p{L}\d]+/gu) ?? [];
  const ignore = new Set(
    "and for the in of und or to a developer engineer engineering programmer manager software senior junior lead staff".split(
      " ",
    ),
  );
  const wanted = new Set(words(roles).filter((word) => !ignore.has(word)));
  if (!wanted.size) return entries;
  const boards = [],
    local = [],
    other = [],
    rest = [];
  for (const entry of entries) {
    if (!entry.industries.length) {
      boards.push(entry);
      continue;
    }
    const fits = words(entry.industries.join(" ")).some(
      (word) =>
        wanted.has(word) ||
        (word.endsWith("s") && wanted.has(word.slice(0, -1))),
    );
    if (!fits) rest.push(entry);
    else if (namedCities(entry).some((city) => cities?.includes(city)))
      local.push(entry);
    else other.push(entry);
  }
  return [...boards, ...local, ...other, ...rest];
}
