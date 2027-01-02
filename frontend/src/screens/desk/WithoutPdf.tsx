import { Button } from "../../ui/Button";
import { useSlip } from "../../ui/Slip";
import { Trouble } from "../../ui/Trouble";
import { useDeleteRevision, type Revision } from "../applications/data";
import { refusal } from "../applications/words";
import { wordOf, type Kind } from "./papers";

/**
 * A version whose PDF never came has put a complete one out of use, itself or
 * through one before it: say so, and take it away again. `all` begins with the
 * version in use.
 */
export function WithoutPdf({ all }: { all: Revision[] }) {
  const remove = useDeleteRevision();
  const { say } = useSlip();
  const [version] = all;
  const before = all.find(({ id }) => id === version?.previous_id);
  if (!before || version.complete || !all.some(({ complete }) => complete))
    return null;
  const { id, kind, revision_number: number } = version;
  return (
    <Trouble
      short={`Version ${number} of your ${wordOf(kind as Kind)} is here without its PDF.`}
    >
      Version {before.revision_number} is no longer in use.
      <div className="ch-acts">
        <Button
          atComputer
          busy={remove.isPending && "Removing"}
          onClick={() =>
            void remove.mutateAsync({ id, version: version.version }).then(
              (notice) =>
                say({
                  text: `Removed version ${number}. Version ${before.revision_number} is in use again.${notice}`,
                }),
              (error) => say({ text: refusal(error), stays: "refused" }),
            )
          }
        >
          Remove version {number}
        </Button>
      </div>
    </Trouble>
  );
}
