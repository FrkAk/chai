// The facts to check, one after the other, and where they belong.
import type { Highlight } from "./data.ts";
import { isHighlight, type Dates, type Fact } from "./model.ts";
import { periodOf } from "./display.ts";
import type { CvRecord } from "./records.ts";

/** A fact to check, with the entry it stands in. */
export interface Question {
  fact: Fact;
  record: CvRecord;
  /** Where it happened and when: "Zahlwerk GmbH, March 2021 to now". */
  where: string;
  /** The fact itself: a line, or the name of the entry. */
  text: string;
}

/** What is left to check, in the order of the profile; what was put off is last. */
export function questionsOf(
  records: CvRecord[],
  later: string[] = [],
): Question[] {
  const all = records.flatMap((record) =>
    record.checks.map((fact) => {
      const { entry } = record;
      const line = isHighlight(fact);
      const text = line ? ((fact as Highlight).text ?? "") : entry.title;
      return {
        fact,
        record,
        where: [
          entry.organization || (line ? entry.title : ""),
          periodOf(entry.dates as Partial<Dates> | null),
        ]
          .filter(Boolean)
          .join(", "),
        text,
      };
    }),
  );
  const at = ({ fact }: Question) => later.indexOf(fact.id);
  return [
    ...all.filter((one) => at(one) < 0),
    ...all.filter((one) => at(one) >= 0).sort((a, b) => at(a) - at(b)),
  ];
}
