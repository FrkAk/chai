// The shape of an ad, read from its plain text: headings, paragraphs and lists. No React
// and no requests: tested directly (tests/ui.test.mjs).

/** A piece of a text, from one index up to another. */
export interface Stretch {
  from: number;
  to: number;
}

/** A heading, a paragraph, or a list with one part for each item. */
interface Block {
  kind: "heading" | "paragraph" | "list";
  parts: Stretch[];
  /** It stood right below the line before it, without an empty line between them. */
  close?: boolean;
}

interface Line extends Stretch {
  text: string;
  close: boolean;
}

/** The signs that start an item of a list. */
export const SIGNS = "[-*•–·▪◦●‣]";
const ITEM = new RegExp(`^${SIGNS}\\s+`);
const MARKED_HEADING =
  /^(?:#{1,4}\s+(\S.{0,98}?)(?:\s+#+)?|\*\*([^*]{1,99})\*\*:?)$/;
/** At most 60 characters and eight words, the first with a capital letter. */
const SHORT = /^(?=.{1,60}$)[^\p{L}\p{N}]*\p{Lu}\S*(?:\s+\S+){0,7}$/u;
/** No figure, no list of words, no "Place: Munich" and no end of a sentence. */
const NAME = /^[^\d,;:]*[^\d,;:.!)]$/;
/** Words that no item of a list starts with, so a figure or a short line below is no doubt. */
const SURE =
  /^(?=.{1,60}$)(?:What|Why|Warum|Was\s+(?:wir|uns|du|dich|dir|Sie)|\d+\s+(?:good\s+|gute\s+)?(?:[Rr]easons|Gründe))(?:\s+[^\s,;:.!?)]+){1,7}:?$/;

/** The lines of a text that have words, with their place in it. */
function linesOf(ad: string) {
  const lines: Line[] = [];
  let end = 0;
  for (const { 0: text, index } of ad.matchAll(/\S(?:[^\r\n]*\S)?/g)) {
    const close = !!lines.length && !/\n\s*\n/.test(ad.slice(end, index));
    end = index + text.length;
    lines.push({ text, from: index, to: end, close });
  }
  return lines;
}

/** Whether a line alone, or the first of its block, could name what follows. */
const isName = ({ text, close }: Line) =>
  !close && !ITEM.test(text) && SHORT.test(text) && NAME.test(text);

/**
 * In an ad without empty lines or list marks, a list item can look like a heading.
 * In doubt it is no heading.
 */
function isHeading(lines: Line[], at: number) {
  const line = lines[at];
  const next = lines[at + 1];
  if (!next || /^\p{Ll}/u.test(next.text)) return false;
  const sure = SURE.test(line.text);
  if (/^[^:]+:$/.test(line.text))
    return sure || (SHORT.test(line.text) && !ITEM.test(line.text));
  if (!isName(line) && (line.close || !sure)) return false;
  if (ITEM.test(next.text)) return true;
  if (next.close) return next.text.length > 60 || /[.!?]$/.test(next.text);
  // Short lines one after the other are items without their marks.
  const alone = (other: number) =>
    !!lines[other] && isName(lines[other]) && !lines[other + 1]?.close;
  return sure || (!alone(at - 1) && !alone(at + 1));
}

/** The blocks of an ad. Every word stands in one of them, apart from the marks. */
export function jobBlocks(ad: string) {
  const blocks: Block[] = [];
  const lines = linesOf(ad);
  lines.forEach((line, at) => {
    const { text, from, to, close } = line;
    const last = blocks.at(-1);
    const [, hashes, stars] = MARKED_HEADING.exec(text) ?? [];
    const name = (
      hashes ??
      stars ??
      (isHeading(lines, at) ? text : "")
    ).replace(/:$/, "");
    if (name) {
      const start = from + text.indexOf(name);
      const parts = [{ from: start, to: start + name.length }];
      blocks.push({ kind: "heading", parts });
      return;
    }
    const mark = ITEM.exec(text);
    if (mark) {
      const item = { from: from + mark[0].length, to };
      if (last?.kind === "list") last.parts.push(item);
      else blocks.push({ kind: "list", parts: [item] });
    } else if (
      close &&
      (last?.kind === "list" ||
        (last?.kind === "paragraph" && /^\p{Ll}/u.test(text)))
    )
      last.parts.at(-1)!.to = to;
    else blocks.push({ kind: "paragraph", parts: [{ from, to }], close });
  });
  return blocks;
}
