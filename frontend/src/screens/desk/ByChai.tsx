// What chai is doing about the CV by itself, on every desk whose papers can change.
import { navigate } from "../../shell/router";
import { Button } from "../../ui/Button";
import type { Application } from "../applications/data";
import { lookAt } from "./where";

const WRITING = {
  running: ["Chai is putting one together now.", "See how far it is"],
  review: ["A new version waits for you.", "Look at it"],
  failed: ["The new version is not done.", "See why"],
  interrupted: [
    "Chai was closed before the new CV was done.",
    "See what to do",
  ],
} as const;

/** How far a new CV is, in a line, and the way to it. */
export function ByChai({
  app,
  writing,
}: {
  app: Application;
  writing?: keyof typeof WRITING | null;
}) {
  return (
    writing && (
      <div className="ch-row wrap">
        <span className="grow">{WRITING[writing][0]}</span>
        <Button onClick={() => navigate(lookAt(app.id, "writing"))}>
          {WRITING[writing][1]}
        </Button>
      </div>
    )
  );
}
