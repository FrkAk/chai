import { TextButton } from "../../ui/Button";
import { named, plural } from "../../ui/format";
import { unspokenLine } from "./filterChoices";
import { within } from "../sources/city";
import { chipsOf } from "./model";
import type { Find } from "./useFind";

const fieldsOf = {
  work_mode: "work place",
  employment: "job type",
  only_with_pay: "pay",
  requires: "language requirements",
};

/** What the list is narrowed to, each with a way to take it off. */
export default function Chips({ find }: { find: Find }) {
  const chips = chipsOf(find.view);
  const circle = chips.find((chip) => chip.key === "circle");
  if (circle && find.city) circle.words = within(find.city);
  const hides = unspokenLine(find.unspoken);
  return (
    <div className="ch-words only" role="group" aria-label="Showing only">
      <strong>Showing only</strong>
      {chips.map(({ key, words }) => (
        <span className="ch-word" key={key}>
          <bdi>
            {words}
            {key === "hide_unspoken" && hides && ` (${hides})`}
          </bdi>
          <button
            type="button"
            aria-label={`Remove ${words}`}
            onClick={() => find.dropFilter(key)}
          >
            ×
          </button>
        </span>
      ))}
      <TextButton onClick={find.clearFilters}>Clear all</TextButton>
      {find.unknown?.map(({ fields, count }) => (
        <TextButton
          key={fields.join()}
          onClick={() => find.showUnknown(fields)}
        >
          Show {plural(count, "job")} with unknown{" "}
          {named(
            fields.map((field) => fieldsOf[field]),
            4,
          )}
        </TextButton>
      ))}
    </div>
  );
}
