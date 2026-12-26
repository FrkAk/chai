import { useContext, useState } from "react";
import { invalidate, queryClient } from "../../query/query";
import { navigate } from "../../shell/router";
import { Button } from "../../ui/Button";
import { Over } from "../../ui/Over";
import type { SlipName } from "../applications/Asking";
import { listHref } from "../applications/back";
import { Moved, readApplication, type Application } from "../applications/data";
import { undoOf, type Patch } from "../applications/list";
import { AppSlip } from "../applications/Slips";
import { Refused } from "../applications/Refused";
import { nameOf } from "../applications/words";
import { canStamp, movedAway, useChange } from "./data";
import { since } from "./words";

/** The slips of a desk: one more than the list has. */
export type DeskSlip = SlipName | "sent?";

/** They are back from the employer's site: did they send it? It asks once. */
function DidYouSend({
  app,
  at,
  busy,
  onStamp,
  onOtherDay,
  onClose,
}: {
  app: Application;
  /** When they opened the site. */
  at: number;
  busy: boolean;
  /** It fails when it is refused. */
  onStamp: () => Promise<void>;
  onOtherDay: () => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<unknown>(null);
  /** Stamp the version the question was about. */
  function yes() {
    setError(null);
    onStamp().then(onClose, setError);
  }
  return (
    <Over title={nameOf(app)} size="slim" onClose={onClose}>
      <h2 className="ch-sign">Did you send it?</h2>
      <p>
        You opened their site {since(at)}. Chai cannot see what happened there.
      </p>
      {!!error && <Refused error={error} what="That did not work." />}
      <div className="stack s">
        <Button main data-focus="" busy={busy && "Stamping"} onClick={yes}>
          {error ? "Try again" : "Yes, today"}
        </Button>
        <Button onClick={onOtherDay}>Yes, on another day</Button>
        <Button onClick={onClose}>Not yet</Button>
      </div>
    </Over>
  );
}

/** The slip that lies over the desk now. */
export default function Slips({
  open,
  app,
  busy,
  opened,
  saved = 0,
  onStamp,
  onOpen,
}: {
  open: DeskSlip;
  app: Application;
  /** Whether "Applied" is being stamped, and how, on a desk that can. */
  busy?: boolean;
  onStamp?: (
    patch?: Patch,
    version?: number,
    before?: Application,
  ) => Promise<void>;
  /** The version last saved on this desk, which it may not have read yet. */
  saved?: number;
  /** When their site was opened, on a desk that asks about it. */
  opened?: number;
  onOpen: (slip: DeskSlip | null) => void;
}) {
  const { send, told } = useChange(app);
  const moved = useContext(Moved);
  const [first] = useState(app);
  const [known] = useState(saved);
  const onClose = () => onOpen(null);
  if (open === "sent?")
    return (
      <DidYouSend
        app={app}
        at={opened!}
        busy={!!busy}
        onStamp={() => onStamp!(undefined, Math.max(first.version, known))}
        onOtherDay={() => onOpen("sent")}
        onClose={onClose}
      />
    );
  return (
    <AppSlip
      key={open}
      open={open}
      app={first}
      change={async (patch, text, asked = first.version) => {
        if (moved) throw movedAway();
        const version = Math.max(asked, known);
        // A retry can know a newer version than the desk has read.
        const before =
          version === app.version ? app : await readApplication(app.id);
        const stage = first.stage === "shortlisted" ? first.stage : app.stage;
        if (before.stage !== stage || (canStamp(first) && !canStamp(before))) {
          // The sheet says that the desk behind it shows what changed.
          void invalidate(["applications"]);
          throw movedAway();
        }
        if (open === "sent") return onStamp!(patch, version, before);
        const changed = await send(patch, version);
        told(text, changed, undoOf(before, changed));
      }}
      onOpen={onOpen}
      onClose={onClose}
      onDeleted={() => {
        navigate(listHref());
        // The desk read it until now, so the write could not forget it.
        queryClient.removeQueries({
          queryKey: ["applications", "one", app.id],
        });
      }}
    />
  );
}
