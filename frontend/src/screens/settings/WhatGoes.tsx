import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, call, onDevice, type Schema } from "../../api/client";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { AT_COMPUTER } from "../../ui/computer";
import { Check } from "../../ui/Field";
import { named, plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Startup } from "../ai/Startup";
import { DETAILS, PROGRAMS, reported, type Provider } from "../ai/programs";
import { StaysOut } from "../profile/StaysOut";
import { EMPLOYMENTS, LEVELS, type About } from "../profile/entry";
import { periodOf } from "../profile/display";
import { placeOf, type Entry } from "../profile/data";
import { groups, type Dates } from "../profile/model";
import { Held } from "./AiParts";
import { linesOf } from "./queries";
import { useSave, type Checks } from "./useYourAi";

type Text = Schema<"Background">;

/** A line of Profile without its number and dash. */
const bare = (text: string) => text.replace(/^\d+ (- )?/, "");

/** The text line by line. What the person wrote can be taken out. */
function Lines({
  lines,
  out,
  onChange,
}: {
  lines: Text["lines"];
  out: Set<string>;
  onChange: (id: string, text: string, checked: boolean) => void;
}) {
  return (
    <div className="ch-note stack s">
      {lines.map(({ text: numbered, id }, index) => {
        const text = bare(numbered);
        if (id)
          return (
            <Check
              key={id}
              checked={!out.has(id)}
              onChange={({ target: { checked } }) => {
                onChange(id, text, checked);
              }}
            >
              {text}
            </Check>
          );
        // An empty line stands before each part and each entry.
        const first = !index || !lines[index - 1]!.text;
        return (
          text && <p key={index}>{first ? <strong>{text}</strong> : text}</p>
        );
      })}
    </div>
  );
}

const JUDGED = { fits: "fits", maybe: "maybe", no_fit: "doesn’t fit" };

/** What goes beside the background, word for word. */
function wishesOf({ looking_for, ruled_out, examples }: Text["beside"]) {
  return {
    wanted: looking_for,
    ruledOut: ruled_out,
    decisions: examples.map(
      ({ title, verdict, decision, reason }) =>
        `${title}: AI said ${JUDGED[verdict]}, you ${decision === "kept" ? "kept it" : "put it aside"}${reason && `: ${reason}`}`,
    ),
  };
}

/** The wishes and decisions beside the ad, with a way back after editing. */
function Wishes({
  wanted,
  ruledOut,
  decisions,
  from,
}: ReturnType<typeof wishesOf> & { from?: string }) {
  const lines = (title: string, items: string[]) =>
    items.length > 0 && (
      <div>
        <strong>{title}</strong>
        <ul>
          {items.map((text, index) => (
            <li className="any" key={index}>
              {text}
            </li>
          ))}
        </ul>
      </div>
    );
  return (
    <>
      <h2 className="ch-sign">What you look for</h2>
      <p>
        This goes as you wrote it, <strong>with the names in it</strong>. A
        company name stays even when it looks like a link, such as Example.org.
        Chai takes out your own name and contacts, and the phone numbers, email
        addresses and links that it recognizes. What you write later goes too,
        including why you put a job aside. Chai does not show it to you again.
        Change what you look for in{" "}
        <a className="ch-link" href={href("preferences", {}, { from })}>
          Preferences
        </a>
        .
      </p>
      <div className="ch-note stack s">
        {lines("I look for", wanted)}
        {lines("I rule out", ruledOut)}
        {lines("Your earlier decisions", decisions)}
        {!wanted.length && !ruledOut.length && !decisions.length && (
          <p>Nothing yet.</p>
        )}
      </div>
    </>
  );
}

/** So many entries that are no jobs are shown at once. */
const FEW = 3;

/** What a yes to an entry confirms, besides its name and dates. */
function Said({ entry }: { entry: Entry }) {
  const level = entry.metadata?.job_level;
  return (
    <>
      {entry.employment && (
        <p>
          {EMPLOYMENTS[entry.employment]}
          {typeof level === "string" && `, ${LEVELS[level as About["level"]]}`}
        </p>
      )}
      {entry.narrative && <p>{entry.narrative}</p>}
      {entry.skills.length > 0 && <p>Skills: {entry.skills.join(", ")}</p>}
    </>
  );
}

/** The words of Profile that would go, and what stays out of them. */
function Told({
  data,
  from,
  out,
  onChange,
  onReviewed,
}: {
  data: Text;
  from?: string;
  onReviewed?: () => void;
  out: Set<string>;
  onChange: (id: string, text: string, checked: boolean) => void;
}) {
  const [all, showAll] = useState(false);
  const byJob = groups(
    data.waiting,
    ({ entry }) => entry.kind === "experience",
  );
  const work = byJob.get(true) ?? [];
  const others = byJob.get(false) ?? [];
  const jobs = work.filter(({ entry }) => entry.needs_check).length;
  // The jobs hold the years, so they come first and are always there.
  const some = !all && others.length > FEW;
  const profileLink = (
    <a className="ch-link" href={href("profile", {}, { from })}>
      Profile
    </a>
  );
  return (
    <>
      {data.waiting.length > 0 && (
        <div className="stack s">
          <p>
            <strong>
              {jobs
                ? `The totals leave out ${plural(jobs, "job")}.`
                : "Not all of your profile goes."}
            </strong>{" "}
            Only you see here what stays out. Once you check it, it can go with
            the next ad and into a CV.
          </p>
          {[...work, ...(some ? [] : others)].map(({ entry, lines }) => (
            <article
              key={entry.id}
              aria-label={entry.title}
              className="stack s any"
            >
              <strong>
                {[
                  entry.title,
                  entry.organization,
                  placeOf(entry),
                  periodOf(entry.dates as Partial<Dates> | null),
                ]
                  .filter(Boolean)
                  .join(", ")}
              </strong>
              {entry.needs_check && <Said entry={entry} />}
              <StaysOut
                entry={entry}
                lines={lines}
                closed={!onReviewed}
                onReviewed={onReviewed}
              />
            </article>
          ))}
          {some && (
            <p>
              Job checks can use {named(others.map(({ entry }) => entry.title))}
              , or lines in them, only after you check them.{" "}
              <TextButton onClick={() => showAll(true)}>
                Show all {others.length}
              </TextButton>
            </p>
          )}
        </div>
      )}
      {!data.lines.length ? (
        <p>Nothing goes from {profileLink} yet.</p>
      ) : (
        <>
          <p>
            This is the text chai sends. Chai leaves out the name and contacts
            from your profile, and the fields with your employers and schools. A
            title or a line goes as you wrote it,{" "}
            <strong>also with a name in it</strong>, and a rare job can tell who
            you are too. <strong>Untick what should not go.</strong> It stays in
            your profile, and an agent or script you connect with a key of its
            own still reads it there. A title you can only change in{" "}
            {profileLink}.
          </p>
          <Lines lines={data.lines} out={out} onChange={onChange} />
        </>
      )}
      <p>
        Later changes to this background, including your country, go too,
        without another question. Check facts a model wrote before they can go.
        Unchanged lines from imports without AI can go unchecked, a job only
        with its employer. All else you have not checked stays out, and so does
        what was changed since then: a changed or moved line by itself,
        otherwise the whole entry.
      </p>
      <p>
        Change your languages in {profileLink}, where you can also set a job’s
        level or mark an internship. The languages in{" "}
        <a className="ch-link" href={href("preferences", {}, { from })}>
          What I look for
        </a>{" "}
        filter ads. Set your country there too. Your background includes
        languages from both lists.
      </p>
      {data.unchecked > 0 && (
        <p>
          Not in it: {plural(data.unchecked, "entry", "entries")} you have not
          checked.{" "}
          <a className="ch-link" href={href("facts", {}, { from })}>
            Check
          </a>
        </p>
      )}
    </>
  );
}

/**
 * The text chai sends with each ad, and which lines stay out of it. Nothing in it changes
 * while it is open.
 */
export default function WhatGoes({
  id,
  account,
  program,
  data: checks,
  from,
  onSaved,
  onClose,
}: {
  id: Provider;
  account: string | null;
  program?: Schema<"AIProgram">;
  data: Checks;
  from?: string;
  onSaved?: () => void;
  onClose: () => void;
}) {
  const { name, company } = PROGRAMS[id];
  const { saving, save } = useSave(checks, () => onSaved?.());
  const [ticks, tick] = useState(new Map<string, boolean>());
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ["background"],
    staleTime: Infinity,
    gcTime: 0,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/career/background", { signal })),
  });
  /** A job check can change line numbers. Keep a tick only for the same words. */
  const keyOf = (id: string, text: string) => `${id}:${bare(text)}`;
  const out = new Set<string>();
  let changed = false;
  for (const { id, text, goes } of data ? [...data.lines, ...data.facts] : []) {
    if (!id) continue;
    const ticked = ticks.get(keyOf(id, text)) ?? goes;
    if (!ticked) out.add(id);
    if (ticked !== goes) changed = true;
  }
  const onChange = (id: string, text: string, checked: boolean) =>
    tick((last) => new Map(last).set(keyOf(id, text), checked));
  return (
    <Over title={`What ${name} gets for each ad`} size="wide" onClose={onClose}>
      <p>
        <strong>
          It goes to {company}, as <bdi>{reported(account)}</bdi>,
        </strong>{" "}
        with each ad that {name} checks. {DETAILS[id].adds} Your employer may
        see what goes through a work account.
      </p>
      <Startup id={id} program={program} />
      {data ? (
        <>
          <Wishes {...wishesOf(data.beside)} from={from} />
          {data.facts.length ? (
            <>
              <h2 className="ch-sign">Facts about me</h2>
              <p>
                Tick your work permit and lowest pay so the agent can spot an ad
                that rules you out. Only ticked lines go. If you change or
                remove one, it stays out until you tick it again.
              </p>
              {data.facts.map(({ id, text }) => (
                <Check
                  key={id}
                  checked={!out.has(id)}
                  onChange={({ target }) => onChange(id, text, target.checked)}
                >
                  <span className="any">{text}</span>
                </Check>
              ))}
            </>
          ) : (
            <a className="ch-link" href={href("writing", {}, { from })}>
              Add your work permit or lowest pay in Facts about me
            </a>
          )}
          <h2 className="ch-sign">Your background</h2>
          <Told
            data={data}
            from={from}
            out={out}
            onChange={onChange}
            onReviewed={from || saving ? undefined : () => void refetch()}
          />
        </>
      ) : isError ? (
        <Trouble
          title="Could not load what goes"
          onRetry={() => void refetch()}
          trying={isFetching}
        >
          Chai did not answer.
        </Trouble>
      ) : (
        <Waiting>Putting together what goes.</Waiting>
      )}
      {changed && onDevice && <p>{AT_COMPUTER}</p>}
      <Held className="foot">
        <TextButton onClick={onClose}>Close</TextButton>
        {data && changed && (
          <Button
            main
            atComputer
            busy={!!saving && "Saving"}
            onClick={() =>
              save({ lines: linesOf(data, out) }, onClose, () => void refetch())
            }
          >
            Save
          </Button>
        )}
      </Held>
    </Over>
  );
}
