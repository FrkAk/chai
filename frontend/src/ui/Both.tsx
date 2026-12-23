// The same thing changed in two windows: both are shown, and the person decides.
import { Fragment, type ReactNode } from "react";
import { Button } from "./Button";
import { Over } from "./Over";

/** What the comparison leads to: one of the two is kept. */
interface Decision {
  /** What was changed: "This entry". */
  what: string;
  onMine: () => void;
  onTheirs: () => void;
  onClose: () => void;
}

/** One thing that was changed twice, in words. */
export interface Clash {
  what: string;
  mine: string;
  theirs: string;
}

/** The sheet that asks which of the two to keep, with the two as `children`. */
export function TwoWindows({
  what,
  several,
  keeping,
  onMine,
  onTheirs,
  onClose,
  children,
}: Decision & {
  /** Whether more than one thing is compared. */
  several?: boolean;
  /** Whether the own one is being kept now. */
  keeping?: boolean;
  children: ReactNode;
}) {
  return (
    <Over title="Changed somewhere else" onClose={onClose}>
      <h2 className="ch-sign">{what} was changed in another window</h2>
      <p>
        Your own changes are still here. Look at both before you decide.
        {several && " The decision holds for all of them."}
      </p>
      {children}
      <div className="foot">
        <Button onClick={onTheirs}>Take the other one</Button>
        <Button main busy={keeping && "Keeping it"} onClick={onMine}>
          Keep mine
        </Button>
      </div>
    </Over>
  );
}

/** The draft of this window and the record of the other one, side by side. */
export function Both({
  clashes,
  ...decision
}: Decision & { clashes: Clash[] }) {
  const several = clashes.length > 1;
  return (
    <TwoWindows {...decision} several={several}>
      {clashes.map(({ what, mine, theirs }, index) => (
        <Fragment key={index}>
          {several && <strong>{what}</strong>}
          <div className="ch-two">
            <div>
              <strong>Yours</strong>
              <p className="any">{mine}</p>
            </div>
            <div>
              <strong>In the other window</strong>
              <p className="any">{theirs}</p>
            </div>
          </div>
        </Fragment>
      ))}
    </TwoWindows>
  );
}
