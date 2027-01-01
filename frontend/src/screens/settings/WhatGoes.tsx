import { useIsFetching, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, call, type Schema } from "../../api/client";
import { shellKeys } from "../../query/shell";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Check } from "../../ui/Field";
import { named, plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Startup } from "../ai/Startup";
import {
  PROGRAMS,
  reported,
  usesOf,
  usesWords,
  type Provider,
} from "../ai/programs";
import { StaysOut } from "../profile/StaysOut";
import { EMPLOYMENTS, LEVELS, type About } from "../profile/entry";
import { periodOf } from "../profile/display";
import { placeOf, type Entry } from "../profile/data";
import { groups, type Dates } from "../profile/model";
import { Held, LookAgain, Sharing } from "./AiParts";
import { permission } from "./queries";
import type { Checks, Chosen, Saving } from "./useYourAi";

type Text = Schema<"Background">;

/** Start alone grants permission. The preview keeps only the lines chosen here. */
interface ReviewText {
  text: Text;
  out: Set<string>;
  tick: (id: string, checked: boolean) => void;
  accept: () => void;
}

/** Settings saves here. First steps can only take the selection back. */
type Decision =
  | {
      saving: Saving;
      review?: never;
      onTick: (key: string, checked: boolean) => void;
      onAgain: (read?: string[], keepTicks?: boolean) => void;
    }
  | { saving?: never; review: ReviewText; onTick?: never; onAgain?: never };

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

/** What stands in the text since the person read it, before they can allow it. */
function New({ now, before }: { now: string[]; before: string[] }) {
  const added = now.filter((text) => !before.includes(text));
  if (!added.length)
    return (
      before.some((text) => !now.includes(text)) && (
        <p>
          <strong>Some lines are gone since you read this.</strong> Nothing new
          goes.
        </p>
      )
    );
  return (
    <div className="ch-note">
      <strong>New since you read this</strong>
      <ul>
        {added.map((text) => (
          <li className="any" key={text}>
            {text}
          </li>
        ))}
      </ul>
    </div>
  );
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

/** What the permission for the job checks lets go, and what it uses. */
function Terms({ id, ai, data }: { id: Provider; ai: Chosen; data: Checks }) {
  const { name } = PROGRAMS[id];
  return (
    <>
      <Startup id={id} program={ai.programs.data?.[id]} />
      <Sharing id={id} ai={ai} />
      <p>
        Each check uses{" "}
        {usesWords(id, usesOf(data, id), ai.programs.data?.[id])} and counts
        toward your plan limit. By itself, chai starts at most{" "}
        {plural(data.daily_limit, "check")} a day. A job you ask for on its page
        is checked past that too. Chai also asks {name} how much of your plan
        you have used.
      </p>
      {ai.unsure && !ai.reading && (
        <p>
          <strong>Chai could not look how it stands now.</strong> Look again
          before you allow it.
        </p>
      )}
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
  all,
  onAll,
  out,
  onChange,
  onReviewed,
}: {
  data: Text;
  from?: string;
  /** Show everything that waits for a check, not only the jobs. */
  all?: boolean;
  onAll: () => void;
  onReviewed?: () => void;
  out: Set<string>;
  onChange: (id: string, text: string, checked: boolean) => void;
}) {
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
              <TextButton onClick={onAll}>Show all {others.length}</TextButton>
            </p>
          )}
        </div>
      )}
      {!data.lines.length ? (
        <p>Nothing goes from {profileLink} yet.</p>
      ) : (
        <>
          <p>
            This is the exact text. Chai leaves out your name, your contacts and
            the fields with your employers and schools. A title or a line goes
            as you wrote it, <strong>also with a name in it</strong>, and a rare
            job can tell who you are too.{" "}
            <strong>Untick what should not go.</strong> It stays in your
            profile, and an agent or script you connect with a key of its own
            still reads it there. A title you can only change in {profileLink}.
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
 * All that goes with a check, who gets it, and the yes to exactly this. Nothing in
 * it changes while it is open: what changed meanwhile is read again first.
 */
export default function WhatGoes({
  id,
  now,
  ai,
  saving: change,
  review,
  round = 1,
  before,
  ticks,
  onTick,
  all,
  onAll,
  onAgain,
  onClose,
}: {
  id: Provider;
  /** The permission as it stands now. */
  now: Checks;
  /** The AI that asks for its permission. Without it, the person has given it. */
  ai?: Chosen;
  /** How often it was read since it opened. */
  round?: number;
  /** What the person read then. */
  before?: string[];
  ticks?: Map<string, boolean>;
  all?: boolean;
  onAll: () => void;
  onClose: () => void;
} & Decision) {
  const { name, company } = PROGRAMS[id];
  // After a conflict the next reading must start with the refreshed settings.
  const refreshing = useIsFetching({ queryKey: shellKeys.matching });
  const [checks] = useState(now);
  const [account] = useState(ai ? ai.account : now.account);
  const [loginVersion] = useState(ai?.loginVersion);
  const [pressed, press] = useState(false);
  const {
    data: fetched,
    isError,
    isFetching,
    refetch,
  } = useQuery({
    enabled: !review,
    queryKey: ["background", round],
    staleTime: Infinity,
    gcTime: 0,
    queryFn: ({ signal }) =>
      call(api.GET("/api/v1/career/background", { signal })),
  });
  const data = review?.text ?? fetched;
  const from = review ? "review" : undefined;
  const { saving, refused } = change ?? {};
  const lost = pressed && refused;
  const reload = lost && refused.code === "choice_changed";
  const old =
    lost ||
    (!saving && now.version !== checks.version) ||
    (!!ai &&
      !ai.reading &&
      (ai.account !== account || ai.loginVersion !== loginVersion));
  // A job check can change line numbers. Keep a tick only for the same
  // record and the same words, including when a new line needs a fresh yes.
  const out = review?.out ?? new Set<string>();
  let changed = false;
  if (!review && data)
    for (const line of [...data.lines, ...data.facts]) {
      const { id, text, goes } = line;
      if (!id) continue;
      const profile = data.lines.includes(line);
      const tick =
        ticks?.get(profile ? id + ":" + bare(text) : id) ??
        (goes && (profile || !ai));
      if (!tick) out.add(id);
      if (tick !== goes) changed = true;
    }
  const agreed = !review && data && permission(data, out);
  const wishes = data && wishesOf(data.beside);
  const read = wishes && [
    ...Object.values(wishes).flat(),
    ...data.facts.map(({ text }) => text),
    ...data.lines.flatMap(({ text }) => bare(text) || []),
  ];
  return (
    <Over title={`What ${name} gets for each ad`} size="wide" onClose={onClose}>
      <p>
        <strong>
          {ai ? "If you allow it, this goes" : "It goes"} to {company}, as{" "}
          <bdi>{reported(account)}</bdi>,
        </strong>{" "}
        with each ad that {name} checks. To end that, take back your permission
        in Settings.
      </p>
      {checks.before_start && (
        <p>
          Your employer may see what goes through a work account.{" "}
          {checks.before_start.reviewed ||
          Object.keys(checks.before_start.sources).length
            ? "Start turns on the sites in Review."
            : "When you start, chai checks the jobs you have and new ones as they come."}
        </p>
      )}
      {ai && <Terms id={id} ai={ai} data={checks} />}
      {wishes ? (
        <>
          {before && <New now={read!} before={before} />}
          <Wishes {...wishes} from={from} />
          {data.facts.length ? (
            <>
              <h2 className="ch-sign">Facts about me</h2>
              <p>
                Tick your work permit and lowest pay so the agent can spot an ad
                that rules you out. Only ticked lines go. If you change or
                remove one, it stays out until you allow it again.
              </p>
              {data.facts.map(({ id, text }) => (
                <Check
                  key={id}
                  checked={!out.has(id)}
                  onChange={({ target: { checked } }) =>
                    review ? review.tick(id, checked) : onTick(id, checked)
                  }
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
            all={all}
            onAll={onAll}
            onChange={(id, text, checked) =>
              review
                ? review.tick(id, checked)
                : onTick(id + ":" + text, checked)
            }
            onReviewed={
              review || old || saving ? undefined : () => onAgain(read, true)
            }
          />
        </>
      ) : isError ? (
        <Trouble
          title="Could not load what goes"
          onRetry={() => void refetch()}
          trying={isFetching}
        >
          Chai did not answer. Read the text before you allow it.
        </Trouble>
      ) : (
        <Waiting>Putting together what goes.</Waiting>
      )}
      {reload ? (
        <p role="alert">{refused.message}</p>
      ) : old ? (
        <p role="alert">
          <strong>
            {lost
              ? "Your change was not saved."
              : "Something changed while you read."}
          </strong>{" "}
          {now.background
            ? "Job checks still have permission to use your background."
            : "Nothing is sent until you allow it."}{" "}
          Read it again first.
        </p>
      ) : (
        !ai &&
        changed && <p>Your ticks count when you press Allow this text.</p>
      )}
      <Held className="foot">
        <TextButton onClick={onClose}>{ai ? "Not now" : "Close"}</TextButton>
        {review ? (
          <Button main onClick={review.accept}>
            Back to review
          </Button>
        ) : reload ? (
          <Button main onClick={() => location.reload()}>
            Load again
          </Button>
        ) : old ? (
          <Button
            main
            key="again"
            busy={!!lost && refreshing > 0 && "Reading settings"}
            onClick={() => onAgain(read ?? before)}
          >
            Read it again
          </Button>
        ) : ai ? (
          ai.unsure && !ai.reading ? (
            <LookAgain ai={ai} />
          ) : (
            agreed && (
              <Button
                main
                busy={
                  saving?.allowed
                    ? "Turning on"
                    : ai.reading && "Looking who it is"
                }
                onClick={() => {
                  press(true);
                  change.save(
                    {
                      enabled: true,
                      allowed: true,
                      provider: id,
                      account,
                      login_version: loginVersion,
                      daily_limit: checks.daily_limit,
                      agreed: { ...agreed, ...usesOf(checks, id) },
                    },
                    onClose,
                  );
                }}
              >
                Allow and turn on
              </Button>
            )
          )
        ) : (
          agreed &&
          changed && (
            <Button
              main
              busy={!!saving?.agreed && "Saving"}
              onClick={() => {
                press(true);
                change.save({ agreed }, onClose);
              }}
            >
              Allow this text
            </Button>
          )
        )}
      </Held>
    </Over>
  );
}
