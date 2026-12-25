import type { Schema } from "../../api/client.ts";
import type { Entry, Profile } from "./data.ts";
import type { Dates, Kind } from "./model.ts";
import { KIND_WORDS, ME_WORDS, periodOf, type Me } from "./display.ts";

/** One line of an entry; without the tick it is left out. */
interface FoundLine {
  questions?: Schema<"ImportQuestion">[];
  source?: Record<string, string>;
  warning?: string;
  text: string;
  take: boolean;
}

/** An entry as it was found. */
export interface FoundEntry {
  questions?: Schema<"ImportQuestion">[];
  take: boolean;
  kind: Kind;
  reading?: boolean;
  employment?: Schema<"CVEntry">["employment"];
  title: string;
  organization: string;
  place: string;
  dates: Dates | null;
  narrative: string;
  skills: string[];
  /** All AI suggestions, with the original lines for names that changed. */
  skillOptions?: Record<string, string>;
  lines: FoundLine[];
  /** What to look at, as questions. */
  asks: string[];
  /** The lines of the old CV it comes from. */
  source: string[];
}

/** What was found about the person. */
interface FoundMe {
  take: boolean;
  values: Partial<Me>;
  asks: string[];
  source: string[];
}

export interface Found {
  looks?: { text: string; take: boolean; source: string[] }[];
  me: FoundMe | null;
  entries: FoundEntry[];
  /** Lines that went nowhere. */
  unused: string[];
}

/** An entry with nothing in it. */
const blank = (kind: Kind): FoundEntry => ({
  take: true,
  kind,
  title: "",
  organization: "",
  place: "",
  dates: null,
  narrative: "",
  skills: [],
  lines: [],
  asks: [],
  source: [],
});

/** The lines with a tick. */
const ticked = (lines: string[] = []) =>
  lines.map((text) => ({ text, take: true }));

/** What a mark of the reader asks the person to look at. */
function askOf(mark: string, { organization }: FoundEntry) {
  switch (mark) {
    case "missing_lines":
      return "a line is missing from the copy you shared.";
    case "same_title_employer":
      return `is ${organization} the employer?`;
    case "invalid_dates":
      return "the dates could not be read.";
    case "invalid_title":
      return "what is it called?";
    case "invalid_organization":
      return "where was it?";
    case "invalid_skills":
      return "Chai left out a skill.";
    case "uncertain":
      return organization
        ? `does all of this belong to ${organization}?`
        : "does all of this belong together?";
    default:
      return "a part of it could not be read.";
  }
}

/**
 * One entry of its own for all skills, in the place of the first: a CV names
 * them in several lines.
 */
function joinSkills(entries: FoundEntry[]) {
  const all = entries.filter(({ kind }) => kind === "skill");
  if (!all.length) return entries;
  const names = new Map<string, [string, string]>();
  for (const { skills, skillOptions } of all)
    for (const name of skills)
      if (name && !names.has(name.toLowerCase()))
        names.set(name.toLowerCase(), [name, skillOptions?.[name] ?? ""]);
  const options = Object.fromEntries(names.values());
  const asks = [...new Set(all.flatMap((entry) => entry.asks))];
  const one: FoundEntry = {
    ...blank("skill"),
    reading: all[0].reading,
    take: !asks.length,
    title: "Skills",
    skills: [...names.values()].map(([name]) => name),
    skillOptions: options,
    narrative: all
      .map((entry) => entry.narrative)
      .filter(Boolean)
      .join("\n"),
    lines: all.flatMap((entry) => entry.lines),
    asks,
    source: [...new Set(all.flatMap((entry) => entry.source))],
  };
  const [first] = all;
  return entries.flatMap((entry) =>
    entry === first ? [one] : entry.kind === "skill" ? [] : [entry],
  );
}

/** Kept in import drafts, including entries the person chose to add anyway. */
const TWICE = "this may be in your profile already.";

/** Ask before something is brought in twice. Skills are the same only with
 * the same names. */
export function notTwice(entries: FoundEntry[], known: Entry[]) {
  const name = (
    one: Pick<Entry, "kind" | "title" | "organization" | "skills">,
  ) =>
    [one.title, one.organization, ...(one.kind === "skill" ? one.skills : [])]
      .map((words) => words.trim().toLowerCase())
      .join("\n");
  const there = new Set(known.map(name));
  return entries.map((entry) =>
    there.has(name(entry)) && !entry.asks.includes(TWICE)
      ? { ...entry, take: false, asks: [...entry.asks, TWICE] }
      : entry,
  );
}

/** Keep each proposed fact together with the original lines behind it. */
export function foundByAi(
  {
    profile,
    entries,
    lines,
    unused,
    questions = [],
    looks_for = [],
  }: Schema<"Preview">,
  known: Entry[],
): Found {
  /** The lines an answer names, as they stand in the old CV. */
  const source = (numbers: number[]) =>
    [...numbers]
      .sort((a, b) => a - b)
      .map((number) => lines[number])
      .filter(Boolean);
  // Joining lists replaces their titles. Keep the whole line in place of any unused fragment.
  const left = { ...unused };
  const rows = entries.filter(({ values, lines: cited, marks }) => {
    if (values.kind !== "skill" || values.skills?.length) return true;
    for (const number of cited) left[number] = lines[number];
    // Keep the reason for a rejected suggestion beside the list.
    return marks.length > 0;
  });
  const about = new Map<string, Schema<"ImportQuestion">[]>();
  questions.forEach(({ about: id, question, why }, order) => {
    const list = about.get(id) ?? [];
    list.push({ order, question, why });
    about.set(id, list);
  });
  const { values } = profile;
  const me = values as Partial<Me>;
  const marks = profile.marks.map((mark) => mark.replace("invalid_", ""));
  return {
    looks: looks_for.map(({ text, lines }) => ({
      text,
      take: false,
      source: source(lines),
    })),
    me: Object.keys(me).length
      ? {
          take: !marks.length,
          values: me,
          asks: marks.map((key) =>
            key in ME_WORDS
              ? `“${ME_WORDS[key as keyof Me]}” could not be read.`
              : "a part of it could not be read.",
          ),
          source: source(profile.lines),
        }
      : null,
    entries: notTwice(
      joinSkills(
        rows.map(({ values, lines: cited, marks }) => {
          const citations = new Map(Object.entries(values.skill_lines ?? {}));
          const skills = values.skills ?? [];
          const citedByFacts = new Set(
            values.facts?.flatMap((fact) => fact.lines),
          );
          const entry: FoundEntry = {
            ...blank(values.kind),
            title: values.title ?? "",
            organization: values.organization ?? "",
            place: values.location ?? "",
            dates: (values.dates as Dates | undefined) ?? null,
            reading: true,
            questions: values.id ? about.get(values.id) : undefined,
            employment: values.employment,
            skills,
            skillOptions: Object.fromEntries(
              skills.map((name) => [
                name,
                source(citations.get(name) ?? []).join(" "),
              ]),
            ),
            lines: (values.facts ?? []).map(
              ({ id, text, lines: ids, missing }) => ({
                questions: about.get(id),
                text,
                take: true,
                source: Object.fromEntries(ids.map((n) => [n, lines[n]])),
                warning:
                  missing && ids.length > 0
                    ? "A line is missing from the copy you shared."
                    : undefined,
              }),
            ),
            source: source(cited.filter((n) => !citedByFacts.has(n))),
          };
          const asks = [...new Set(marks.map((mark) => askOf(mark, entry)))];
          if (values.unsure) asks.push(values.unsure);
          return {
            ...entry,
            asks,
            take:
              !!entry.title &&
              !values.unsure &&
              marks.every((mark) => mark === "invalid_skills"),
          };
        }),
      ),
      known,
    ),
    unused: Object.values(left).filter(Boolean),
  };
}

/** The lines that went nowhere, as an entry of their own. */
export const fromUnused = (lines: string[]): FoundEntry => {
  const [first] = lines;
  const alone = lines.length === 1 && first.length <= 300;
  return {
    ...blank("other"),
    title: alone ? first : "From my old CV",
    lines: alone ? [] : ticked(lines),
    source: lines,
  };
};

/** When it was: "2018 to 2021, months unknown", or that nothing is known. */
function whenOf(dates: Dates | null) {
  if (!dates) return "No dates";
  const months = [dates.start, dates.end].some((day) => day?.includes("-"));
  const unknown = dates.end ? "months unknown" : "month unknown";
  return months ? periodOf(dates) : `${periodOf(dates)}, ${unknown}`;
}

/** What stands below the name of a found entry. */
export function belowTitle({ kind, dates, place }: FoundEntry) {
  const dated = ["experience", "education", "project"].includes(kind);
  return [
    !["experience", "education"].includes(kind) && KIND_WORDS[kind].is,
    (dated || dates) && whenOf(dates),
    place,
  ]
    .filter(Boolean)
    .join(", ");
}

/** Only what is not in Profile yet; nothing there is replaced. */
export function newAboutMe(values: Partial<Me>, profile: Profile) {
  const keys = Object.keys(values) as (keyof Me)[];
  /** Whether the profile says something here already. */
  const filled = (key: keyof Me) =>
    key === "links"
      ? Boolean(profile.links?.length)
      : Boolean(profile[key]?.trim());
  return {
    values: Object.fromEntries(
      keys.filter((key) => !filled(key)).map((key) => [key, values[key]]),
    ) as Partial<Me>,
    /** What is there already and stays as it is. */
    kept: keys.filter((key) => filled(key) && values[key] !== profile[key]),
  };
}

/** The most lines an entry takes at once. */
export const LINES = 100;

/** An entry as the service stores it. */
export function toStore(entry: FoundEntry, position: number) {
  const selected = entry.lines.filter(({ take, text }) => take && text.trim());
  const questions = [
    ...(entry.questions ?? []),
    ...selected.flatMap(
      (line, highlight) =>
        line.questions?.map((q) => ({ ...q, highlight })) ?? [],
    ),
  ];
  const lines = selected.map(({ text }) => text.trim());
  return {
    ...(questions.length && { questions }),
    kind: entry.kind,
    title: entry.title.trim(),
    organization: entry.organization.trim(),
    narrative: entry.reading
      ? entry.narrative
      : [entry.narrative, ...lines.slice(LINES)].filter(Boolean).join("\n"),
    skills: entry.skills,
    dates: entry.dates && {
      ...entry.dates,
      current: Boolean(entry.dates.current),
    },
    metadata: {
      ...(entry.place && { location: entry.place }),
      ...(entry.employment && { employment_kind: entry.employment }),
    },
    ...(entry.reading && {
      cv_sources: selected.map((line) => line.source ?? {}),
    }),
    position,
    highlights: entry.reading ? lines : lines.slice(0, LINES),
  };
}
