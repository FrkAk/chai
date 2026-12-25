// Fields and dialogs shared by the pages of Profile.
import { useApiMutation } from "../../query/mutation";
import { Button } from "../../ui/Button";
import { Field, Select } from "../../ui/Field";
import { plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { writes, type Entry } from "./data";
import type { Failure } from "../ai/programs";
import { EMPLOYMENTS, type About } from "./entry";
import { failure } from "./failure";

/** What a job was, while checking an old CV or editing Profile. */
export function Employment({
  value,
  onChange,
}: {
  value: About["employment"];
  onChange: (value: About["employment"]) => void;
}) {
  return (
    <Field label="What it was" hint="Only regular work counts in your years.">
      <Select
        value={value}
        onChange={(event) =>
          onChange(event.target.value as About["employment"])
        }
      >
        {Object.entries(EMPLOYMENTS).map(([value, name]) => (
          <option key={value} value={value}>
            {name}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** What did not work, beside the buttons that try it again. */
export function Failed({ failure }: { failure: Failure | null }) {
  return failure && <Trouble short={failure.what}>{failure.help}</Trouble>;
}

/** Delete an entry for good: what goes with it, and what stays. */
export function DeleteEntry({
  entry,
  lines,
  files,
  onClose,
  onDeleted,
}: {
  entry: Entry;
  /** How many lines and files go with it. */
  lines: number;
  files: number;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { say } = useSlip();
  const name = [entry.title, entry.organization].filter(Boolean).join(", ");
  const remove = useApiMutation({
    touches: ["career", "documents", "files"],
    mutationFn: () => writes.deleteEntry(entry.id, entry.version),
    // The sheet may be gone with its entry before the press is over.
    onSuccess: () => {
      say({
        text: (
          <>
            Deleted: <strong>{name}</strong>.
          </>
        ),
      });
      onDeleted();
    },
  });
  return (
    <Over title="Delete an entry" onClose={onClose}>
      <h2 className="ch-sign any">Delete {name}?</h2>
      <GoesAndStays
        goes={[
          lines ? `The entry and its ${plural(lines, "line")}` : "The entry",
          ...(files ? [plural(files, "file")] : []),
        ]}
        stays={["CVs you already made keep their copy"]}
      />
      <Failed failure={remove.error && failure(remove.error)} />
      <div className="foot">
        <Button onClick={onClose}>Keep it</Button>
        <Button
          busy={remove.isPending && "Deleting"}
          onClick={() => remove.mutate()}
        >
          Delete it
        </Button>
      </div>
    </Over>
  );
}
