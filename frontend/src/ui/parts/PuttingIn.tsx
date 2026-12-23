import { useState } from "react";
import { Adding, DropBox } from "../Drop";
import { Trouble } from "../Trouble";

import { Words } from "../Words";
import { Choice, Switch } from "../Choice";
import { Day, Month } from "../Field";
import { Part } from "./Part";

/** Parts for putting something in. */
export function PuttingIn() {
  const [words, setWords] = useState(["English", "Turkish", "German B2"]);
  const [ai, setAi] = useState("claude");
  const [checks, setChecks] = useState(true);
  const [weekly, setWeekly] = useState(false);
  const [since, setSince] = useState("2021-03");
  const [day, setDay] = useState("2027-01-03");
  return (
    <div className="cols putting">
      <div className="stack l">
        <Part title="Short words">
          <Words add="Add a language" value={words} onChange={setWords} />
        </Part>
        <Part title="On or off">
          <div className="ch-row">
            <span id="checks">Check new jobs</span>
            <Switch labelledBy="checks" on={checks} onChange={setChecks} />
          </div>
          <div className="ch-row">
            <span id="weekly">Weekly summary</span>
            <Switch labelledBy="weekly" on={weekly} onChange={setWeekly} />
          </div>
        </Part>
      </div>
      <div className="stack l">
        <Part title="One of several">
          <Choice
            label="AI"
            value={ai}
            onChange={setAi}
            options={[
              { value: "claude", label: "Claude Code", hint: "By Anthropic" },
              { value: "codex", label: "Codex", hint: "By OpenAI" },
              { value: "none", label: "No AI for now" },
            ]}
          />
        </Part>
        <Part title="Month and year">
          <Month label="Start" value={since} onChange={setSince}>
            <span>to</span>
            <strong>now</strong>
          </Month>
          <p className="ch-soft">“I do not know” is one of the months.</p>
        </Part>
        <Part title="Day">
          <Day
            label="Day"
            value={day}
            onChange={(next) => next && setDay(next)}
          />
        </Part>
      </div>
      <div className="stack l">
        <Part title="Drop a file">
          <DropBox title="Drop your CV here" hint="One PDF, up to 20 MB" />
          <DropBox title="Drop your CV here" over />
          <Adding name="CV.pdf" share={0.6} />
          <Trouble short="Portfolio.pdf is too big: 38 MB.">
            The limit is 20 MB.
          </Trouble>
        </Part>
      </div>
    </div>
  );
}
