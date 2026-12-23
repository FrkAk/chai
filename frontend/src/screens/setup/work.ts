// The work a person looks for with a profile: past jobs to tick and other words, kept
// as one answer. No imports: tested directly (tests/setup.test.mjs).

/**
 * The work a sentence names, apart: which past jobs are in it, and the other
 * words as they stand there.
 */
export function apart(work: string, titles: string[]) {
  let other = work;
  const again = new Set<string>();
  // A longer title can hold a shorter one: "Nurse, night shift" and "Nurse".
  for (const title of [...titles].sort((a, b) => b.length - a.length)) {
    const words = title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const between = String.raw`[,;\n]|\s(?:or|oder)\s`;
    const found = new RegExp(
      `(^|${between})\\s*${words}\\s*(${between}|$)`,
      "iu",
    );
    while (found.test(other)) {
      again.add(title);
      other = other.replace(found, (_, before: string, after: string) =>
        before && after ? `${before.trim() ? before.trimEnd() : ","} ` : "",
      );
    }
  }
  return {
    again: titles.filter((title) => again.has(title)),
    other: again.size ? other.trim().replace(/ {2,}/g, " ") : other,
  };
}

/** The same as one text: the ticked titles, then the rest once. */
export const together = (again: string[], other: string) =>
  [...again, apart(other, again).other.trim()].filter(Boolean).join(", ");
