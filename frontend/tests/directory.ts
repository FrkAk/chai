// Intercept directory requests with invented employers to exercise cities and
// multiple providers. The synthetic server serves only Arbeitnow.
import type { Schema } from "../src/api/client";
import type { Page } from "./fixtures";

type Entry = Schema<"DirectoryEntry">;
type Selection = Schema<"SourceSelection">;

const terms = (site: string, name: string): Schema<"SiteTerms"> => ({
  site,
  name,
  status: "ok",
  note: `${name} lists public jobs for reading.`,
  url: `https://example.org/${site}/terms`,
});
const entry = (
  key: string,
  name: string,
  kind: Entry["kind"],
  cities: string[],
  industries: string[],
  abroad = false,
): Entry => ({
  key,
  name,
  kind,
  cities,
  abroad,
  also: [],
  industries,
  config: { board: key },
  country: "DE",
  schedule: { kind: "interval", minutes: kind === "arbeitnow" ? 60 : 360 },
  reviewed_on: "2026-12-21",
  provenance: "Invented for the tests.",
  terms: terms(kind, kind[0].toUpperCase() + kind.slice(1)),
  limitations:
    kind === "arbeitnow"
      ? "Only the newest two pages are checked. Older jobs can be missed."
      : "Only the jobs this employer publishes itself.",
});

export const ENTRIES = [
  entry("example-board", "Example Board Germany", "arbeitnow", [], []),
  entry(
    "klinikum-example",
    "Klinikum Example",
    "personio",
    ["Munich"],
    ["Health care"],
    true,
  ),
  entry(
    "example-bakeries",
    "Example Bakeries",
    "greenhouse",
    ["Leipzig"],
    ["Food production"],
  ),
];

/** The next release includes a new provider with one employer in Munich. */
export const WITH_AVATURE = [
  ...ENTRIES,
  entry("example-grid", "Example Grid", "avature", ["Munich"], ["Energy"]),
];

/** A second new employer in a different field. */
export const PHENOM = entry(
  "example-works",
  "Example Works",
  "phenom",
  ["Munich"],
  ["Manufacturing"],
  true,
);

/** One board hires in both Munich and Amsterdam. */
export const ABROAD = [
  ENTRIES[0],
  { ...ENTRIES[1], other_countries: { NL: ["Amsterdam"] } },
  ENTRIES[2],
  {
    ...entry(
      "example-harbor",
      "Example Harbor",
      "greenhouse",
      ["Amsterdam"],
      ["Shipping"],
      true,
    ),
    country: "NL",
  },
  {
    ...entry(
      "example-studio",
      "Example Studio",
      "ashby",
      ["İstanbul"],
      ["Games"],
      true,
    ),
    country: "TR",
  },
  {
    ...entry("example-labs", "Example Labs", "lever", ["Ankara"], ["Robotics"]),
    country: "TR",
  },
  {
    ...entry(
      "example-press",
      "Example Press",
      "ashby",
      ["Dublin"],
      ["Publishing"],
    ),
    country: "IE",
  },
];

/** Ten cities, Munich with the most employers. The one in Kiel also hires in Munich. */
const IN = [
  ["Munich"],
  ["Berlin"],
  ["Munich"],
  ...[
    "Leipzig",
    "Kassel",
    "Ulm",
    "Bremen",
    "Dresden",
    "Cologne",
    "Hamburg",
  ].map((city) => [city]),
  ["Kiel", "Munich"],
];

/** A release of 40 sources. The first employer also has jobs in other countries. */
export const MANY = [
  entry(
    "example-employer-1",
    "Example Employer 1",
    "greenhouse",
    [],
    ["Health care"],
    true,
  ),
  ENTRIES[0],
  ...Array.from({ length: 38 }, (_, index) =>
    entry(
      `example-employer-${index + 2}`,
      `Example Employer ${index + 2}`,
      index % 2 ? "personio" : "greenhouse",
      IN[index % IN.length],
      [["Health care"], ["Food production"], ["Logistics"]][index % 3],
    ),
  ),
];

/** Unclear terms for two providers, with their employers beyond the first page. */
export const WITH_TERMS = [
  ...MANY,
  ...(["workable", "workable", "softgarden"] as const).map((kind, index) => {
    const name = kind === "workable" ? "Workable" : "Softgarden";
    return {
      ...entry(
        `terms-${index}`,
        `Example Terms ${index}`,
        kind,
        [kind === "workable" ? "Berlin" : "Amsterdam"],
        [],
      ),
      country: kind === "workable" ? "DE" : "NL",
      terms: {
        ...terms(kind, name),
        status: "unverified" as const,
        note: `${name} has not said whether automatic checks are allowed.`,
      },
    };
  }),
];
/** The two sites beside an employer, with the exact words approved by the owner. */
export function withMap() {
  const plan: Schema<"MapSearch"> = {
    destination: "https://mcp.career-ops.org/mcp",
    days: 14,
    searches: ["Backend engineer Munich", "Backend-Entwickler München"].map(
      (query) => ({ query, candidate_country: "DE" }),
    ),
  };
  return {
    entries: [
      {
        ...ENTRIES[0],
        name: "Arbeitnow Germany",
        limitations: "Newest two pages.",
      },
      {
        ...entry("career-ops", "career-ops Map", "career_ops", [], [], true),
        config: { ...plan, searches: [] },
        schedule: { kind: "interval" as const, minutes: 1440 },
        limitations: "Sends your search words and city to mcp.career-ops.org.",
      },
      {
        ...entry(
          "works",
          "Example Works",
          "ashby",
          ["Munich"],
          ["Software for factories"],
        ),
        schedule: { kind: "interval" as const, minutes: 30 },
        limitations: "",
      },
    ],
    yours: ["Munich"],
    plan,
  };
}

/** Serve the entries as the directory; returns the confirmations it received. */
export async function fakeDirectory(
  page: Page,
  {
    stopping = false,
    entries = ENTRIES,
    uncovered = {} as Record<string, string[]>,
    /** A choice that was saved but not confirmed. */
    saved = null as Selection | null,
    /** The cities of What I look for. */
    yours = null as string[] | null,
    /** How many sources the release added to what is confirmed. */
    waiting = 0,
    plan = undefined as Schema<"MapSearch"> | undefined,
    mapAdded = false,
    avatureAdded = false,
    phenomAdded = false,
  } = {},
) {
  const confirmed: Schema<"SelectionConfirm">[] = [];
  const state: Schema<"ConfirmedSelection"> = {
    version: 0,
    generation: 0,
    directory_revision: 7,
    selection: saved,
    confirmed: null,
    confirmation_version: 0,
    yours,
    waiting,
  };
  const running = new Set<string>();
  if ((mapAdded || avatureAdded || phenomAdded) && saved) {
    state.confirmed = {
      ...saved,
      revision: 6,
      selection_version: 1,
      kinds: saved.kinds as Entry["kind"][],
      map_added: mapAdded,
      avature_added: avatureAdded,
      phenom_added: phenomAdded,
    };
    state.version = state.confirmation_version = 1;
    state.waiting = [mapAdded, avatureAdded, phenomAdded].filter(
      Boolean,
    ).length;
    for (const item of entries)
      if (saved.kinds.includes(item.kind)) running.add(item.key);
  }
  if (plan) {
    await page.route(
      (url) => url.pathname === "/api/v1/sources",
      async (route) => {
        const items = entries
          .filter((item) => running.has(item.key))
          .map((item) => ({
            ...item,
            id: `managed_${item.key}`,
            version: 1,
            managed: true,
            enabled: true,
            automatic_collection: true,
            url: "",
            last_run: {
              state: "succeeded",
              counts: { created: 1 },
              finished_at: new Date().toISOString(),
            },
          }));
        await route.fulfill({ json: { items, total: items.length } });
      },
    );
  }
  const searches = (selection: Selection) =>
    selection.kinds.includes("career_ops") &&
    !selection.excluded_keys.includes("career-ops")
      ? plan
      : undefined;
  const review = (selection: Selection): Schema<"SelectionReview"> => ({
    version: state.version,
    generation: state.generation,
    directory_revision: state.directory_revision,
    selection,
    map_search: searches(selection),
    items: entries
      .filter(
        (item) =>
          selection.kinds.includes(item.kind) &&
          Object.entries({
            [item.country]: item.cities,
            ...item.other_countries,
          }).some(([code, names]) => {
            const wanted =
              code === selection.country
                ? selection.cities
                : selection.other_countries?.[code];
            return (
              wanted !== undefined &&
              (!wanted ||
                !names.length ||
                names.some((city) => wanted.includes(city)))
            );
          }),
      )
      .map((item) => {
        const excluded = selection.excluded_keys.includes(item.key);
        const on = running.has(item.key);
        const wanted =
          !excluded && (item.kind !== "career_ops" || !!plan?.searches.length);
        const sendsCities = item.kind === "avature" || item.kind === "phenom";
        const citySearches = (choice?: Selection | null) =>
          item.cities.filter((city) => choice?.cities?.includes(city) ?? true);
        const changed =
          (item.kind === "career_ops" &&
            JSON.stringify(state.confirmed?.map_search) !==
              JSON.stringify(plan)) ||
          (sendsCities &&
            citySearches(state.confirmed).join() !==
              citySearches(selection).join());
        return {
          key: item.key,
          status: excluded ? "excluded" : "proposed",
          manual_sources: [],
          city_searches:
            sendsCities && wanted && (!on || changed)
              ? citySearches(selection)
              : undefined,
          effect:
            wanted !== on
              ? on
                ? "stop"
                : "start"
              : on && changed
                ? "change"
                : "none",
          watch: on
            ? { id: `managed_${item.key}`, name: item.name, enabled: true }
            : null,
        };
      }),
    stopping:
      stopping && !state.version
        ? [{ id: "managed_depot", name: "Example Depot", enabled: true }]
        : [],
    expected_confirmation_version: state.confirmation_version,
    review_digest: JSON.stringify(
      plan
        ? [state.version, selection, searches(selection)]
        : [state.version, selection],
    ),
  });
  await page.route("**/api/v1/sources/directory", (route) =>
    route.fulfill({
      json: { revision: state.directory_revision, items: entries, uncovered },
    }),
  );
  await page.route("**/api/v1/sources/directory/*", (route, request) => {
    if (request.method() === "GET") return route.fulfill({ json: state });
    const body = request.postDataJSON() as Schema<"SelectionConfirm">;
    if (request.url().endsWith("/review"))
      return route.fulfill({ json: review(body.selection) });
    confirmed.push(body);
    running.clear();
    for (const item of review(body.selection).items)
      if (
        item.status === "proposed" &&
        (item.key !== "career-ops" || body.map_search?.searches.length)
      )
        running.add(item.key);
    state.version += 1;
    state.confirmation_version += 1;
    state.waiting = 0;
    state.selection = body.selection;
    state.confirmed = {
      revision: state.directory_revision,
      selection_version: state.version,
      kinds: body.selection.kinds as Entry["kind"][],
      cities: body.selection.cities,
      country: body.selection.country,
      other_countries: body.selection.other_countries,
      excluded_keys: body.selection.excluded_keys,
      map_search: body.map_search,
    };
    return route.fulfill({ json: state });
  });
  return confirmed;
}

/** Answer the automation read as after a restored backup. */
export const inRecovery = (page: Page) =>
  page.route("**/api/v1/automation", (route) =>
    route.fulfill({
      json: {
        paused: false,
        recovery: {
          cause: "restore",
          detected_at: "2026-12-21T08:00:00+00:00",
          generation: 1,
          sources: [],
        },
      },
    }),
  );
