import { useState } from "react";
import { JobText } from "../JobText";
import { Fact, Lamp, Look, Mark, Verdict } from "../Marks";
import { Code, Past } from "../Paper";
import { Groups, Panel } from "../Tabs";
import { Part } from "./Part";

/** Parts for finding your way and reading. */
export function Reading() {
  const [group, setGroup] = useState<"look" | "open">("look");
  return (
    <div className="cols reading">
      <Part title="Verdict">
        <Verdict is="fits">
          Remote within Europe, and you would own the integrations.
        </Verdict>
        <Verdict is="maybe">
          They ask for German at C1. You speak it at B2.
        </Verdict>
        <Verdict is="no">On site in London five days a week.</Verdict>
        <p className="ch-soft">
          Also: “You kept this one.” “Checked before you changed what you look
          for.”
        </p>
      </Part>
      <Part title="Groups with counts">
        <Groups
          group="jobs"
          label="New jobs"
          value={group}
          onChange={setGroup}
          items={[
            { id: "look", label: "Worth a look", count: 8 },
            { id: "open", label: "Not checked", count: 34 },
          ]}
        />
        <Panel group="jobs" value={group} hidden />
      </Part>
      <Part title="State of a fact">
        <div className="stack s">
          <div>
            <Fact is="ok">Checked</Fact>
          </div>
          <div>
            <Fact>Not checked</Fact>
          </div>
          <div>
            <Fact>Language missing</Fact>
          </div>
          <div>
            <Fact is="ask">Ask first</Fact>
          </div>
          <div>
            <Fact is="hid">Hidden</Fact>
          </div>
        </div>
      </Part>
      <Part title="Check this">
        <Look what="Check this: Docker">Python, SQL, PostgreSQL, Docker</Look>
      </Part>
      <Part title="Priority">
        <div>
          <span className="ch-first">First</span>, High, Medium, Low, Last
        </div>
        <p className="ch-soft">Only First stands out.</p>
      </Part>
      <Part title="Ready to send">
        <Lamp />
      </Part>
      <Part title="History">
        <Past
          items={[
            {
              when: "5 December",
              what: "They said no",
              more: "Recorded by you",
            },
            { when: "14 November", what: "You applied" },
          ]}
        />
      </Part>
      <Part title="Status, and the happy end">
        <div className="ch-acts">
          <Mark is="applied" />
          <Mark is="interview" />
          <Mark is="offer" />
          <Mark is="closed" />
        </div>
        <p>
          “You took this job” is written as words, with the flag on the
          building.
        </p>
      </Part>
      <Part title="Something to copy">
        <Code>claude auth login</Code>
      </Part>
      <Part title="An ad, with what is quoted from it">
        <JobText
          title="Integration engineer"
          text={
            "Northwind Data moves the freight data of forty ports.\n\nWhat we look for:\n\n- Three years with Python\n- Kubernetes, or Rust at a senior level\n- German at C1\n- You guide customers as they build large data projects, from the design to the day it runs, and help their own people to keep it running."
          }
          marks={[
            { quote: "Three years with Python", kind: "yes" },
            { quote: "Kubernetes, or Rust", kind: "partly" },
            { quote: "Rust at a senior level", kind: "no" },
            { quote: "German at C1", kind: "unknown" },
            {
              quote:
                "You guide customers as they build large data projects, from the design to the day it runs, and help their own people to keep it running.",
              kind: "yes",
            },
          ]}
        />
      </Part>
    </div>
  );
}
