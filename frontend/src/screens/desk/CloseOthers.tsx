import { useState } from "react";
import { Button, TextButton } from "../../ui/Button";
import { today } from "../../ui/days";
import { Check } from "../../ui/Field";
import { Fields } from "../../ui/Fields";
import { plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { useChanges } from "../applications/changes";
import { jobOf, type ApplicationRow } from "../applications/data";
import { nameOf, PRIORITIES, statusWords } from "../applications/words";

/** Close what is still open after the person took a job, all at once. */
export default function CloseOthers({
  others: open,
  again,
  onRetry,
  onClose,
}: {
  others: ApplicationRow[];
  again?: ApplicationRow[];
  onRetry: (rows: ApplicationRow[]) => void;
  onClose: () => void;
}) {
  // Keep the rows as shown until the person asks to try again.
  const [others] = useState(open);
  const [kept, setKept] = useState<string[]>(() => {
    if (!again) return [];
    const checked = new Map(again.map(({ id, version }) => [id, version]));
    return others
      .filter(({ id, version }) => checked.get(id) !== version)
      .map(({ id }) => id);
  });
  const { several, busy } = useChanges(others);
  const closing = others.filter(({ id }) => !kept.includes(id));
  return (
    <Over title="Close the others" size="slim" onClose={onClose}>
      <h2 className="ch-sign">Close what is still open?</h2>
      <p>
        Chai only records it. Whoever waits for you hears it from you, not from
        chai.
      </p>
      {again && (
        <p>Check what changed. Only the applications you tick will close.</p>
      )}
      <div>
        <Fields busy={busy}>
          {others.map((other) => (
            <Check
              key={other.id}
              checked={!kept.includes(other.id)}
              onChange={(event) =>
                setKept(
                  event.target.checked
                    ? kept.filter((id) => id !== other.id)
                    : [...kept, other.id],
                )
              }
            >
              <strong>{nameOf(other)}</strong> {jobOf(other).title}
              {again && (
                <>
                  . {statusWords(other)}
                  {other.priority &&
                    `, priority: ${PRIORITIES[other.priority - 1]}`}
                </>
              )}
            </Check>
          ))}
        </Fields>
      </div>
      <div className="foot">
        <TextButton onClick={onClose}>Cancel</TextButton>
        <Button
          main
          disabled={!closing.length}
          busy={busy && "Closing"}
          onClick={() =>
            void several(
              closing,
              { close: { outcome: "not_pursued", closed_on: today() } },
              "Closed",
              onRetry,
            ).then(onClose)
          }
        >
          Close {plural(closing.length, "application")}
        </Button>
      </div>
    </Over>
  );
}
