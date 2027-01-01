// One entry of the profile while it is changed: what it was when the sheet opened,
// what the person made of it, and how both go together with a change from
// another window. Pure (no React, no client): tests/profile-display.test.mjs.
import { newKey } from "../../api/key.ts";
import type { Clash } from "../../ui/Both.tsx";
import type { Entry, Highlight, Profile } from "./data.ts";
import {
  dateDraft,
  datesOf,
  type DateDraft,
  type Dates,
  type Fact,
  type Kind,
} from "./model.ts";
import { ME_WORDS, periodOf, type Me } from "./display.ts";

export const ME_DRAFT = "cv-me";

/** Where the draft of an entry, or of a new one of a kind, is kept. */
export const entryDraft = (entry: Entry | Kind) =>
  `cv-entry-${typeof entry === "string" ? `new-${entry}` : entry.id}`;

/** One line of an entry in the form. */
export interface Line {
  /** Its id, or the key under which a new line is created only once. */
  key: string;
  stored: boolean;
  position: number;
  text: string;
  checked: boolean;
  always: boolean;
  hidden: boolean;
}

/** What the form holds of an entry besides its lines. */
export interface About {
  kind: Kind;
  title: string;
  organization: string;
  separate: boolean;
  job_id: string | null;
  place: string;
  /** What the person says a job was, or nothing: then the title says it. */
  employment: NonNullable<Entry["employment"]> | "";
  /** The same for its level. */
  level: keyof typeof LEVELS;
  dates: DateDraft;
  narrative: string;
  skills: string[];
  checked: boolean;
  visibility: Fact["visibility"];
}

interface EntryForm {
  about: About;
  lines: Line[];
}

/** A form with what it started from, kept as a draft as it is. */
export interface EntryDraft {
  /** The stored entry, or null for one that is not stored yet. */
  id: string | null;
  /** The key under which a new entry is created only once. */
  key: string;
  /** What was sent under this key. Only the same again gets its answer. */
  sent: { about: About; position?: number } | null;
  /** The versions `was` was read with: the entry's and its lines'. */
  versions: Record<string, number>;
  was: EntryForm;
  now: EntryForm;
}

const lineOf = (line: Highlight): Line => ({
  key: line.id,
  stored: true,
  position: line.position,
  text: line.text ?? "",
  checked: line.approved,
  always: line.always_include,
  hidden: line.visibility === "hidden",
});

/** A new line. What a person types is their own word: it counts as checked. */
export const newLine = (): Line => ({
  key: newKey(),
  stored: false,
  position: -1,
  text: "",
  checked: true,
  always: false,
  hidden: false,
});

/** The form of a stored entry. */
export function draftOf(entry: Entry, lines: Highlight[]): EntryDraft {
  const place = entry.metadata?.location;
  const form: EntryForm = {
    about: {
      kind: entry.kind as Kind,
      title: entry.title,
      organization: entry.organization,
      separate: entry.separate ?? false,
      job_id: entry.job_id ?? null,
      place: typeof place === "string" ? place : "",
      employment: (entry.metadata?.employment_kind ??
        "") as About["employment"],
      level: (entry.metadata?.job_level ?? "") as About["level"],
      dates: dateDraft(entry.dates as Partial<Dates> | null),
      narrative: entry.narrative ?? "",
      skills: entry.skills,
      checked: entry.verified,
      visibility: entry.visibility,
    },
    lines: lines.map(lineOf),
  };
  return {
    id: entry.id,
    key: entry.id,
    sent: null,
    versions: Object.fromEntries(
      [entry, ...lines].map(({ id, version }) => [id, version]),
    ),
    was: form,
    now: form,
  };
}

/** The empty form of a new entry. */
export function newDraft(kind: Kind): EntryDraft {
  const about: About = {
    kind,
    title: "",
    organization: "",
    separate: false,
    job_id: null,
    place: "",
    employment: "",
    level: "",
    dates: dateDraft(null),
    narrative: "",
    skills: [],
    checked: true,
    visibility: "visible",
  };
  const was = { about: { ...about, checked: false }, lines: [] };
  return {
    id: null,
    key: newKey(),
    sent: null,
    versions: {},
    was,
    now: { about, lines: [] },
  };
}

/** Whether two values read the same. */
export const same = (a: unknown, b: unknown) =>
  JSON.stringify(typeof a === "string" ? a.trim() : a) ===
  JSON.stringify(typeof b === "string" ? b.trim() : b);

/** The fields of a form that differ from what they were. */
export const changed = <Fields extends object>(was: Fields, now: Fields) =>
  (Object.keys(now) as (keyof Fields)[]).filter(
    (key) => !same(was[key], now[key]),
  );

/** The lines that say something: an empty new one is nothing yet. */
export const written = (lines: Line[]) =>
  lines.filter((line) => line.text.trim());

/** The lines of `was` that were taken out, or emptied. */
export const takenOut = ({ was, now }: EntryDraft) => {
  const kept = new Set(written(now.lines).map((line) => line.key));
  return was.lines.filter((line) => !kept.has(line.key));
};

/** The keys of the lines of `was` in the order they have now. */
const orderOf = (lines: Line[], known: Line[]) => {
  const keys = new Set(known.map((line) => line.key));
  return lines.filter((line) => keys.has(line.key)).map((line) => line.key);
};

/** How many things the person changed and did not keep yet. */
export function changesOf(draft: EntryDraft) {
  const { was, now } = draft;
  const before = new Map(was.lines.map((line) => [line.key, line]));
  const lines = written(now.lines);
  const moved = !same(orderOf(lines, was.lines), orderOf(was.lines, lines));
  // A new entry is checked by being typed; that alone changes nothing.
  const about = changed(was.about, now.about).filter(
    (key) => draft.id || !["checked", "kind"].includes(key),
  );
  return (
    about.length +
    takenOut(draft).length +
    lines.filter((line) => {
      const old = before.get(line.key);
      return !old || changed(old, line).length;
    }).length +
    Number(moved)
  );
}

/**
 * The fields of a form on top of a newer record: what the person changed
 * stays, the rest is as it is there. `both` are the fields changed twice. The
 * fields of `said` count as changed here: the person spoke about their words.
 */
export function over<Fields extends object>(
  was: Fields,
  now: Fields,
  there: Fields,
  said: readonly (keyof Fields)[] = [],
) {
  const mine = changed(was, now);
  const both = [...new Set([...mine, ...said])].filter(
    (key) => !same(was[key], there[key]) && !same(now[key], there[key]),
  );
  const merged = { ...there };
  for (const key of [...mine, ...both]) merged[key] = now[key];
  return { merged, both };
}

/** What a yes to an entry confirms. */
export const CONTENT = [
  "kind",
  "job_id",
  "title",
  "organization",
  "place",
  "employment",
  "level",
  "dates",
  "narrative",
  "skills",
] as const satisfies (keyof About)[];

/**
 * Whether the person says only now that something is true. That holds for the
 * words they saw, and not for others that were written meanwhile.
 */
const saysTrue = (
  was: { checked: boolean },
  now: { checked: boolean },
  there: { checked: boolean },
) => now.checked && !was.checked && !there.checked;

/** A line that does not exist. */
const GONE = "It is taken out.";

/** What a field of an entry says, as one text. */
function sayAbout(about: About, key: keyof About) {
  if (key === "dates") {
    const read = datesOf(about.dates);
    return read.error === undefined
      ? periodOf(read.dates) || "No dates"
      : [about.dates.startYear, about.dates.endYear].filter(Boolean).join(", ");
  }
  if (key === "skills") return about.skills.join(", ");
  if (key === "separate") return about.separate ? "Separate" : "Together";
  if (key === "checked") return about.checked ? "Checked" : "Not checked";
  if (key === "visibility") return USES[about.visibility];
  if (key === "employment") return EMPLOYMENTS[about.employment];
  if (key === "level") return LEVELS[about.level];
  return about[key] || "Nothing";
}

/** Whether something may be used, in words. */
export const USES: Record<Fact["visibility"], string> = {
  visible: "Use it",
  ask: "Ask me first",
  hidden: "Never use it",
};

/** What a job was, in words. */
export const EMPLOYMENTS: Record<About["employment"], string> = {
  "": "As the title says",
  work: "Regular work",
  internship: "Internship",
  student_job: "Student job",
  volunteer: "Volunteering",
};

/** The level of a job, in words. */
export const LEVELS = {
  "": "As the title says",
  none: "No level",
  junior: "Junior",
  mid: "Mid-level",
  senior: "Senior",
  staff: "Staff",
  principal: "Principal",
  lead: "Lead",
  manager: "Manager",
};

/** What a line says, with what holds for it. */
const sayLine = (line: Line) =>
  [
    line.text.trim(),
    line.always && "Always in my CV.",
    line.hidden && "Hidden.",
    !line.checked && "Not checked.",
  ]
    .filter(Boolean)
    .join(" ");

/** The draft on top of the entry as it is stored now, and what clashes. */
export function rebase(
  draft: EntryDraft,
  there: EntryDraft,
): { draft: EntryDraft; clashes: Clash[] } {
  // Neither is stored, so nobody else can have changed it.
  if (!there.id) return { draft, clashes: [] };
  const about = over(
    draft.was.about,
    draft.now.about,
    there.now.about,
    saysTrue(draft.was.about, draft.now.about, there.now.about) ? CONTENT : [],
  );
  const clashes: Clash[] = about.both.map((key) => ({
    what: FIELD_WORDS[key],
    mine: sayAbout(draft.now.about, key),
    theirs: sayAbout(there.now.about, key),
  }));
  const before = new Map(draft.was.lines.map((line) => [line.key, line]));
  const stored = new Map(there.now.lines.map((line) => [line.key, line]));
  const mine = new Set(draft.now.lines.map((line) => line.key));
  const lines: Line[] = [];
  for (const line of draft.now.lines) {
    const was = before.get(line.key);
    const now = stored.get(line.key);
    if (was && now) {
      const both = over(
        was,
        line,
        now,
        saysTrue(was, line, now) ? ["text"] : [],
      );
      lines.push({ ...both.merged, position: now.position });
      if (both.both.some((key) => key !== "position"))
        clashes.push({
          what: "What you did",
          mine: sayLine(line),
          theirs: sayLine(now),
        });
    } else if (was) {
      // Taken out there. What was not touched here goes with it.
      if (!changed(was, line).length) continue;
      lines.push({ ...line, key: newKey(), stored: false, position: -1 });
      clashes.push({ what: "What you did", mine: sayLine(line), theirs: GONE });
    } else {
      // Its answer was lost, so it is stored already.
      const twin = there.now.lines.find(
        (other) =>
          !before.has(other.key) &&
          !mine.has(other.key) &&
          same(other.text, line.text),
      );
      if (twin) mine.add(twin.key);
      lines.push(
        twin
          ? {
              ...line,
              key: twin.key,
              stored: true,
              position: twin.position,
            }
          : line,
      );
    }
  }
  for (const line of there.now.lines) {
    if (mine.has(line.key)) continue;
    const was = before.get(line.key);
    if (!was) lines.push(line);
    else if (changed(was, line).some((key) => key !== "position"))
      clashes.push({
        what: "What you did",
        mine: GONE,
        theirs: sayLine(line),
      });
  }
  // Without a new order here, the order of the other window holds.
  const untouched = same(
    orderOf(draft.now.lines, draft.was.lines),
    orderOf(draft.was.lines, draft.now.lines),
  );
  if (untouched) {
    const place = new Map(there.now.lines.map((line, at) => [line.key, at]));
    lines.sort(
      (a, b) =>
        (place.get(a.key) ?? lines.length) - (place.get(b.key) ?? lines.length),
    );
  }
  return {
    draft: { ...there, now: { about: about.merged, lines } },
    clashes,
  };
}

/** What each field is called when it is spoken about. */
const FIELD_WORDS: Record<keyof About, string> = {
  kind: "Kind",
  title: "Name",
  organization: "Where",
  separate: "Titles at this employer",
  job_id: "Job for this project",
  place: "Place",
  employment: "What it was",
  level: "Level",
  dates: "Dates",
  narrative: "In short",
  skills: "Skills",
  checked: "Checked",
  visibility: "When a CV is made",
};

export interface MeDraft {
  version: number;
  was: Me;
  now: Me;
}

/** The form about the person. */
export function meOf(profile: Profile): MeDraft {
  const { name, headline, location, email, phone, summary } = profile;
  const links = (profile.links ?? []).map(({ label, url }) => ({
    label: String(label ?? ""),
    url: String(url ?? ""),
  }));
  const me = { name, headline, location, email, phone, summary, links };
  return { version: profile.version, was: me, now: me };
}

/** What a field about the person says, as one text. */
const sayMe = (me: Me, key: keyof Me) =>
  key === "links"
    ? me.links.map((link) => link.url).join(", ") || "Nothing"
    : me[key] || "Nothing";

/** The draft about the person on top of what is stored now. */
export function rebaseMe(draft: MeDraft, there: MeDraft) {
  const { merged, both } = over(draft.was, draft.now, there.now);
  const clashes: Clash[] = both.map((key) => ({
    what: ME_WORDS[key],
    mine: sayMe(draft.now, key),
    theirs: sayMe(there.now, key),
  }));
  return { draft: { ...there, now: merged }, clashes };
}

/** The positions the lines need for their order, changing as few as it can. */
export function placed(lines: Line[]) {
  let last = -1;
  return lines.map((line) => {
    last = line.position > last ? line.position : last + 1;
    return { ...line, position: last };
  });
}
