// The searches a person looks over before chai adds them: what a typed title
// or a proposal becomes, what is there already, and what is sent. No React:
// tests/names.test.mjs runs it directly.
import type { Schema } from "../../api/client";
import { newKey } from "../../api/key.ts";
import type { components } from "../../api/schema";
import { capital, plural } from "../../ui/format.ts";
import {
  CHOICE_CHANGED,
  CODEX_WARNING,
  NO_MODEL,
  DETAILS,
  PROGRAMS,
  type Failure,
} from "../ai/programs.ts";
import {
  aboutFrom,
  answered,
  BEGINS,
  sectionOf,
  type Preferences,
} from "../setup/model.ts";
import {
  countryIn,
  kindOf,
  marketName,
  siteName,
  text,
  together,
  type SourceView,
} from "./model.ts";
import { titlesIn } from "./form.ts";

export type SearchCity = Schema<"SearchCity">;
export type Proposal = components["schemas"]["SearchProposal"];
type Proposed = components["schemas"]["ProposedSearch"];

/** One search on the page, as the person sees and changes it. */
export interface Row {
  /** Sent along, so that the same search is never added twice. */
  key: string;
  query: string;
  /** Empty for the whole country. */
  place: string;
  city?: SearchCity;
  country: string;
  remote: boolean;
  because: string;
  take: boolean;
  /** What was sent with `key`, once it was. */
  sent: string;
  added: boolean;
  /** Why it was not added. */
  wrong: string;
}

/** A search the person typed, or one with nothing in it yet. */
export const rowOf = (row: Pick<Row, "country"> & Partial<Row>): Row => ({
  key: newKey(),
  query: "",
  place: "",
  remote: false,
  because: "",
  take: true,
  sent: "",
  added: false,
  wrong: "",
  ...row,
});

/** The proposed searches. What chai searches for already is not ticked. */
export const rowsOf = (searches: Proposed[]) =>
  searches.map(({ id, saved, query, place, country, remote, because }) =>
    rowOf({
      key: id,
      query,
      place,
      country,
      remote,
      because,
      take: !saved,
    }),
  );

const plain = (words: string) =>
  words.trim().replace(/\s+/g, " ").toLowerCase();

/** Whether a place says no more than its country. */
const isWhole = (place: string, country: string) =>
  [country, plain(marketName(country))].includes(plain(place));

/** The titles of a text, one per line and each once. */
export const linesOf = (titles: string) =>
  titles
    .split("\n")
    .map((title) => title.trim().replace(/\s+/g, " "))
    .filter(
      (title, at, all) =>
        title && all.findIndex((one) => plain(one) === plain(title)) === at,
    );

/** How many characters one sentence of What I look for can have. */
const SENTENCE = 2000;

/** The titles in a person's own words, to compare them. */
const wordsIn = (work: string) =>
  titlesIn(work.replace(/[.!?](?=\s|$)/g, ",")).map(plain);

/**
 * What I look for with these titles too, behind what its first sentence about
 * the work says already. Null when all of them stand there.
 */
export function withTitles(preferences: Preferences, titles: string[]) {
  const section = sectionOf(preferences, "looking_for");
  const { work } = aboutFrom({}, preferences);
  const there = (section?.items ?? [])
    .map(({ text }) => String(text))
    .filter((text) => text.startsWith(BEGINS.work))
    .flatMap((text) => wordsIn(text.slice(BEGINS.work.length)));
  const missing = linesOf(titles.join("\n")).filter(
    (title) => !wordsIn(title).every((words) => there.includes(words)),
  );
  if (!section || !missing.length) return null;
  const before = work.replace(/[\s,;]+$/, "");
  // A comma would put the title behind the "no" of "any office work, no sales".
  const between = /[.!?]$/.test(before) ? " " : "; ";
  const text = [before, missing.join("; ")].filter(Boolean).join(between);
  const sentence = BEGINS.work + text;
  return {
    count: missing.length,
    body: answered(section, "work", text)!,
    sentence,
    fits: sentence.length <= SENTENCE,
  };
}

/** What the person said they look for, as titles and one place to search. */
export function wishedNames({ work, place }: { work: string; place: string }) {
  const [first] = place.split(/\s*[,;]?\s+(?:or|oder)\s+|[;\n/]/);
  return {
    titles: titlesIn(work).map(capital).join("\n"),
    place: /^(remote|home ?office|from home|anywhere)\b/i.test(first.trim())
      ? ""
      : first.trim(),
    country: countryIn(place),
  };
}

/** The place without the name of its country behind it. */
const within = (place: string, country: string) => {
  const end = `, ${plain(marketName(country))}`;
  const short = plain(place);
  if (isWhole(place, country)) return "";
  return short.endsWith(end) ? short.slice(0, -end.length) : short;
};

/** A wish, proposal and saved search can name the same place differently. */
export function sameSearch(
  row: Row,
  other: Pick<Row, "query" | "country" | "remote" | "place" | "city">,
) {
  return (
    row.city?.id === other.city?.id &&
    row.city?.km === other.city?.km &&
    row.country === other.country &&
    row.remote === other.remote &&
    plain(row.query) === plain(other.query) &&
    within(row.place, row.country) === within(other.place, other.country)
  );
}

/** The source that searches for this already; one that is on comes first. */
export function sourceOf(row: Row, sources: SourceView[]) {
  const same = sources.filter(
    ({ kind, config, circles = [] }) =>
      kindOf({ kind }) === "search" &&
      circles.length <= 1 &&
      sameSearch(row, {
        query: text(config.query),
        country: text(config.country) || row.country,
        remote: config.is_remote === true,
        place: text(config.location),
        city: circles[0],
      }),
  );
  return same.find(({ enabled }) => enabled) ?? same[0];
}

/** What is sent to add a row, without its key. */
function itemOf(row: Row, sites: string[]) {
  const query = row.query.trim();
  const market = marketName(row.country);
  const place = row.place.trim();
  return {
    name: `${query}, ${row.remote ? `from home in ${place || market}` : place || market}`.slice(
      0,
      200,
    ),
    kind: "sites" as const,
    enabled: true,
    ...(row.city && {
      filters: { circles: [{ id: row.city.id, km: row.city.km }] },
    }),
    config: {
      ...(sites.includes("arbeitsagentur") &&
        row.city && { radius_km: row.city.km }),
      query,
      location: place || market,
      country: row.country,
      is_remote: row.remote,
      providers: sites,
    },
  } satisfies Schema<"SourceItem">;
}

/** A row that is about to be sent. Its key belongs to one content. */
export function sending(row: Row, sites: string[]) {
  const item = itemOf(row, sites);
  const sent = JSON.stringify(item);
  const key = row.sent && row.sent !== sent ? newKey() : row.key;
  return {
    row: { ...row, key, sent, wrong: "" },
    item: { ...item, idempotency_key: key },
  };
}

/** "3 searches on Indeed, looked at every 3 hours", which chai does by itself. */
export const promise = (count: number, sites: string[]) =>
  `${plural(count, "search", "searches")} on ${together(sites.map(siteName))}, looked at every 3 hours.`;

/** Why nothing was proposed, and what helps. */
export function whyNot({ code, reset, provider }: Proposal): Failure {
  const { name } = PROGRAMS[provider];
  switch (code) {
    case null:
      return { what: "You stopped it.", help: "" };
    case "codex_warning":
      return CODEX_WARNING;
    case "model_unavailable":
      return NO_MODEL;
    case "signed_out":
      return {
        what: `${name} is signed out.`,
        help: "Sign in, then ask again.",
      };
    case "account_changed":
      if (provider === "antigravity") return DETAILS.antigravity.changed;
      return {
        what: `${name} does not show the sign-in you allowed.`,
        help: "Look at the account, then ask again.",
      };
    case "login_check_failed":
      return {
        what: `Chai could not see whether ${name} is signed in.`,
        help: "Open it once yourself, then ask again.",
      };
    case "not_installed":
      return {
        what: `Chai did not find ${name}.`,
        help: "Install it on the computer chai runs on, then ask again.",
      };
    case "update_required":
      return {
        what: `This ${name} is too old for chai.`,
        help: "Update it, then ask again.",
      };
    case "pending_quota":
      return {
        what: "The limit of your plan is reached.",
        help: reset ? `Ask again at ${reset}.` : "Ask again later.",
      };
    case "timeout":
      return { what: `${name} did not answer within 5 minutes.`, help: "" };
    case "no_searches":
      return {
        what: `${name} proposed no searches.`,
        help: "Ask again, or type the titles yourself.",
      };
    case "unusable_answer":
      return {
        what: "Chai could not use the answer.",
        help: "Ask again, or type the titles yourself.",
      };
    case "changed":
      return {
        what: "What you look for or your profile changed before anything was sent.",
        help: "",
      };
    case "automation_paused":
      return {
        what: `Chai was paused while ${name} was working.`,
        help: "Let it go on, then ask again.",
      };
    case "restarted":
      return {
        what: `Chai was restarted while ${name} was working.`,
        help: "",
      };
    default:
      return {
        what: `${name} could not be started, or it did not finish.`,
        help: "",
      };
  }
}

/** Why a request for proposals cannot be sent now. */
export const HELD: Record<string, Failure> = {
  search_not_described: {
    what: "Chai does not know what you look for yet.",
    help: "Say it in a line or two, then ask.",
  },
  automation_paused: {
    what: "Chai is paused.",
    help: "Let it go on, then ask again.",
  },
  unavailable: {
    what: "Chai cannot ask an AI from here.",
    help: "You can type the titles yourself.",
  },
  changed: {
    what: "Your text changed.",
    help: "Read it again before you send it.",
  },
  choice_changed: CHOICE_CHANGED,
  busy: {
    what: "AI is already looking for names.",
    help: "Wait until it is done, then ask again.",
  },
};
