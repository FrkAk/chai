// Words and list operations of What I look for and How to write for me. No React.
import type { Scope, SectionName, Statement } from "../../query/preferences";

interface SectionInfo {
  name: SectionName;
  title: string;
  /** What the sentences are for, below the title. */
  note?: string;
  /** Two example sentences, shown while there are none. */
  examples: Statement[];
}

/** Every section, in the order in which a sentence can go to them. */
export const SECTIONS: SectionInfo[] = [
  {
    name: "looking_for",
    title: "I look for",
    examples: [
      { text: "AI engineer, remote or hybrid" },
      { text: "At least 30 hours a week" },
    ],
  },
  {
    name: "ruled_out",
    title: "I rule out",
    examples: [
      { text: "No defense and no gambling" },
      { text: "Nothing that needs me to move to another country" },
    ],
  },
  {
    name: "facts",
    title: "Facts about me",
    note: "For letters and forms you fill in.",
    examples: [
      { text: "I need a visa to work in the UK" },
      { text: "My notice period is three months to the end of a month" },
    ],
  },
  {
    name: "writing",
    title: "Writing rules",
    note: "For connected agents that write for you, for the chat, and for the CV that chai puts together.",
    examples: [
      { text: "British spelling, plain words", scope: "all" },
      { text: "Three short paragraphs, under 200 words", scope: "letter" },
    ],
  },
  {
    name: "working_with_me",
    title: "Rules for agents",
    note: "For agents you connect to chai. The job checks and the CV that chai puts together do not read them.",
    examples: [
      { text: "Ask me before you write anything in French" },
      { text: "Show me one before you put many jobs aside" },
    ],
  },
];

/** The sections each page shows. "Rules for agents" are in the settings. */
export const PAGES = {
  look: ["looking_for", "ruled_out"],
  write: ["facts", "writing"],
} as const satisfies Record<string, SectionName[]>;

export const sectionInfo = (name: SectionName) =>
  SECTIONS.find((section) => section.name === name)!;

/** What a writing rule holds for. */
export const SCOPES: { value: Scope; label: string }[] = [
  { value: "all", label: "Both" },
  { value: "cv", label: "CVs" },
  { value: "letter", label: "Letters" },
];

/** A statement's name inside the labels of its controls: its first words. */
export function itemName(text: string, size = 40) {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > size ? `${line.slice(0, size - 1).trimEnd()}…` : line;
}

/** The request body's items: only a writing rule carries a scope. */
export function itemsBody(
  section: SectionName,
  items: Statement[],
): Statement[] {
  return items.map((item) =>
    section === "writing"
      ? { text: item.text, scope: item.scope || "all" }
      : { text: item.text },
  );
}

/**
 * Where an edited statement is now: the same place if it still holds the
 * original text, else the first statement with that text, else -1 (it was
 * removed elsewhere, and saving adds it again).
 */
export function placeOf(items: Statement[], index: number, original: string) {
  if (items[index]?.text === original) return index;
  return items.findIndex((item) => item.text === original);
}

/**
 * The section with one statement saved: replaced in place, or added at the
 * end. After an answer that was lost it is there already.
 */
export function saved(
  items: Statement[],
  draft: Statement,
  index: number,
  original: string | null,
) {
  const scopeOf = ({ scope }: Statement) => scope || "all";
  if (
    original === null &&
    items.some(
      (item) => item.text === draft.text && scopeOf(item) === scopeOf(draft),
    )
  )
    return items;
  const at = original === null ? -1 : placeOf(items, index, original);
  if (at < 0) return [...items, draft];
  return items.map((item, position) => (position === at ? draft : item));
}

/** The section without the statement at `index` (found again by its text). */
export function removed(items: Statement[], index: number, text: string) {
  const at = placeOf(items, index, text);
  return at < 0 ? items : items.filter((_, position) => position !== at);
}

/** Days as they are typed: a whole number from 1 to 365, or null. */
export function wholeDays(text: string) {
  const value = Number(text.trim());
  return Number.isInteger(value) && value >= 1 && value <= 365 ? value : null;
}
