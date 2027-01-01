// The words of an ad that somebody quotes, found in its text. No React and no
// requests: tested directly (tests/ui.test.mjs).
import { SIGNS, type Stretch } from "./jobBlocks.ts";

/** A quote, and what the person has for it. */
export interface Mark {
  quote: string;
  /** What speaks against the job is a "no" too. A "look" is no point, only worth reading. */
  kind: "yes" | "partly" | "no" | "unknown" | "look";
  /** The same in words, for somebody who hears the ad. */
  note?: string;
}

/** Where a mark stands in a text. */
interface Marked extends Stretch {
  mark: Mark;
  /** Marks that overlap have a line for each kind, one below the other. */
  lane: number;
}

/** Words with the same marks on all of them. */
interface Piece extends Stretch {
  on: (Marked & { starts: boolean; ends: boolean })[];
}

/** The mark of a list at the start of a line, which a quote may leave out. */
const ITEM = `${SIGNS}\\s+`;
/** Compare words with the same spaces without changing the displayed text. */
const spaced = (words: string) =>
  words
    .replace(new RegExp(`^\\s*${ITEM}`, "gm"), " ")
    .trim()
    .replace(/\s+/g, " ");
/** The same for each way to write the marks of a list inside a quote. */
const keyOf = (words: string) =>
  spaced(words).replace(new RegExp(` ${SIGNS}(?= )`, "g"), "");

/** The words with these marks, apart from one at the start. */
const signed = (words: string) =>
  words
    .trim()
    .replace(new RegExp(`^${ITEM}`), "")
    .replace(/\s+/g, " ");

/** How well a quote fits the words that were found: with their list marks, without any, or not. */
const near = (quote: string, words: string) =>
  signed(quote) === signed(words) ? 2 : signed(quote) === keyOf(words) ? 1 : 0;

/** Every place of a quote as whole words, in another case only if there is none in its own. */
function placesOf(text: string, quote: string) {
  const words = spaced(quote)
    .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    .replaceAll(" ", `\\s+(?:(?<=\\n\\s*)${ITEM})?`);
  if (!words) return [];
  const find = (flags: string) => [
    ...text.matchAll(
      new RegExp(`(?<![\\p{L}\\p{N}_])${words}(?![\\p{L}\\p{N}_+#])`, flags),
    ),
  ];
  const exact = find("gu");
  return exact.length ? exact : find("giu");
}

/**
 * Find what is quoted. Marks can overlap: each keeps its own place. Of quotes that differ
 * in their list marks alone, the one written like the text has it.
 */
export function marksIn(text: string, marks: readonly Mark[]) {
  const found: Marked[] = [];
  for (const mark of marks)
    for (const { 0: words, index: from } of placesOf(text, mark.quote)) {
      const key = keyOf(words);
      const nearer = marks.some(
        ({ quote }) =>
          keyOf(quote) === key && near(quote, words) > near(mark.quote, words),
      );
      if (!nearer) found.push({ from, to: from + words.length, mark, lane: 0 });
    }
  found.sort((one, other) => one.from - other.from || other.to - one.to);
  let kinds: string[] = [];
  let end = 0;
  for (const one of found) {
    if (one.from >= end) kinds = [];
    if (!kinds.includes(one.mark.kind)) kinds.push(one.mark.kind);
    one.lane = kinds.indexOf(one.mark.kind);
    end = Math.max(end, one.to);
  }
  return found;
}

/** A part of the text, cut wherever a mark starts or ends. */
export function piecesOf(marked: readonly Marked[], { from, to }: Stretch) {
  const inside = marked
    .filter((one) => one.from < to && one.to > from)
    .map((one) => ({
      ...one,
      from: Math.max(one.from, from),
      to: Math.min(one.to, to),
    }));
  const cuts = [from, to, ...inside.flatMap((one) => [one.from, one.to])];
  const pieces: Piece[] = [];
  let open: typeof inside = [];
  let next = 0;
  let at = from;
  for (const end of [...new Set(cuts)].sort((one, other) => one - other)) {
    if (end === at) continue;
    open = open.filter((one) => one.to > at);
    while (inside[next]?.from === at) open.push(inside[next++]);
    pieces.push({
      from: at,
      to: end,
      on: open.map((one) => ({
        ...one,
        starts: one.from === at,
        ends: one.to === end,
      })),
    });
    at = end;
  }
  return pieces;
}
