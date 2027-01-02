import { useState } from "react";
import { onDevice, type Schema } from "../../api/client";
import { href } from "../../shell/router";
import { Button } from "../../ui/Button";
import { AT_COMPUTER } from "../../ui/computer";
import { plural } from "../../ui/format";
import { Trouble } from "../../ui/Trouble";
import { inRecovery, longAgo } from "../sources/waiting";
import { useAutomation, useCompleteRecovery } from "./gate";

type Held = NonNullable<Schema<"Automation">["recovery"]>;

/** What happened, by the cause that the server names. */
const CAUSES: Record<string, { lead: string; text: string }> = {
  restore: {
    lead: "A backup was put back",
    text: "Look whether your jobs and applications are the ones you expect.",
  },
  restore_interrupted: {
    lead: "Putting a backup back was interrupted",
    text: "Look whether your jobs and applications are the ones you expect. If something is missing, put the backup back again.",
  },
  marker_mismatch: {
    lead: "Your data was replaced by another copy",
    text: "Look whether your last jobs and applications are here. If they are not, put a backup back.",
  },
  unclean_stop: {
    lead: "Chai was not closed properly",
    text: "Look whether your last changes are here.",
  },
};
const UNKNOWN = {
  lead: "Chai cannot tell whether this is the latest state",
  text: "Look whether your last jobs and applications are here. If they are not, put a backup back.",
};

/** What chai turned off so that nothing runs unasked. */
const turnedOff = ({ sources }: Held) =>
  [
    sources.length > 0 &&
      `${plural(sources.length, "source")} ${sources.length === 1 ? "is" : "are"} off.`,
    "AI checks nothing.",
    "The keys of your agents and scripts do not work any more.",
  ]
    .filter(Boolean)
    .join(" ");

/** Reading goes on here once the button that was pressed is gone. */
const focus = (note: HTMLElement | null) => note?.focus();

/**
 * After a backup was put back or the data was replaced, chai waits for the
 * person: what happened, what is off, and one button that goes on. Then what
 * can be turned on again; `on` is the page that offers one of these itself.
 */
export function Recovery({ on }: { on?: "ai" | "sources" | "reviewed" }) {
  const automation = useAutomation();
  const complete = useCompleteRecovery();
  const [ended, setEnded] = useState<Held>();
  const held = automation.data?.recovery;
  if (ended && !held) {
    const stopped = inRecovery({
      automation: { paused: false, recovery: ended },
    });
    return (
      <div ref={focus} tabIndex={-1} className="ch-note stack s" role="status">
        <strong>Chai goes on with this data</strong>
        <span>
          What was turned off stays off until you turn it on again.
          {on === "ai" && " You can allow AI below."}
        </span>
        <div className="ch-acts">
          {stopped && on !== "sources" && (
            <a className="ch-link" href={href("sources")}>
              Turn sources on
            </a>
          )}
          {stopped && on !== "reviewed" && (
            <a className="ch-link" href={href("reviewed")}>
              Confirm the reviewed sources
            </a>
          )}
          {on !== "ai" && (
            <a
              className="ch-link"
              href={href("settings", {}, { section: "preparation" })}
            >
              Allow AI
            </a>
          )}
          <a
            className="ch-link"
            href={href("settings", {}, { section: "agents" })}
          >
            Make new keys
          </a>
        </div>
      </div>
    );
  }
  if (!held) return null;
  const { lead, text } = CAUSES[held.cause] ?? UNKNOWN;
  return (
    <div className="ch-trouble stack s" role="group" aria-label={lead}>
      <div className="ch-lead">{lead}</div>
      <p>
        Chai noticed it {longAgo(held.detected_at)}. {text}
      </p>
      <p>Until you decide: {turnedOff(held)}</p>
      {onDevice && <p>{AT_COMPUTER}</p>}
      <div className="ch-acts">
        <Button
          main
          atComputer
          busy={complete.isPending && "Going on"}
          onClick={() =>
            complete.mutate(undefined, { onSuccess: () => setEnded(held) })
          }
        >
          Go on with this data
        </Button>
        <a className="ch-link" href={href("street")}>
          Look at my jobs first
        </a>
        {!onDevice && (
          <a
            className="ch-link"
            href={href("settings", {}, { section: "data", restore: "1" })}
          >
            Put a backup back
          </a>
        )}
      </div>
      {complete.isError && (
        <Trouble short="That did not work.">
          {complete.error.message} Press the button again.
        </Trouble>
      )}
    </div>
  );
}
