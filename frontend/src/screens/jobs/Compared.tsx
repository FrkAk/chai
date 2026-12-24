import { TwoWindows } from "../../ui/Both";
import { differing } from "../../ui/drafts";
import { NAMES, draftOf, type Draft } from "./Details";
import type { Job } from "./model";

/** The details of a job that were changed in two windows, side by side. */
export function Compared({
  draft,
  theirs,
  ...decision
}: {
  draft: Draft;
  theirs: Job;
  keeping: boolean;
  onMine: () => void;
  onTheirs: () => void;
  onClose: () => void;
}) {
  const other = draftOf(theirs);
  /** One side of the comparison. */
  const side = (title: string, of: Draft) => (
    <div>
      <strong>{title}</strong>
      {differing(draft, other).map((key) => (
        <p key={key} className="short any">
          {NAMES[key]}: {of[key] || "Empty"}
        </p>
      ))}
    </div>
  );
  return (
    <TwoWindows what="This job" {...decision}>
      <div className="ch-two">
        {side("Yours", draft)}
        {side("In the other window", other)}
      </div>
    </TwoWindows>
  );
}
