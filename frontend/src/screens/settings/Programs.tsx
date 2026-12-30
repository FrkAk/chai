import {
  useState,
  type FormEvent,
  type MouseEvent,
  type ReactNode,
} from "react";
import {
  useDecideRule,
  usePreferences,
  type Section,
} from "../../query/preferences";
import { useWorkspaceInfo } from "../../query/workspace";
import { onceGone } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { Field, Input } from "../../ui/Field";
import { ago, dayName } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Code } from "../../ui/Paper";
import { useSlip } from "../../ui/Slip";
import { Panel, Tabs } from "../../ui/Tabs";
import { NotDone, Trouble, Waiting } from "../../ui/Trouble";
import { Sentences } from "../preferences/Sentences";
import { itemName, removed } from "../preferences/model";
import {
  refusedBy,
  useStatements,
  type Refused,
} from "../preferences/useStatements";
import "../preferences/preferences.css";
import {
  ACCESS,
  CLIENT_CHECK,
  CLIENTS,
  connectSnippet,
  exportLines,
  FIRST_SESSION,
  keyWords,
  type ClientId,
  type TokenKind,
} from "./model";
import {
  useCreateToken,
  useRevokeToken,
  useSkills,
  useTokens,
  type TokenRow,
} from "./queries";

/** How long a new key works. */
const DAYS = 30;

/** A part of the page under its sign. */
function Part({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="stack" aria-labelledby={id}>
      <h2 className="ch-sign" id={id}>
        {title}
      </h2>
      {children}
    </section>
  );
}

/** A new key: its name and what it may do. Then it is shown this once. */
function NewKey({ origin, onClose }: { origin: string; onClose: () => void }) {
  const create = useCreateToken();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<TokenKind>("agent");
  const [sent, setSent] = useState(false);
  const made = create.data;
  if (made?.token)
    return (
      <Over key="copy" title="Copy your key" onClose={onClose}>
        <h2 className="ch-sign">Copy it now</h2>
        <p>
          Chai shows the key only this once. Paste what you copy into your shell
          file, then open a new terminal.
        </p>
        <Code>{exportLines(origin, made.token)}</Code>
        <p className="ends">It works until {dayName(made.expires_at)}.</p>
        <div className="foot">
          <span />
          <Button main onClick={onClose}>
            I have copied it
          </Button>
        </div>
      </Over>
    );
  /** Make it once it has a name. */
  function make(event: FormEvent) {
    event.preventDefault();
    setSent(true);
    if (!name.trim() || create.isPending) return;
    create.mutate({ name: name.trim(), kind, expires_in_days: DAYS });
  }
  return (
    <Over key="new" title="New key for an agent or script" onClose={onClose}>
      <form className="stack" noValidate onSubmit={make}>
        <Field
          label="Name"
          error={sent && !name.trim() && "Give the key a name."}
        >
          <Input
            data-focus=""
            maxLength={120}
            autoComplete="off"
            placeholder="Claude Code on my laptop"
            value={name}
            onChange={({ target }) => setName(target.value)}
          />
        </Field>
        <Choice<TokenKind>
          label="What it may do"
          value={kind}
          onChange={setKind}
          options={(Object.keys(ACCESS) as TokenKind[]).map((value) => ({
            value,
            ...ACCESS[value],
          }))}
        />
        <p>
          A connected agent or script can read your contact details, facts,
          notes and papers. Your harness may send what the agent reads to its AI
          provider.
        </p>
        {create.isError && (
          <Trouble short="Chai did not show a key.">
            {create.error.message} Look in the list whether it is there before
            you make another.
          </Trouble>
        )}
        <div className="foot">
          <TextButton onClick={onClose}>Cancel</TextButton>
          <Button main type="submit" busy={create.isPending && "Making it"}>
            Make a key
          </Button>
        </div>
      </form>
    </Over>
  );
}

/** Take a key back, once it is asked. */
function TakeBack({ row, onClose }: { row: TokenRow; onClose: () => void }) {
  const { say } = useSlip();
  const revoke = useRevokeToken();
  return (
    <Over title="Take a key back" size="slim" onClose={onClose}>
      <h2 className="ch-sign">Take back “{row.name}”?</h2>
      <p>The agent or script loses access at once. What it wrote stays.</p>
      {revoke.isError && (
        <NotDone
          error={revoke.error}
          what="It still works."
          unsure="It may be done already. Look at the list before you try again."
        >
          {revoke.error.message}
        </NotDone>
      )}
      <div className="foot">
        <Button onClick={onClose}>Keep it</Button>
        <Button
          busy={revoke.isPending && "Taking it back"}
          onClick={() =>
            revoke.mutate(row.id, {
              onSuccess: () => {
                say({
                  text: (
                    <>
                      Took back <strong>“{row.name}”</strong>.
                    </>
                  ),
                });
                onClose();
              },
            })
          }
        >
          Take it back
        </Button>
      </div>
    </Over>
  );
}

/** The keys that were made, and a new one. */
function Keys({ origin }: { origin: string }) {
  const keys = useTokens();
  const [sheet, setSheet] = useState<TokenRow | "new">();
  return (
    <>
      {keys.data ? (
        keys.data.length > 0 && (
          <div className="ch-rows" role="list" aria-label="Keys">
            {keys.data.map((row) => (
              <div key={row.id} role="listitem">
                <div className="ch-row">
                  <div className="grow">
                    <strong className="any">{row.name}</strong>
                    <br />
                    {keyWords(row)}
                    <span className="ends">
                      {row.state === "active"
                        ? `. Works until ${dayName(row.expires_at)}`
                        : row.state === "expired"
                          ? `. Ended on ${dayName(row.expires_at)}`
                          : ". Ended when the data was replaced"}
                    </span>
                  </div>
                  <TextButton
                    aria-label={`Take it back: ${row.name}`}
                    onClick={() => setSheet(row)}
                  >
                    Take it back
                  </TextButton>
                </div>
              </div>
            ))}
          </div>
        )
      ) : keys.isError ? (
        <Trouble
          title="Could not load your keys"
          onRetry={() => void keys.refetch()}
          trying={keys.isFetching}
        >
          Chai did not answer. The keys go on working.
        </Trouble>
      ) : (
        <Waiting>Loading your keys.</Waiting>
      )}
      <div className="ch-acts">
        <Button onClick={() => setSheet("new")}>New key</Button>
      </div>
      {sheet === "new" ? (
        <NewKey origin={origin} onClose={() => setSheet(undefined)} />
      ) : (
        sheet && <TakeBack row={sheet} onClose={() => setSheet(undefined)} />
      )}
    </>
  );
}

/** What the program's own instructions let a person ask it. */
function MoreToAsk() {
  const skills = useSkills();
  return (
    <details className="tucked">
      <summary>What else you can ask</summary>
      {skills.data ? (
        <div className="ch-rows" role="list" aria-label="What else you can ask">
          {skills.data.map(({ name, title, summary, example }) => (
            <div key={name} role="listitem">
              <strong>{title || name}</strong>
              {summary && <p>{summary}</p>}
              {example && <p>“{example}”</p>}
            </div>
          ))}
        </div>
      ) : skills.isError ? (
        <Trouble
          title="Could not load the list"
          onRetry={() => void skills.refetch()}
          trying={skills.isFetching}
        >
          Chai did not answer. Your agents can still use chai.
        </Trouble>
      ) : (
        <p>Loading the list.</p>
      )}
    </details>
  );
}

/** Rules that programs wrote. None of them holds before the person accepts it. */
function WaitingRules({
  section,
  statements,
}: {
  section: Section;
  statements: ReturnType<typeof useStatements>;
}) {
  const { say } = useSlip();
  const decide = useDecideRule();
  const waiting = section.waiting ?? [];
  if (!waiting.length) return null;
  const sayNo = ({ what, help }: Refused) =>
    say({ text: `${what} ${help}`, stays: "refused" });

  /** Accept or remove one; the focus goes on to the next button. */
  async function answer(text: string, accept: boolean, event: MouseEvent) {
    // The second press of a double click would answer the same or the next one.
    if (decide.isPending || event.detail > 1) return;
    const pressed = event.currentTarget;
    const rules = pressed.closest("section");
    const name = <strong>“{itemName(text, 32)}”</strong>;
    try {
      await decide.mutateAsync({
        expected_version: section.version,
        text,
        accept,
      });
    } catch (error) {
      return sayNo(refusedBy(error));
    }
    onceGone(pressed, () => rules?.querySelector("button")?.focus());
    say({
      text: accept ? (
        <>Accepted {name}. Your agents follow it now.</>
      ) : (
        <>Removed {name}.</>
      ),
      actions: accept
        ? [
            {
              label: "Undo",
              undo: true,
              run: () =>
                void statements
                  .change("working_with_me", (items) =>
                    removed(items, items.length - 1, text),
                  )
                  .then((no) => no && sayNo(no)),
            },
          ]
        : undefined,
    });
  }

  return (
    <div className="stack s">
      <p>
        Your agents suggest these. They follow one only after you accept it.
      </p>
      <div className="ch-rows" role="list" aria-label="Rules that wait for you">
        {waiting.map(({ text, by, at }) => (
          <div className="stack s" role="listitem" key={text}>
            <span className="any">
              {text}
              <br />
              <span className="ch-soft">
                {by.replace(/^agent:/, "")}, {ago(at)}
              </span>
            </span>
            <div className="ch-acts">
              <Button
                aria-label={`Accept “${itemName(text)}”`}
                onClick={(event) => void answer(text, true, event)}
              >
                Accept
              </Button>
              <TextButton
                aria-label={`Remove “${itemName(text)}”`}
                onClick={(event) => void answer(text, false, event)}
              >
                Remove
              </TextButton>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** What every program that works in chai has to follow. */
function Rules() {
  const preferences = usePreferences();
  const sections = preferences.data?.sections ?? [];
  const statements = useStatements(sections);
  const rules = sections.find(({ section }) => section === "working_with_me");
  if (rules)
    return (
      <Sentences name="working_with_me" statements={statements}>
        <WaitingRules section={rules} statements={statements} />
      </Sentences>
    );
  return (
    preferences.isError && (
      <Trouble
        title="Could not load your rules"
        onRetry={() => void preferences.refetch()}
        trying={preferences.isFetching}
      >
        Nothing is lost. The agents go on following them.
      </Trouble>
    )
  );
}

/** Letting a program work inside chai, in four steps, and its rules. */
export default function Programs() {
  const info = useWorkspaceInfo().data;
  const reads = [useTokens(), usePreferences()];
  const origin = info?.origin || location.origin;
  const address = exportLines(origin);
  const [client, setClient] = useState<ClientId>("claude");
  return (
    <>
      <OldData reads={reads} />
      <p className="lede">
        Connect a harness, such as Claude Code or Codex, or a script. You do not
        need this to use chai.
      </p>
      <Part id="key" title="1. Make a key">
        <Keys origin={origin} />
      </Part>
      <Part id="shell" title="2. Put it in your shell">
        <p>
          Paste the text from “Copy your key” into your shell file, then open a
          new terminal.
        </p>
        <p>
          If you closed the sheet without copying, press “Take it back” beside
          that key, then “New key”.
        </p>
        {address && (
          <>
            <p>You can copy the address again here.</p>
            <Code>{address}</Code>
          </>
        )}
      </Part>
      <Part id="add" title="3. Add chai to the harness">
        <Tabs<ClientId>
          group="client"
          label="Harness"
          value={client}
          onChange={setClient}
          items={[...CLIENTS]}
        />
        <Panel group="client" value={client} className="stack">
          <Code>{connectSnippet(client, origin)}</Code>
          <p className="client-check">{CLIENT_CHECK[client]}</p>
        </Panel>
        <p>
          A script uses the same key at{" "}
          <code>{origin.replace(/\/+$/, "")}/api/v1</code>.{" "}
          <a
            className="ch-link"
            href="/api/docs"
            target="_blank"
            rel="noreferrer"
          >
            What it can do there
          </a>
        </p>
      </Part>
      <Part id="ask" title="4. Try asking">
        <div className="ch-rows" role="list" aria-label="Try asking">
          {FIRST_SESSION.map(({ prompt, result }) => (
            <div key={prompt} role="listitem">
              <p>
                “{prompt}”<span className="ch-soft"> {result}</span>
              </p>
            </div>
          ))}
        </div>
        <MoreToAsk />
      </Part>
      <Rules />
    </>
  );
}
