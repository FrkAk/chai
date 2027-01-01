import { useState } from "react";
import { building, type Building } from "../art";
import { Adding, Drop } from "../Drop";
import { useDraft } from "../drafts";
import { Fact, Lamp, Mark, Verdict } from "../Marks";
import { Over } from "../Over";
import { Code, CopyButton, Past } from "../Paper";
import { PickedBar, Tick, usePicked } from "../Pick";
import { Brew } from "../Reel";
import { Walkers } from "../Walkers";
import { GoesAndStays, Sheet } from "../Sheet";
import { Slip, useSlip } from "../Slip";
import { LostPage, Trouble } from "../Trouble";
import { Languages, Words } from "../Words";
import { Button, CloseButton, TextButton } from "../Button";
import { Choice, PickOne, Switch } from "../Choice";
import { Check, Day, Field, Input, Month, Select, Textarea } from "../Field";
import { Menu } from "../Menu";
import { Password } from "../Password";
import { Table } from "../Table";
import { Groups, Panel, Tabs } from "../Tabs";
import { Part } from "./Part";

/** Nothing happens: the state is what the page shows. */
const nothing = () => undefined;

/** Names as long as real ones get, one of them a single word. */
const LONG_ROLE =
  "Werkstudent Qualitätssicherung und Prüfstandsautomatisierung (m/w/d)";
const LONG_NAME = "Donaudampfschifffahrtselektrizitätenhauptbetriebswerk GmbH";

const ROWS = [
  {
    id: "long",
    role: LONG_ROLE,
    name: LONG_NAME,
    next: "Ask again, or close it",
  },
  {
    id: "short",
    role: "İş Geliştirme Uzmanı",
    name: "Çağrı Şirketi",
    next: "Send it",
  },
  { id: "third", role: "Data engineer", name: "Kiln & Co", next: "Call today" },
];
const ORDER = ROWS.map((row) => row.id);

/** What the reading parts do that the design does not show. */
export function StatesReading() {
  const picked = usePicked();
  const [group, setGroup] = useState("all");
  const [tab, setTab] = useState("steps");
  return (
    <div className="stack l">
      <Part title="Long names in a table">
        <PickedBar picked={picked}>
          <Button>Close them</Button>
        </PickedBar>
        <Table
          label="Applications"
          columns={[
            { label: "Application", width: "41%" },
            { label: "Status", width: "18%" },
            { label: "Next", width: "28%" },
            { label: "" },
          ]}
        >
          {ROWS.map((row, index) => (
            <tr
              key={row.id}
              className={picked.ids.has(row.id) ? "sel" : undefined}
            >
              <th scope="row">
                <Tick
                  id={row.id}
                  name={row.name}
                  order={ORDER}
                  picked={picked}
                />
                {row.role}
                <br />
                {row.name}
              </th>
              <td>{index ? <Lamp /> : <Mark is="applied" />}</td>
              <td>{row.next}</td>
              <td className="act">
                <Menu
                  name={`More for ${row.name}`}
                  items={[
                    {
                      label: "Open the ad on example.org",
                      href: "https://example.org/",
                    },
                    { label: "Deadline and priority" },
                    {
                      label: "Stamp “Applied”",
                      hint: "The letter is not finished.",
                      disabled: true,
                    },
                    {
                      label: "Delete for good",
                      hint: "With its papers, notes and history. The job stays.",
                      last: true,
                    },
                  ]}
                />
              </td>
            </tr>
          ))}
        </Table>
      </Part>
      <Part title="More groups than fit in a line">
        <Groups
          group="states"
          label="Applications"
          value={group}
          onChange={setGroup}
          items={[
            "All",
            "Not finished",
            "Ready to send",
            "Applied",
            "Interview",
            "Offer",
            "Closed",
            "No longer listed",
            "Put aside",
          ].map((label, index) => ({
            id: label.toLowerCase(),
            label,
            // The last one is not known yet.
            count: index === 8 ? null : index % 3 ? index : 12500,
          }))}
        />
        <Panel group="states" value={group} hidden />
        <Tabs
          group="papers"
          label="Papers"
          value={tab}
          onChange={setTab}
          items={[
            { id: "steps", label: "Steps" },
            { id: "posting", label: "Job ad" },
            { id: "cv", label: "CV" },
            { id: "letter", label: "Letter" },
            { id: "answers", label: "Questions on their form" },
          ]}
        />
        <Panel group="papers" value={tab} hidden />
      </Part>
      <div className="cols doing">
        <Part title="A long reason and a long fact">
          <Verdict is="no">
            They ask for a {LONG_ROLE} on site in Llanfairpwllgwyngyll, and you
            look for work from home.
          </Verdict>
          <div>
            <Fact is="ask">Ask first</Fact>
          </div>
          <Past
            items={[
              { when: "14 November 2026", what: LONG_NAME, more: LONG_ROLE },
            ]}
          />
          <p>
            They ask what you want to earn: EUR 85,000{" "}
            <CopyButton link text="EUR 85,000">
              Copy<span className="unseen"> EUR 85,000</span>
            </CopyButton>
          </p>
          <Code>
            uv run --project /home/deniz/applications/2026/december chai start
          </Code>
        </Part>
        <Part title="A picture that is not there">
          <section className="str" aria-label="Your street">
            <div className="row">
              <button type="button" className="lot" aria-label="Carbon Ledger">
                <img
                  src={building("missing" as Building, "ready", "day")}
                  alt=""
                />
                <span className="name">Carbon Ledger</span>
              </button>
            </div>
          </section>
          <p>The sky, the sign and the list below it stay.</p>
        </Part>
      </div>
    </div>
  );
}

/** The sheets that can lie over this page. */
type OverPage = "ask" | "long" | "side" | null;

/** A form that keeps what was typed when its sheet is closed. */
function Draft({ onClose }: { onClose: () => void }) {
  const note = useDraft("parts:note", { text: "", day: "" });
  return (
    <Over title="Correct details" size="side" onClose={onClose}>
      {Array.from({ length: 8 }, (_, index) => (
        <Field key={index} label={`Line ${index + 1}`}>
          <Input />
        </Field>
      ))}
      <Field label="Your note" hint="Only you see it.">
        <Textarea
          rows={6}
          value={note.value.text}
          onChange={(event) =>
            note.change({ ...note.value, text: event.target.value })
          }
        />
      </Field>
      <div className="foot">
        <TextButton
          onClick={() => {
            note.reset();
            onClose();
          }}
        >
          Throw away
        </TextButton>
        <Button main onClick={onClose}>
          Keep it
        </Button>
      </div>
    </Over>
  );
}

/** What the parts for doing something show while and after they do it. */
export function StatesDoing() {
  const { say } = useSlip();
  const [over, setOver] = useState<OverPage>(null);
  const [busy, setBusy] = useState(true);
  const close = () => setOver(null);
  return (
    <div className="stack l">
      <div className="cols doing">
        <Part title="A button while it works">
          <div className="ch-acts">
            <Button main busy={busy && "Saving"} onClick={() => setBusy(true)}>
              Save
            </Button>
            <Button busy="Deleting">Delete for good</Button>
            <TextButton busy="Taking it back">Undo</TextButton>
          </div>
        </Part>
        <Part title="A button that cannot be pressed">
          <div className="ch-acts">
            <Button disabled>Let chai write it</Button>
            <TextButton disabled>Put aside</TextButton>
            <span>You are offline.</span>
          </div>
        </Part>
        <Part title="A button with a long name">
          <Button>
            Say yes to all 13 of them at once, and hide the ones chai is not
            sure about
          </Button>
        </Part>
        <Part title="Trying again">
          <Trouble title="Could not load your jobs" onRetry={nothing} trying>
            Chai did not answer. Nothing is lost.
          </Trouble>
        </Part>
      </div>
      <Part title="A slip with a long name, and one that did not work">
        <div className="ch-slip">
          <Slip
            text={
              <>
                Put aside{" "}
                <strong>
                  {LONG_ROLE}, {LONG_NAME}
                </strong>
                .
              </>
            }
            actions={[{ label: "Undo", run: nothing }]}
          />
        </div>
        <div className="ch-slip">
          <Slip
            text="Chai did not answer. Nothing was changed."
            onDone={nothing}
          />
        </div>
        <div className="ch-acts">
          <Button
            onClick={() =>
              say({
                text: (
                  <>
                    Put aside <strong>Customer engineer</strong>.
                  </>
                ),
                actions: [
                  {
                    label: "Undo",
                    undo: true,
                    run: () => say({ text: "Taken back." }),
                  },
                ],
              })
            }
          >
            Show a slip
          </Button>
          <Button
            onClick={() =>
              say({
                text: "Lumacare Health could not be changed.",
                stays: "refused",
                actions: [{ label: "Try again", run: nothing }],
              })
            }
          >
            Show one that did not work
          </Button>
          <Button onClick={() => setOver("ask")}>Ask before deleting</Button>
          <Button onClick={() => setOver("long")}>Open a long sheet</Button>
          <Button onClick={() => setOver("side")}>Open a side sheet</Button>
        </div>
      </Part>
      <Part title="A long wait">
        <Brew title="Writing. This takes 2 to 4 minutes">
          You can leave this page. Chai carries on.
        </Brew>
      </Part>
      <LostPage
        title="There is nothing at this address"
        action={
          <a className="ch-btn main" href="#parts-1-reading">
            Go to Street
          </a>
        }
      >
        The link may be old or have a typing mistake.
      </LostPage>
      {over === "ask" && (
        <Over title="Delete for good" onClose={close}>
          <h2 className="ch-sign">Delete {LONG_NAME}?</h2>
          <GoesAndStays
            goes={["1 CV, 2 notes, its history"]}
            stays={["The job"]}
          />
          <Trouble short="Chai did not answer.">Nothing was deleted.</Trouble>
          <div className="foot">
            <Button data-focus="" onClick={close}>
              Close it instead
            </Button>
            <Button busy="Deleting">Delete for good</Button>
          </div>
        </Over>
      )}
      {over === "long" && (
        <Over title={`${LONG_ROLE}, ${LONG_NAME}`} size="slim" onClose={close}>
          {Array.from({ length: 24 }, (_, index) => (
            <p key={index}>
              Paragraph {index + 1}. The ad goes on longer than the window.
            </p>
          ))}
          <div className="foot">
            <Button main onClick={close}>
              I have read it
            </Button>
          </div>
        </Over>
      )}
      {over === "side" && <Draft onClose={close} />}
    </div>
  );
}

/** What the parts for putting something in show when it goes wrong. */
export function StatesPuttingIn() {
  const [places, setPlaces] = useState([
    "Munich",
    "Llanfairpwllgwyngyllgogerychwyrndrobwllllantysiliogogogoch",
  ]);
  const [codes, setCodes] = useState(["en", "tr"]);
  const [day, setDay] = useState<string | null>("");
  const [year, setYear] = useState("21-03");
  const [look, setLook] = useState("computer");
  return (
    <div className="cols putting">
      <div className="stack l">
        <Part title="A field with help and with a mistake">
          <Password
            label="Choose a password"
            hint="At least 10 letters or numbers."
          />
          <Field
            label="Address of the ad"
            error="This site does not let us read its ads."
            hint="Open the ad, copy its text and paste it here."
          >
            <Input defaultValue="https://example.org/jobs/4711" />
          </Field>
          <Field label="Job site">
            <Select disabled>
              <option>Any</option>
            </Select>
          </Field>
          <Check defaultChecked disabled>
            Until now
          </Check>
        </Part>
        <Part title="A day chai cannot read">
          <Field label="They close on" group>
            <Day label="They close on" value={day ?? ""} onChange={setDay} />
          </Field>
          <Field
            label="Start"
            group
            error={
              /^\d{4}/.test(year)
                ? undefined
                : "Write the year with four digits,"
            }
            hint="like 2021."
          >
            <Month label="Start" value={year} onChange={setYear} />
          </Field>
          <Month label="End" value="" onChange={nothing} disabled>
            <Check defaultChecked>Until now</Check>
          </Month>
        </Part>
      </div>
      <div className="stack l">
        <Part title="Long words, and none">
          <Field label="Places" group>
            <Words add="Add a place" value={places} onChange={setPlaces} />
          </Field>
          <Field label="Languages you speak" group>
            <Languages value={codes} onChange={setCodes} />
          </Field>
        </Part>
        <Part title="A choice that cannot be made">
          <Choice
            label="AI"
            value="codex"
            onChange={nothing}
            options={[
              {
                value: "claude",
                label: "Claude Code",
                hint: "It is not installed on this computer.",
                disabled: true,
              },
              { value: "codex", label: "Codex", hint: "By OpenAI" },
            ]}
          />
          <div className="ch-row">
            <span id="off">Check new jobs</span>
            <Switch labelledBy="off" on disabled onChange={nothing} />
          </div>
          <PickOne
            label="Light or dark"
            value={look}
            onChange={setLook}
            options={[
              { value: "computer", label: "Like my device" },
              { value: "light", label: "Light" },
              { value: "dark", label: "Dark" },
            ]}
          />
        </Part>
        <Part title="Who walks the street">
          <Walkers />
        </Part>
      </div>
      <div className="stack l">
        <Part title="A file that is refused">
          <Drop
            title="Drop your CV here"
            hint="One PDF, up to 20 MB"
            rule={{ kinds: [".pdf"], limit: 20 }}
            refused="Chai could not open CV.pdf. It asks for a password."
            onFile={nothing}
          />
          <Adding name="Lebenslauf_und_Zeugnisse_gesammelt_2026_final_neu.pdf" />
        </Part>
        <Part title="A sheet with a long name">
          <Sheet
            title={`${LONG_ROLE}, ${LONG_NAME}`}
            end={<CloseButton onClick={nothing} />}
          >
            <p>{LONG_NAME}</p>
          </Sheet>
        </Part>
      </div>
    </div>
  );
}
