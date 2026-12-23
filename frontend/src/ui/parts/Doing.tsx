import { PickedBar } from "../Pick";
import { GoesAndStays, Sheet } from "../Sheet";
import { Slip } from "../Slip";
import { Trouble } from "../Trouble";
import { Button, CloseButton, TextButton } from "../Button";
import { OpenMenu } from "../Menu";
import { Part } from "./Part";

/** Nothing happens: these parts lie still in the page. */
const nothing = () => undefined;

/** Parts for doing something with what is there. */
export function Doing() {
  return (
    <>
      <div className="stack l">
        <Part title="Slip, with more to do">
          <div className="ch-slip">
            <Slip
              text={
                <>
                  Put aside <strong>Customer engineer</strong>.
                </>
              }
              actions={[
                { label: "Undo", run: nothing, undo: true },
                { label: "Add a reason", run: nothing },
              ]}
            />
          </div>
          <div className="ch-slip">
            <Slip
              text="Closed 2 applications. Lumacare Health could not be changed."
              actions={[
                { label: "Try again", run: nothing },
                { label: "Undo", run: nothing, undo: true },
              ]}
            />
          </div>
          <div className="ch-slip">
            <Slip
              text="Adding 12 jobs. You can go on reading."
              actions={[{ label: "Stop", run: nothing }]}
            />
          </div>
        </Part>
        <Part title="Several picked">
          <PickedBar picked={{ ids: { size: 3 }, clear: nothing }}>
            <Button>Circle</Button>
            <Button>Put aside</Button>
            <Button>More</Button>
          </PickedBar>
        </Part>
      </div>
      <div className="cols doing">
        <div className="stack l">
          <Part title="Could not load">
            <Trouble title="Could not load your jobs" onRetry={nothing}>
              Chai did not answer. Nothing is lost.
            </Trouble>
          </Part>
          <Part title="Menu of a row">
            <OpenMenu
              items={[
                { label: "Correct details" },
                { label: "Merge with another job" },
                { label: "Where this job was found" },
                { label: "Add a label" },
                { label: "Mark as not read" },
                {
                  label: "Forget for good",
                  hint: "With its application, papers and notes.",
                  last: true,
                },
              ]}
            />
          </Part>
        </div>
        <div className="stack l">
          <Part title="Deleting for good">
            <Sheet
              title="Delete for good"
              end={<CloseButton onClick={nothing} />}
            >
              <h2 className="ch-sign">Delete Carbon Ledger?</h2>
              <GoesAndStays
                goes={["1 CV, 2 notes, its history"]}
                stays={["The job"]}
              />
              <div className="foot">
                <Button>Close it instead</Button>
                <Button>Delete for good</Button>
              </div>
            </Sheet>
          </Part>
          <Part title="Permission">
            <GoesAndStays
              to="Anthropic"
              goes={[
                "Each new ad",
                "What you look for and rule out, as you wrote it",
                "What you have done, from your profile",
                "Up to 8 of your earlier decisions, with your reasons",
              ]}
              stays={[
                "Your name, email, phone",
                "The fields with your employers and schools",
                "Your papers",
                "Your notes and applications",
              ]}
            />
            <div className="ch-acts">
              <Button main>Allow and turn on</Button>
              <TextButton>Not now</TextButton>
            </div>
          </Part>
        </div>
      </div>
    </>
  );
}
