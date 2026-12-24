// What the answer about a job marks in its ad. No React and no requests: tested directly
// (tests/jobs.test.mjs).
import type { Mark } from "../../ui/quoted.ts";
import type { Job } from "./model.ts";

/** What a mark in an ad means, in the order it is explained. */
export const SAYS = {
  yes: "You have it",
  partly: "You have a part of it",
  no: "You do not have it",
  against: "Against what you look for",
  unknown: "Not known",
  look: "Good to know",
};
type Proof = NonNullable<Job["verdict"]>;

/** Show unmet points first. A note that no longer applies cannot support a mark. */
export function pointsOf({ rows, rules_out, outdated }: Proof) {
  const points = rows.map((row) => {
    const { quote, person, line, note } = row;
    const gone = outdated && !line && !note;
    const kind = gone ? "unknown" : person;
    const breaks =
      kind === "no" && rules_out.some((rule) => rule.quote === quote);
    return {
      ...row,
      kind,
      gone: gone && person !== "unknown",
      says: SAYS[breaks ? "against" : kind],
    };
  });
  return points.sort((a, b) => +(a.person === "yes") - +(b.person === "yes"));
}

/** Mark each point, the words that go against a wish, and what else is worth reading. */
export function marksOf(verdict: Proof): Mark[] {
  const marks: Mark[] = pointsOf(verdict)
    .filter(({ found }) => found)
    .map(({ quote, kind, says }) => ({ quote, kind, note: says }));
  for (const { quote } of verdict.rules_out)
    marks.push({ quote, kind: "no", note: SAYS.against });
  for (const quote of verdict.highlights ?? [])
    marks.push({ quote, kind: "look", note: SAYS.look });
  return marks;
}
