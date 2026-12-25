// Words and pure helpers of How my papers look, kept free of React.
import type { TemplateKind } from "../../query/templates";
import { isPdf } from "../../ui/files.ts";
import { ago, dayName, formatNumber, isoDay } from "../../ui/format.ts";

/** What a look is for, in words. */
export const kindLabel = (kind: string) =>
  kind === "letter" ? "Letter" : "CV";

/** The looks in the order they are shown: CVs first, the used one first. */
export const inOrder = <
  Look extends { kind: string; is_default: boolean; name: string },
>(
  looks: Look[],
) =>
  [...looks].sort(
    (a, b) =>
      Number(a.kind === "letter") - Number(b.kind === "letter") ||
      Number(b.is_default) - Number(a.is_default) ||
      a.name.localeCompare(b.name, "en", { numeric: true }),
  );

/** The typed limits of a template; any other rule is kept as it is. */
export const LIMITS = [
  { key: "max_pages", label: "Pages", max: 20 },
  { key: "max_bullets", label: "Lines per entry", max: 50 },
  { key: "max_bullet_chars", label: "Characters per line", max: 2000 },
] as const;
export type LimitKey = (typeof LIMITS)[number]["key"];

/** A limit as written in a rules object: a positive whole number, or none. */
export function limitOf(
  rules: Record<string, unknown> | null | undefined,
  key: LimitKey,
) {
  const value = rules?.[key];
  return typeof value === "number" && Number.isInteger(value) && value > 0
    ? value
    : null;
}

/**
 * The rules after an edit of the limits: typed limits replaced (an empty
 * field removes one), every other key (engine, date_format…) kept.
 */
export function withLimits(
  rules: Record<string, unknown> | null | undefined,
  limits: Record<LimitKey, string>,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...(rules ?? {}) };
  for (const { key } of LIMITS) {
    const text = limits[key].trim();
    if (!text) delete next[key];
    else next[key] = Number(text);
  }
  return next;
}

/** Whether a typed limit is valid: empty, or a whole number from 1 to max. */
export function limitError(text: string, max: number) {
  const value = text.trim();
  if (!value) return null;
  const number = Number(value);
  return Number.isInteger(number) && number >= 1 && number <= max
    ? null
    : `Write a whole number from 1 to ${formatNumber(max)}, or nothing.`;
}

/** The other rules of a template, shown read-only: engine, date format… */
export function otherRules(rules: Record<string, unknown> | null | undefined) {
  return Object.entries(rules ?? {})
    .filter(([key]) => !LIMITS.some((limit) => limit.key === key))
    .map(([key, value]) => ({
      label: key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()),
      value: typeof value === "string" ? value : JSON.stringify(value),
    }));
}

/** The kind a TeX file is for, from its name. */
export function kindOfFile(name: string): TemplateKind {
  return /letter|cover|anschreiben|lettre/i.test(name) ? "letter" : "cv";
}

/** The name of a look from its file name: "my-cv_2024.tex" → "My cv 2024". */
export function nameOfFile(name: string) {
  const base = name
    .replace(/\.[^.]+$/, "")
    .replace(/[-_]+/g, " ")
    .trim();
  return base ? base[0].toUpperCase() + base.slice(1) : "My own look";
}

/** "X copy", or "X copy 2" when that name is taken. */
export function copyName(name: string, taken: string[]) {
  const names = new Set(taken);
  let candidate = `${name} copy`;
  for (let n = 2; names.has(candidate); n++) candidate = `${name} copy ${n}`;
  return candidate;
}

/** The picture people see of a look: its newest PDF. */
export const sampleOf = <
  File extends { name: string; media_type: string; created_at: string },
>(
  files: File[],
) =>
  files
    .filter(isPdf)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .at(0);

/** "Changed 3h ago", "Changed yesterday", "Changed 13 November". */
export function changedText(value: string | Date, now = new Date()) {
  const text = ago(value, now);
  const day = text.startsWith("on ")
    ? dayName(isoDay(new Date(value)), now)
    : text;
  return `Changed ${day}`;
}
