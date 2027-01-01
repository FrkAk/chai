// The form of a source: what is typed, what is wrong with it, and what is
// sent. No React: tests/sources.test.mjs runs it directly.
import type { Schema } from "../../api/client";
import {
  countryIn,
  kindOf,
  list,
  shortUrl,
  SITES,
  text,
  type SourceKind,
  type SourceView,
} from "./model.ts";
import { cityDraft, cityName, type CityDraft } from "./city.ts";
import { capital } from "../../ui/format.ts";

/** Sites that search one country's site, and so need a country. */
const NATIONAL_SITES = ["indeed", "glassdoor"];

/** Comma-separated words as a list, without empty ones. */
export function terms(value: string) {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

/** "Posted within" choices, in hours. */
const POSTED_WITHIN: [number, string][] = [
  [24, "1 day"],
  [72, "3 days"],
  [168, "1 week"],
  [336, "2 weeks"],
  [720, "1 month"],
];

/**
 * The service of a careers page, read from its address, to show it before a
 * Test. The server detects it again on Test and Save (and may look inside a
 * page this does not recognize).
 */
export function detectBoard(
  url: string,
): { kind: string; board: string } | null {
  let parsed: URL;
  try {
    parsed = new URL(url.trim());
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  const parts = parsed.pathname.split("/").filter(Boolean);
  if (
    host === "www.google.com" &&
    /^\/about\/careers\/applications\/jobs(?:\/results)?\/?$/.test(
      parsed.pathname,
    )
  )
    return { kind: "google_careers", board: "Google" };
  const suffix = (end: string, kind: string) =>
    host.endsWith(end) ? { kind, board: host.slice(0, -end.length) } : null;
  if (/^(job-)?boards(-api)?\.greenhouse\.io$/.test(host))
    return {
      kind: "greenhouse",
      board:
        parsed.searchParams.get("for") ||
        (parts[0] === "v1" ? parts[2] : parts[0]) ||
        "",
    };
  if (/^(jobs|api)(\.eu)?\.lever\.co$/.test(host))
    return { kind: "lever", board: parts[0] === "v0" ? parts[2] : parts[0] };
  if (/^(jobs|api)\.ashbyhq\.com$/.test(host))
    return {
      kind: "ashby",
      board: host.startsWith("api") ? parts[2] : parts[0],
    };
  if (host === "apply.workable.com")
    return { kind: "workable", board: parts[0] };
  if (/^(jobs|careers)\.smartrecruiters\.com$/.test(host))
    return { kind: "smartrecruiters", board: parts[0] };
  if (host === "ats.rippling.com") return { kind: "rippling", board: parts[0] };
  if (host === "join.com" && parts[0] === "companies")
    return { kind: "joincom", board: parts[1] };
  if (/\.wd\d+\.myworkdayjobs\.com$/.test(host))
    return { kind: "workday", board: host.split(".")[0] };
  if (/\.fa(\.[a-z]{2,3}\d{0,2})?\.oraclecloud\.com$/.test(host))
    return { kind: "oracle", board: host.split(".")[0] };
  if (
    /^(?!(?:www|static|api|cdn)\.)[a-z0-9-]+\.dvinci(?:-hr\.com|-easy\.com|\.de)$/.test(
      host,
    )
  )
    return { kind: "dvinci", board: host.split(".")[0] };
  return (
    suffix(".recruitee.com", "recruitee") ??
    suffix(".softgarden.io", "softgarden") ??
    suffix(".career.softgarden.de", "softgarden") ??
    suffix(".jobs.personio.de", "personio") ??
    suffix(".teamtailor.com", "teamtailor") ??
    suffix(".breezy.hr", "breezy") ??
    suffix(".bamboohr.com", "bamboohr")
  );
}

export interface Draft {
  kind: SourceKind;
  name: string;
  query: string;
  location: string;
  country: string;
  sites: string[];
  hours: number;
  radius: number;
  include: string;
  exclude: string;
  companies: string;
  /** Place filters, absent until a choice or a company test supplies them. */
  places: string[] | { cities: CityDraft[] } | null;
  url: string;
  /** The version of the saved source that it changes. */
  version: number;
}

const commas = (value: unknown) => list(value).filter(Boolean).join(", ");

/** The form for a new source, or as `source` is saved. */
export function draftOf(source: SourceView | undefined, country = ""): Draft {
  const config = source?.config ?? {};
  const filters = source?.filters ?? {};
  return {
    kind: source ? kindOf(source) : "company",
    name: source?.name ?? "",
    query: text(config.query),
    location: text(config.location),
    country: source ? text(config.country) : country,
    sites: source ? list(config.providers) : ["linkedin", "indeed"],
    radius: Number(config.radius_km ?? 25),
    hours: Number(config.hours_old) || 72,
    include: commas(filters.titles),
    exclude: commas(filters.exclude_titles),
    companies: commas(filters.exclude_companies),
    places: source?.circles?.length
      ? { cities: source.circles.map(cityDraft) }
      : source
        ? list(filters.locations)
        : null,
    url: source?.url || text(config.url),
    version: source?.version ?? 0,
  };
}

/** Job titles in a person's own words: "Backend or data work" is two. */
export const titlesIn = (work: string): string[] =>
  work
    .split(/,|;|\n|\s(?:or|oder)\s/)
    .map((title) =>
      title.replace(/\s+(?:work|jobs?|roles?)\.?\s*$/i, "").trim(),
    )
    .filter(Boolean);

/** A new source that begins with what the person looks for: one title, for one search. */
export const wishedFor = (
  start: Draft,
  { work, place }: { work: string; place: string },
): Draft => ({
  ...start,
  query: titlesIn(work)[0] ?? "",
  location: place,
  country: countryIn(place) || start.country,
});

/** What each part of the form is called, to compare two versions of it. */
const PARTS: Partial<Record<keyof Draft, string>> = {
  query: "Words",
  location: "Place",
  country: "Country",
  sites: "Sites",
  hours: "Not older than",
  radius: "Radius for Arbeitsagentur",
  url: "Address",
  include: "Title words",
  exclude: "Skip titles with",
  companies: "Skip companies",
  places: "Places",
  name: "Name",
};

/** What `mine` says otherwise than `other`, part by part. */
export function differences(mine: Draft, other: Draft) {
  const said = (draft: Draft, part: keyof Draft) => {
    const value = draft[part] ?? "";
    if (typeof value === "object" && !Array.isArray(value))
      return (
        value.cities
          .map(({ text, km, picked }) =>
            picked ? cityName(picked) + " (" + km + " km)" : text,
          )
          .filter(Boolean)
          .join(", ") || "every place"
      );
    return (
      (Array.isArray(value) ? value.join(", ") : String(value)) ||
      (part === "places" ? "every place" : "nothing")
    );
  };
  return (Object.keys(PARTS) as (keyof Draft)[])
    .filter((part) => said(mine, part) !== said(other, part))
    .map((part) => ({
      mine: `${PARTS[part]}: ${said(mine, part)}`,
      other: `${PARTS[part]}: ${said(other, part)}`,
    }));
}

const isAddress = (value: string) => /^https?:\/\/\S+\.\S+/.test(value.trim());

/** What is wrong with a draft, by field; empty when it can be sent. */
export function problems(draft: Draft, board = "") {
  const found: Partial<Record<keyof Draft, string>> = {};
  if (draft.kind === "search") {
    if (!draft.query.trim()) found.query = "The words are missing.";
    const turkish = SITES.filter(
      ([id]) => ["eleman", "kariyer"].includes(id) && draft.sites.includes(id),
    );
    if (
      turkish.length > 0 &&
      (draft.country !== "türkiye" || !draft.location.trim())
    )
      found.sites = `Choose Türkiye and enter a city for ${turkish.map(([, label]) => label).join(" and ")}.`;
    if (!draft.sites.length) found.sites = "Choose at least one site.";
    if (
      draft.sites.some((site) => NATIONAL_SITES.includes(site)) &&
      !draft.country
    )
      found.country = "Choose a country.";
  } else if (draft.kind === "company" || draft.kind === "feed") {
    if (!draft.url.trim() ? !board : !isAddress(draft.url))
      found.url = draft.url.trim()
        ? "This address cannot be opened."
        : "The address is missing.";
  }
  return found;
}

/** How many places a source can keep. */
export const MOST_PLACES = 30;
/** How long the name of a place can be. */
export const PLACE_CHARS = 150;

/** The draft with a place that is typed and not added yet. */
export function withTyped(draft: Draft, word: string): Draft {
  const [name, places] = [word.trim(), draft.places ?? []];
  if (!Array.isArray(places)) return draft;
  const there = places.some((one) => one.toLowerCase() === name.toLowerCase());
  const fits = name.length <= PLACE_CHARS && places.length < MOST_PLACES;
  return name && !there && fits
    ? { ...draft, places: [...places, name] }
    : draft;
}

/** A picked city supplies the site's text and market until the person changes them. */
export function searchCity(city: CityDraft) {
  return {
    location: city.text,
    places: { cities: [city] },
    ...(city.picked && { country: countryIn(city.picked.country) }),
  };
}

/** Send only confirmed centres. Display names come back from the server. */
export function circlesOf(cities: CityDraft[]) {
  return cities.flatMap(({ picked, km }) =>
    picked ? [{ id: picked.id, km: Number(km) }] : [],
  );
}

/** What is sent for a draft. `from` is the source it changes or copies. */
export function bodyOf(draft: Draft, from?: SourceView, changes = false) {
  const kept = from?.config ?? {};
  const filters: Schema<"Filters"> = {
    ...(from?.filters ?? {}),
    titles: terms(draft.include),
    exclude_titles: terms(draft.exclude),
    exclude_companies: terms(draft.companies),
  };
  if (draft.places && (draft.kind === "company" || draft.kind === "search")) {
    if (!Array.isArray(draft.places)) {
      filters.circles = circlesOf(draft.places.cities);
      if (draft.kind === "company" || filters.circles.length)
        filters.locations = [];
    } else if (draft.kind === "company") {
      if (filters.circles) filters.circles = [];
      filters.locations = draft.places;
    }
  }
  const url = draft.url.trim();
  switch (draft.kind) {
    case "search": {
      const config: Record<string, unknown> = {
        ...kept,
        query: draft.query.trim(),
        location: draft.location.trim(),
        providers: draft.sites,
        hours_old: draft.hours,
        ...(draft.sites.includes("arbeitsagentur") && {
          radius_km:
            (changes ? undefined : filters.circles?.[0]?.km) ??
            draft.radius ??
            25,
        }),
      };
      if (draft.country) config.country = draft.country;
      else delete config.country;
      return { kind: "sites" as const, url: "", config, filters };
    }
    case "feed":
      return { kind: "rss" as const, url, config: { url }, filters };
    case "hn":
      return {
        kind: "hnhiring" as const,
        url: "",
        config:
          typeof kept.max_results === "number"
            ? { max_results: kept.max_results }
            : {},
        filters,
      };
    case "arbeitnow":
      return {
        kind: "arbeitnow" as const,
        url: "",
        config: {
          max_pages: kept.max_pages,
          visa_sponsorship: kept.visa_sponsorship,
        },
        filters,
      };
    default: {
      // The board of a source stays while its address does.
      const same = changes && url === (from!.url || text(kept.url));
      return {
        kind: (same ? from!.kind : "auto") as Schema<"SourceCreate">["kind"],
        url,
        config: same ? kept : {},
        filters,
      };
    }
  }
}

/**
 * Whether chai has to open the address before it can save the source: a feed,
 * or a careers page whose board has to be confirmed. While that fails,
 * saving fails too.
 */
export const opensFirst = ({
  kind,
  url,
}: Pick<ReturnType<typeof bodyOf>, "kind" | "url">) => {
  const found = detectBoard(url);
  return (
    kind === "rss" ||
    (kind === "auto" && (!found?.board || found.kind === "dvinci"))
  );
};

/** The name chai gives a source that the person did not name. */
export function nameOf(draft: Draft) {
  if (draft.name.trim()) return draft.name.trim();
  switch (draft.kind) {
    case "search":
      return [draft.query.trim(), draft.location.trim()]
        .filter(Boolean)
        .join(", ");
    case "hn":
      return "Who is hiring";
    case "arbeitnow":
      return "Arbeitnow";
    default:
      return (
        capital(detectBoard(draft.url)?.board ?? "") ||
        shortUrl(draft.url.trim()) ||
        "New source"
      );
  }
}

/** The choices of "Not older than", with the saved one when it is another. */
export const agesFor = (hours: number) =>
  POSTED_WITHIN.some(([known]) => known === hours)
    ? POSTED_WITHIN
    : ([...POSTED_WITHIN, [hours, `${hours} hours`]] as typeof POSTED_WITHIN);
