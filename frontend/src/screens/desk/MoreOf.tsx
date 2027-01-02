import { Menu, type MenuItem } from "../../ui/Menu";
import type { Application } from "../applications/data";
import { nameOf } from "../applications/words";
import { useByChai } from "./sheets";
import type { DeskSlip } from "./Slips";

/** What is rarely needed, in one menu. */
export function MoreOf({
  app,
  items = [],
  onRequirement,
  onOpen,
}: {
  app: Application;
  /** What only this desk has, first. */
  items?: MenuItem[];
  /** Type the first requirement. Beside others it has a button of its own. */
  onRequirement?: () => void;
  onOpen: (slip: DeskSlip) => void;
}) {
  const { ask, asked } = useByChai(app);
  const unsent = app.stage === "shortlisted";
  return (
    <>
      <Menu
        link
        name={`More for ${nameOf(app)}`}
        items={[
          ...(onRequirement
            ? [{ label: "Add a requirement", run: onRequirement }]
            : []),
          ...items,
          ...(unsent && app.required_documents.includes("cv")
            ? [{ label: "Let chai put a CV together", run: ask }]
            : []),
          { label: "Deadline and priority", run: () => onOpen("plan") },
          ...(unsent
            ? [
                {
                  label: "Which papers they want",
                  run: () => onOpen("papers"),
                },
              ]
            : []),
          { label: "Fix the status", run: () => onOpen("status") },
          {
            label: "Delete for good",
            hint: "With its papers, notes and history. The job stays.",
            last: true,
            atComputer: true,
            run: () => onOpen("delete"),
          },
        ]}
      />
      {asked}
    </>
  );
}
