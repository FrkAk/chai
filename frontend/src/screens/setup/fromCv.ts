// What the first steps take from your profile for the questions about the person: its
// languages, past jobs and the town of a home are offered and never filled in.
// No React: tested directly (tests/setup.test.mjs).
import { countryCode } from "../../ui/countries.ts";
import { languageCode, languageName } from "../../ui/languages.ts";
import { periodOf } from "../profile/display.ts";
import { byPosition, recency, type Dates } from "../profile/model.ts";
import { QUESTIONS, type About, type Question } from "./model.ts";

export interface FromCv {
  /** Those its language entries name, with their words. chai judges no level. */
  languages: { code: string; says: string }[];
  /** The words of the language entries in which chai knows no name. */
  unread: string[];
  /** Past jobs, the newest first. */
  jobs: { title: string; dates: string }[];
  /** The town the person lives in, or "" where chai cannot tell it apart. */
  town: string;
}
interface Entry {
  kind: string;
  employment?: string | null;
  title: string;
  visibility: string;
  position: number;
  dates?: Partial<Dates> | null;
  organization?: string;
  narrative?: string | null;
  skills?: string[];
}

/** The most past jobs that are offered. */
const JOBS = 5;

/** A part of an address that is no town. */
const NO_TOWN =
  /\d|stra(ss|ß)e|str\.|(weg|allee|gasse|platz)$|\b(street|road|avenue|lane|square|remote)\b|c\/o/i;

/**
 * The town of an address: what stands behind the postal code, or what stands
 * alone or only before a country. Else nothing is offered, for it could be a
 * street or a part of the town.
 */
function townOf(address: string) {
  const parts = address
    .replace(/\(.*?\)/g, " ")
    .split(/[,;|·•\n]/)
    .map((part) => part.trim())
    .filter(Boolean);
  const coded = parts
    .map((part) => /^(?:[a-z]{1,2}-)?\d{4,5}\s+(\D+)$/i.exec(part)?.[1].trim())
    .find(Boolean);
  if (coded) return coded;
  const [town = "", country] = parts;
  const sure = country
    ? parts.length === 2 && !!countryCode(country)
    : !countryCode(town);
  return sure && !NO_TOWN.test(town) ? town : "";
}

/** What Profile has for the first steps, or null without anything to go by. */
export function fromCv(entries: Entry[], address: string): FromCv | null {
  const open = byPosition(entries).filter(
    ({ visibility }) => visibility === "visible",
  );
  if (!open.length) return null;
  const jobs = open
    .filter(
      ({ kind, title, employment }) =>
        kind === "experience" && employment !== "volunteer" && title.trim(),
    )
    .map(({ title, dates }) => ({
      title: title.trim().replace(/\s+/g, " "),
      dates: periodOf(dates),
      when: recency(dates),
    }))
    .sort(
      ({ when: one }, { when: other }) =>
        Number(one < other) - Number(one > other),
    );
  /** What the entries say that name a language, by its code. */
  const languages = new Map<string, Set<string>>();
  const unread = new Set<string>();
  for (const { kind, title, organization, narrative, skills = [] } of open) {
    if (kind !== "language") continue;
    const says = [title, organization, narrative, ...skills].flatMap(
      (one) => one?.trim() || [],
    );
    const words = says.join(" ").match(/[\p{L}\p{M}\d]{3,}/gu) ?? [];
    const named = words.flatMap((word) => languageCode(word) ?? []);
    for (const code of named)
      languages.set(code, new Set([...(languages.get(code) ?? []), ...says]));
    if (!named.length && says.length) unread.add(says.join(", "));
  }
  return {
    languages: [...languages].map(([code, says]) => ({
      code,
      says: [...says].filter((one) => one !== languageName(code)).join(", "),
    })),
    unread: [...unread],
    jobs: jobs
      .filter(
        ({ title }, at) =>
          jobs.findIndex((one) => plain(one.title) === plain(title)) === at,
      )
      .slice(0, JOBS)
      .map(({ title, dates }) => ({ title, dates })),
    town: townOf(address),
  };
}

/** A title without what makes no difference between two. */
const plain = (title: string) => title.toLowerCase();

/**
 * The question an address names, or else the first without an answer. With a profile
 * the languages stand beside the name, to look over both at once.
 */
export function questionOf(
  value: string | null,
  about: About,
  withCv = false,
): Question {
  const open = (one: Question) => !about[one].length;
  if (withCv && (value === "languages" || (!value && open("languages"))))
    return "name";
  return (
    QUESTIONS.find((one) => one === value) ?? QUESTIONS.find(open) ?? "name"
  );
}
