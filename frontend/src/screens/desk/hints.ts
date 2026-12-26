// Hints left as they are for each paper.
import type { Schema } from "../../api/client";
import { keepDraft, readDraft } from "../../ui/drafts.ts";

type Check = Schema<"DocumentCheck">;

const KEY = "left-hints";
/** How many papers are remembered in this browser. */
const PAPERS = 50;

/** Keep the same key for dismissals saved in this browser. */
function keyOf({ code, message }: Check) {
  return `${code} ${message}`;
}

/** What was left as it is, by paper, the latest one last. */
const read = () => readDraft<[string, string[]][]>(KEY, []) ?? [];

/** The hints of a paper that nobody has looked at yet. */
export function openHints<Hint extends Check>(paper: {
  id: string;
  checks?: Hint[] | null;
}) {
  const left = read().find(([id]) => id === paper.id)?.[1] ?? [];
  return (paper.checks ?? []).filter((hint) => !left.includes(keyOf(hint)));
}

/** Leave one hint of a paper as it is, or with null look at all of them again. */
export function leave(id: string, hint: Check | null) {
  const all = read();
  const left = all.find(([paper]) => paper === id)?.[1] ?? [];
  const next = all.filter(([paper]) => paper !== id);
  if (hint) next.push([id, [...left, keyOf(hint)]]);
  keepDraft(KEY, next.slice(-PAPERS));
}
