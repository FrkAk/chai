// The first steps: which there are, which question is next, and how the
// answers are kept in the profile and in What I look for. No React and no
// runtime imports: tested directly (tests/setup.test.mjs).

export const STEPS = [
  { id: "ai", label: "AI" },
  { id: "cv", label: "Your CV" },
  { id: "about", label: "You" },
  { id: "jobs", label: "Where to look" },
  { id: "done", label: "Review" },
] as const;
type StepId = (typeof STEPS)[number]["id"];

/** The step an address names; anything else is the one about the person. */
export const stepOf = (value: string | null): StepId =>
  STEPS.find((step) => step.id === value)?.id ?? "about";

/** The questions about the person, one at a time. */
export const QUESTIONS = ["name", "work", "place", "languages"] as const;
export type Question = (typeof QUESTIONS)[number];

export interface About {
  name: string;
  work: string;
  place: string;
  languages: string[];
}

interface Item {
  text?: unknown;
  scope?: unknown;
}
interface Section {
  section: string;
  version: number;
  items: Item[];
}
export interface Preferences {
  sections: Section[];
  settings: { version: number; spoken_languages: string[] };
}

/** How the kept sentence of a question begins; by it chai finds it again. */
export const BEGINS = { work: "Roles: ", place: "Where: " } as const;

export const sectionOf = ({ sections }: Preferences, name: string) =>
  sections.find((section) => section.section === name);
const textOf = ({ text }: Item) => String(text ?? "");

/** What chai knows already. */
export function aboutFrom(
  profile: { name?: string },
  preferences: Preferences,
): About {
  const items = sectionOf(preferences, "looking_for")?.items ?? [];
  /** The answer in the sentence that begins like this. */
  const find = (begins: string) =>
    items
      .map(textOf)
      .find((text) => text.startsWith(begins))
      ?.slice(begins.length) ?? "";
  return {
    name: (profile.name ?? "").trim(),
    work: find(BEGINS.work),
    place: find(BEGINS.place),
    languages: [...preferences.settings.spoken_languages],
  };
}

/** How many other sentences What I look for has. The first steps keep them. */
export const otherSentences = (preferences: Preferences) =>
  (sectionOf(preferences, "looking_for")?.items ?? [])
    .map(textOf)
    .filter(
      (text) =>
        !Object.values(BEGINS).some((begins) => text.startsWith(begins)),
    ).length;

const body = (section: Section, items: Item[]) => ({
  expected_version: section.version,
  items: items.map((item) => ({
    text: textOf(item),
    ...(item.scope ? { scope: item.scope as "all" | "cv" | "letter" } : {}),
  })),
});

/**
 * What I look for with this answer: its sentence replaced, added or taken
 * out, and every other one as it was. Null when nothing changes.
 */
export function answered(
  section: Section,
  question: keyof typeof BEGINS,
  text: string,
) {
  const begins = BEGINS[question];
  const { items } = section;
  const at = items.findIndex((item) => textOf(item).startsWith(begins));
  if (text ? textOf(items[at] ?? {}) === begins + text : at < 0) return null;
  const next = [...items];
  if (at < 0) next.push({ text: begins + text });
  else if (text) next[at] = { ...items[at], text: begins + text };
  else next.splice(at, 1);
  return body(section, next);
}

/** What the person rules out, with one more sentence. Null when it is there. */
export function alsoRuledOut(section: Section, sentence: string) {
  const text = sentence.trim();
  if (!text || section.items.some((item) => textOf(item) === text)) return null;
  return body(section, [...section.items, { text }]);
}
