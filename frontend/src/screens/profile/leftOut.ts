// What a person chose to leave out of an old CV, once its text is another.
// Pure: tests/profile-display.test.mjs.

/** What stays here, as decided for one text. */
export interface LeftOut {
  /** The name they typed, "" for a CV without one, null for chai's proposal. */
  name: string | null;
  /** The name chai proposed on the page. It counts like one they typed. */
  proposed: string | null;
  /** The lines, counted from 0. */
  omitted: number[];
  /** Something of it may be in the text again: the person has to look. */
  again: boolean;
}

// The line ends of Python, because the server counts the lines of the preview.
const LINE_END = /\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/;

/** How much of the start and of the end is the same in both. */
function same(a: ArrayLike<string>, b: ArrayLike<string>) {
  const most = Math.min(a.length, b.length);
  let start = 0;
  while (start < most && a[start] === b[start]) start++;
  let end = 0;
  while (end < most - start && a[a.length - 1 - end] === b[b.length - 1 - end])
    end++;
  return [start, end];
}

/** The words of these lines, without case and accents. */
const words = (lines: string[]) =>
  new Set(
    lines
      .join(" ")
      .normalize("NFKD")
      .replace(/\p{M}/gu, "")
      .toLowerCase()
      .match(/[\p{L}\p{N}]+/gu),
  );

/**
 * Carry it over to a changed text. What stands in place of a line left out
 * stays out, but its old words, or another name, may stand elsewhere: then the
 * person looks again. Where less than half of the text stands still it is
 * another CV, which begins anew.
 */
export function carryOver(
  { name: typed, proposed, omitted, again }: LeftOut,
  before: string,
  text: string,
): LeftOut {
  const name = typed ?? proposed;
  const old = before.split(LINE_END);
  const now = text.split(LINE_END);
  const [a, b] = [old.join("\n"), now.join("\n")];
  const [head, tail] = same(a, b);
  if (!text.trim() || 2 * (head + tail) < Math.min(a.length, b.length))
    return {
      name: null,
      proposed: null,
      omitted: [],
      again: again || name !== null || omitted.length > 0,
    };
  const [start, end] = same(old, now);
  const [oldEnd, nowEnd] = [old.length - end, now.length - end];
  const out = new Set(omitted);
  const secret = new Set(omitted.map((i) => old[i].trim()).filter(Boolean));
  const touched = omitted.some((i) => i >= start && i < oldEnd);
  const [had, has] = [old.slice(start, oldEnd), now.slice(start, nowEnd)].map(
    words,
  );
  const renamed = [...words([name ?? ""])].some(
    (word) => had.has(word) && !has.has(word),
  );
  return {
    name,
    proposed: null,
    omitted: [...now.keys()].filter((i) =>
      i < start
        ? out.has(i)
        : i < nowEnd
          ? touched || secret.has(now[i].trim())
          : out.has(i - nowEnd + oldEnd),
    ),
    again: again || touched || renamed,
  };
}
