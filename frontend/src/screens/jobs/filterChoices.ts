import { formatNumber } from "../../ui/format.ts";

/** What the languages switch does to the list: "would hide 3". */
export function unspokenLine(
  report: { count?: unknown; hidden?: unknown } | null | undefined,
) {
  if (!report || typeof report.count !== "number") return "";
  return `${report.hidden ? "hides" : "would hide"} ${formatNumber(report.count)}`;
}

/** The company someone typed, as the ads write it; null if it is not clear. */
export function companyOf(typed: string, companies: readonly string[]) {
  const text = typed.trim().toLowerCase();
  if (!text) return "";
  const exact = companies.find((name) => name.toLowerCase() === text);
  if (exact) return exact;
  const some = companies.filter((name) => name.toLowerCase().includes(text));
  return some.length === 1 ? some[0] : null;
}
