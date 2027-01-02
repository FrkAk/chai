// Names of your work: the titles employers use for it, typed by the person or
// proposed by their own AI. What the person adds becomes searches, or a part of
// What I look for, or both.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { afterRefusal, useAi } from "../../query/ai";
import { isConflict } from "../../query/mutation";
import { usePreferences } from "../../query/preferences";
import { useAnswered } from "../../query/query";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { part } from "../../shell/part";
import { href, navigate, useRoute } from "../../shell/router";
import { Anew } from "../../ui/Anew";
import { Button, TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { forgetDraft, useDraft } from "../../ui/drafts";
import { Check, Field, Input, Select, Textarea } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { formatTime, plural } from "../../ui/format";
import { Brew } from "../../ui/Reel";
import { useSlip } from "../../ui/Slip";
import { NotDone, Trouble, Waiting } from "../../ui/Trouble";
import { PROGRAMS, readyOf } from "../ai/programs";
import { aboutFrom, BEGINS, sectionOf } from "../setup/model";
import { useStartNotice } from "./StartNotice";
import { WithinSearch } from "./WithinSearch";
import { Terms } from "./Terms";
import {
  COUNTRIES,
  countryIn,
  marketName,
  refusal,
  SITES,
  usualCountry,
  type SourceView,
} from "./model";
import {
  linesOf,
  promise,
  rowOf,
  rowsOf,
  sameSearch,
  sourceOf,
  whyNot,
  wishedNames,
  withTitles,
  type Proposal,
  type Row,
  type SearchCity,
} from "./names";
import { useProposal } from "./proposal";
import { useAddRows, useEnd } from "./proposing";
import { useSiteTerms, useSources } from "./queries";
import "./sources.css";

const AskForNames = part(
  () => import("./AskForNames"),
  <Waiting>Opening it</Waiting>,
);

/** What the person chooses from, and what becomes of it. */
interface Picked {
  rows: Row[];
  /** Where chai searches for it. */
  sites: string[];
  /** Whether the titles also go into What I look for. */
  keep: boolean;
  /** Adding them was pressed once: What I look for may have changed by that. */
  begun: boolean;
}
/** What was typed to begin with. */
interface Titles {
  titles: string;
  place: string | SearchCity;
  country: string;
}
/** The searches that typed titles became, also while the titles are changed. */
interface Typed extends Picked {
  from: Titles;
  back?: boolean;
}
/** The draft of the titles, and of the searches they became. */
const TITLES = "names:titles";
const TYPED = "names:typed";
const picked = (rows: Row[]): Picked => ({
  rows,
  sites: ["linkedin", "indeed"],
  keep: true,
  begun: false,
});
/** The searches of typed titles, as nobody changed them yet. */
const typedOf = (from: Titles): Typed => ({
  ...picked(
    linesOf(from.titles).map((query) =>
      rowOf({
        query,
        ...(typeof from.place === "string"
          ? { place: from.place.trim() }
          : { city: from.place, place: from.place.name }),
        country: from.country,
      }),
    ),
  ),
  from,
});
const wordsOf = (picked: Picked) =>
  JSON.stringify([
    picked.sites,
    picked.keep,
    picked.rows.map(({ query, place, country, take, city }) => [
      city,
      query,
      place,
      country,
      take,
    ]),
  ]);

/** In First steps show the saved role lines, visible job titles and current proposals together. */
export function FirstSearches({
  jobs,
  other,
}: {
  jobs: string[];
  other: ReactNode;
}) {
  const wishes = usePreferences();
  const proposal = useProposal();
  const sources = useSources();
  const ready = useAnswered(wishes, proposal, sources);
  if (!ready || !wishes.data)
    return <Waiting>Reading your job titles.</Waiting>;
  const home = wishes.data.settings.city;
  const section = sectionOf(wishes.data, "looking_for");
  const roles =
    section?.items.flatMap(({ text }) =>
      typeof text === "string" && text.startsWith(BEGINS.work)
        ? [text.slice(BEGINS.work.length)]
        : [],
    ) ?? [];
  const wanted = wishedNames({
    ...aboutFrom({}, wishes.data),
    work: roles.join("\n"),
  });
  const country =
    (home ? countryIn(home.country) : wanted.country) ||
    usualCountry(sources.data?.items ?? []);
  const proposed =
    proposal.data?.state === "ready" && !proposal.data.outdated
      ? proposal.data
      : undefined;
  const rows = typedOf({
    titles: [wanted.titles, ...jobs].join("\n"),
    place: home ?? wanted.place,
    country,
  }).rows;
  for (const row of rowsOf(proposed?.searches ?? [])) {
    if (!rows.some((other) => sameSearch(row, other))) rows.push(row);
  }
  if (!rows.length)
    rows.push(
      rowOf({
        country,
        city: home ?? undefined,
        place: home?.name ?? wanted.place,
      }),
    );
  // The city shares a settings version with unrelated choices like reminders.
  const key = `setup:searches:${section?.version}:${home?.id}:${home?.km}:${proposed?.id}`;
  return (
    <FirstRows
      key={key}
      draftKey={key}
      rows={rows}
      proposal={proposed}
      other={other}
    />
  );
}

/** Leave typed edits intact during refreshes and when the person opens the reviewed list. */
function FirstRows({
  draftKey,
  rows,
  proposal,
  other,
}: {
  draftKey: string;
  rows: Row[];
  proposal?: Proposal;
  other: ReactNode;
}) {
  const draft = useDraft(draftKey, { ...picked(rows), keep: false });
  return (
    <div className="names stack">
      <Choose
        setup
        first
        value={draft.value}
        onChange={draft.change}
        onDone={draft.reset}
        proposal={proposal}
        other={other}
      />
    </div>
  );
}

/** The page, at the step it is at. */
export default function Names() {
  /** The first steps send a person here and want them back. */
  const setup = useRoute().query.get("from") === "setup";
  const read = useProposal();
  const proposal = read.data;
  const sources = useSources();
  const wishes = usePreferences();
  const typed = useDraft<Typed | null>(TYPED, null);
  /** The window that asks for names, or shows the text before that. */
  const [asking, setAsking] = useState<"ask" | "look">();

  const step = !proposal
    ? "start"
    : proposal.state === "running"
      ? "working"
      : proposal.searches.length
        ? "choose"
        : "start";
  const home = wishes.data?.settings.city;
  const mine = typed.value;
  const at = mine && !mine.back ? "typed" : step;
  /** Go on with typed titles: with their searches, as they were left. */
  function goOn(from: Titles, anew: boolean) {
    const same = mine && JSON.stringify(mine.from) === JSON.stringify(from);
    if (mine && !same && !anew && wordsOf(mine) !== wordsOf(typedOf(mine.from)))
      return false;
    typed.change(mine && same ? { ...mine, back: false } : typedOf(from));
    return true;
  }
  const upToDate = useAnswered(sources, wishes);
  const known = !read.isPending && upToDate;

  // The button that led here is gone: go on at the top of the step.
  const page = useRef<HTMLDivElement>(null);
  const before = useRef("");
  useEffect(() => {
    if (!known) return;
    if (before.current && before.current !== at) {
      page.current?.focus({ preventScroll: true });
      scrollTo({ top: 0 });
    }
    before.current = at;
  }, [known, at]);

  const failed = proposal?.state === "failed" || proposal?.state === "stopped";
  useEffect(() => {
    void afterRefusal(proposal?.code);
  }, [proposal?.id, proposal?.code]);
  const again = () => setAsking("ask");
  const look = () => setAsking("look");
  const trouble = failed && (
    <NotProposed proposal={proposal} onAsk={again} onLook={look} />
  );
  let inside: ReactNode;
  if (!known) inside = <Waiting>Opening the page</Waiting>;
  else if (mine && at === "typed")
    inside = (
      <Choose
        value={mine}
        onChange={(value) => typed.change({ ...mine, ...value })}
        setup={setup}
        onDone={() => {
          forgetDraft(TITLES);
          typed.reset();
        }}
        other={
          <Button onClick={() => typed.change({ ...mine, back: true })}>
            Back
          </Button>
        }
      />
    );
  else if (read.error && !proposal)
    inside = (
      <Trouble
        title="Could not load the names of your work"
        onRetry={() => void read.refetch()}
        trying={read.isFetching}
      >
        Chai did not answer. Your searches are not affected.
      </Trouble>
    );
  else if (proposal && step === "working")
    inside = <Working proposal={proposal} />;
  else if (proposal && step === "choose")
    inside = (
      <>
        {trouble}
        <Proposed
          key={proposal.searches[0].id}
          proposal={proposal}
          setup={setup}
          old={
            proposal.outdated &&
            !failed && (
              <Before
                what="You changed what you look for or your profile since then."
                onAsk={again}
                onLook={look}
              >
                These names go by what stood there before.
              </Before>
            )
          }
        />
      </>
    );
  else
    inside = (
      <>
        {trouble}
        <Start
          start={{
            ...wishedNames(
              wishes.data
                ? aboutFrom({}, wishes.data)
                : { work: "", place: "" },
            ),
            ...(home && { place: home, country: countryIn(home.country) }),
          }}
          country={usualCountry(sources.data?.items ?? [])}
          quiet={failed}
          onAsk={again}
          onLook={look}
          onTitles={goOn}
          onBack={() => mine && goOn(mine.from, false)}
          before={mine?.from}
        />
      </>
    );
  return (
    <>
      {known && (at === "typed" || proposal !== undefined) && (
        <OldData reads={at === "typed" ? [sources] : [read, sources]} />
      )}
      <Main>
        <div
          className={cx(
            "ch-sheet window",
            (at === "typed" || at === "choose") && "wide",
          )}
        >
          <div className="in">
            <div>
              <a
                className="ch-link"
                href={
                  setup ? href("setup", {}, { step: "jobs" }) : href("sources")
                }
              >
                {setup ? "Back to the first steps" : "Back to the sources"}
              </a>
            </div>
            <h1 className="ch-sign-page">Names of your work</h1>
            <div
              ref={page}
              tabIndex={-1}
              role="group"
              aria-label="Names of your work"
              className="stack l names"
            >
              {inside}
            </div>
          </div>
        </div>
        {asking && (
          <AskForNames
            setup={setup}
            look={asking === "look"}
            onClose={() => setAsking(undefined)}
          />
        )}
      </Main>
    </>
  );
}

/** What stands in the way of new names, and asking again. */
function Before({
  what,
  children,
  onAsk,
  onLook,
}: {
  what: string;
  children: ReactNode;
  onAsk: () => void;
  onLook: () => void;
}) {
  return (
    <div className="ch-trouble ch-row wrap" role="status">
      <span className="grow">
        <strong>{what}</strong> {children}
      </span>
      <TextButton onClick={onLook}>See what goes</TextButton>
      <Button onClick={onAsk}>Ask again</Button>
    </div>
  );
}

/** Why there are no new names. Those of an earlier time are still there. */
function NotProposed({
  proposal,
  ...ways
}: {
  proposal: Proposal;
  onAsk: () => void;
  onLook: () => void;
}) {
  const { what, help } = whyNot(proposal);
  return (
    <Before what={what} {...ways}>
      {help} No search was added.
      {proposal.searches.length > 0 && " The names below are from before."}
    </Before>
  );
}

/** Two ways to the names: the person's own AI, if there is one, and typing. */
function Start({
  start,
  country,
  quiet,
  onAsk,
  onLook,
  onTitles,
  before,
  onBack,
}: {
  start: Titles;
  /** The country most searches use. */
  country: string;
  /** Asking again is offered above already. */
  quiet: boolean;
  onAsk: () => void;
  onLook: () => void;
  /** Go on with these; false if others were changed, unless it is `anew`. */
  onTitles: (typed: Titles, anew: boolean) => boolean;
  /** The titles whose searches are there already, and going back to them. */
  before?: Titles;
  onBack: () => void;
}) {
  const ai = useAi(true);
  const draft = useDraft(TITLES, {
    ...start,
    country: start.country || country,
  });
  const { value } = draft;
  function change(next: Titles) {
    setAsking(false);
    draft.change(next);
  }
  const [tried, setTried] = useState(false);
  const [asking, setAsking] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  if (ai.isPending) return <Waiting>Looking for the AI</Waiting>;
  const ready = ai.data ? readyOf(ai.data) : [];
  const offered = ready.length > 0 && !quiet;
  const titles = linesOf(value.titles);
  return (
    <>
      <p className="lede">
        Employers use many names for the same work. A search for one of them
        misses the jobs under the others.
      </p>
      {offered && (
        <div className="ch-note stack s">
          <div className="ch-lead">AI can propose names</div>
          <p>
            It goes by what you look for and by your profile. You choose which
            names chai searches for.
          </p>
          <div className="ch-acts">
            <Button main onClick={onAsk}>
              Find names of my work
            </Button>
            <TextButton onClick={onLook}>See what goes</TextButton>
          </div>
        </div>
      )}
      <form
        ref={form}
        className="stack"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setTried(true);
          if (titles.length && value.country)
            return setAsking(!onTitles(value, false));
          requestAnimationFrame(() =>
            form.current
              ?.querySelector<HTMLElement>("[aria-invalid='true']")
              ?.focus(),
          );
        }}
      >
        <h2 className="ch-sign">
          {offered ? "Or type them yourself" : "What is your work called?"}
        </h2>
        <Field
          label="Job titles, one per line"
          hint="Each line becomes a search of its own."
          error={tried && !titles.length && "There is no title yet."}
        >
          <Textarea
            rows={4}
            placeholder={
              "Backend engineer\nPlatform engineer\nRobotics engineer"
            }
            value={value.titles}
            onChange={(event) =>
              change({ ...value, titles: event.target.value })
            }
          />
        </Field>
        <div className="cols pair">
          <Field
            label="Place"
            hint="One place, or empty for the whole country. You can change it for each title."
          >
            <Input
              autoComplete="off"
              maxLength={200}
              value={
                typeof value.place === "string" ? value.place : value.place.name
              }
              onChange={({ target: { value: place } }) =>
                change({
                  ...value,
                  place,
                  country: countryIn(place) || value.country,
                })
              }
            />
          </Field>
          <Field
            label="Country"
            error={tried && !value.country && "Choose a country."}
          >
            <Countries
              value={value.country}
              onChange={(country) => change({ ...value, country })}
            />
          </Field>
        </div>
        <WithinSearch
          city={typeof value.place === "string" ? undefined : value.place}
          onChange={(city) =>
            change({
              ...value,
              place:
                city ??
                (typeof value.place === "string"
                  ? value.place
                  : value.place.name),
              country:
                city &&
                (typeof value.place === "string" || value.place.id !== city.id)
                  ? countryIn(city.country) || value.country
                  : value.country,
            })
          }
        />
        {asking && before && (
          <Anew
            was="You changed the searches you had."
            back="Go back to them"
            onBack={() => {
              change(before);
              onBack();
            }}
            anew="Begin with the new titles"
            onAnew={() => onTitles(value, true)}
          />
        )}
        <div className="ch-acts">
          <Button main={!offered} type="submit">
            Go on
          </Button>
        </div>
      </form>
      {ready.length === 0 && (
        <p>
          A harness on the computer chai runs on could also propose names.{" "}
          <a
            className="ch-link"
            href={href("settings", {}, { section: "preparation" })}
          >
            See how
          </a>
        </p>
      )}
    </>
  );
}

/** The countries a search can name. */
function Countries({
  value,
  onChange,
  ...rest
}: {
  value: string;
  onChange: (country: string) => void;
  "aria-label"?: string;
}) {
  return (
    <Select
      value={value}
      onChange={(event) => onChange(event.target.value)}
      {...rest}
    >
      {!value && <option value="">Choose one</option>}
      {COUNTRIES.map(([country, label]) => (
        <option key={country} value={country}>
          {label}
        </option>
      ))}
    </Select>
  );
}

/** The AI is at it: leaving or stopping it. */
function Working({ proposal }: { proposal: Proposal }) {
  const stop = useEnd("stop");
  const { name } = PROGRAMS[proposal.provider];
  return (
    <div className="ch-sheet">
      <div className="in">
        <Brew title={`${name} is looking for names of your work`}>
          It began at {formatTime(proposal.started_at)} and can take up to 5
          minutes. You can leave this page.
        </Brew>
        {stop.error && (
          <NotDone
            error={stop.error}
            what="Not stopped."
            unsure="It may have stopped anyway. Look again in a moment."
          >
            {refusal(stop.error)}
          </NotDone>
        )}
        <div className="ch-acts">
          <Button
            busy={stop.isPending && "Stopping"}
            onClick={() => stop.mutate(proposal.id)}
          >
            Stop
          </Button>
        </div>
      </div>
    </div>
  );
}

/** What the AI proposed. What the person changes in it stays in this browser. */
function Proposed({
  proposal,
  setup,
  old,
}: {
  proposal: Proposal;
  setup: boolean;
  /** Said when the names go by something that changed since. */
  old: ReactNode;
}) {
  const draft = useDraft(
    `names:${proposal.searches[0].id}`,
    picked(rowsOf(proposal.searches)),
  );
  const close = useEnd("close");
  /** Some of them are added already. */
  const some = draft.value.rows.some(({ added }) => added);
  const { say } = useSlip();
  return (
    <>
      {!draft.value.begun && old}
      <Choose
        value={draft.value}
        onChange={draft.change}
        proposal={proposal}
        setup={setup}
        onDone={draft.reset}
        other={
          <TextButton
            busy={close.isPending && "Closing"}
            onClick={() =>
              void close.mutateAsync(proposal.id).then(
                () => {
                  draft.reset();
                  say({ text: `No ${some ? "other " : ""}search was added.` });
                },
                (error) => say({ text: refusal(error), stays: "refused" }),
              )
            }
          >
            {some ? "Leave the rest" : "None of these"}
          </TextButton>
        }
      />
    </>
  );
}

/** The names to look over, what becomes of them, and adding them. */
function Choose({
  value,
  onChange,
  proposal,
  setup,
  first = false,
  onDone,
  other,
}: {
  value: Picked;
  onChange: (value: Picked) => void;
  proposal?: Proposal;
  setup: boolean;
  first?: boolean;
  /** All that was ticked is added. */
  onDone: () => void;
  /** The way that adds nothing. */
  other: ReactNode;
}) {
  const { rows } = value;
  const notice = useStartNotice();
  const { keep } = value;
  const sources = useSources();
  const wishes = usePreferences();
  const terms = useSiteTerms();
  const offline = useOffline();
  const { say } = useSlip();
  const add = useAddRows(proposal?.id);
  const [fresh, setFresh] = useState(-1);
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  const there = rows.map((row) => sourceOf(row, sources.data?.items ?? []));
  const taken = rows.flatMap((row, at) =>
    row.take && row.query.trim() && !row.added && !there[at] ? [at] : [],
  );
  const choices = SITES.filter(
    ([id]) =>
      !["eleman", "kariyer"].includes(id) ||
      (terms.some((site) => site.site === id) &&
        taken.length > 0 &&
        taken.every(
          (at) => rows[at].country === "türkiye" && rows[at].place.trim(),
        )),
  );
  const sites = value.sites.filter((id) => choices.some(([one]) => one === id));
  const missingCountry = taken.some((at) => !rows[at].country);
  // A title that chai searches for already belongs there as well, a paused one does not.
  const looking = first
    ? undefined
    : wishes.data &&
      withTitles(
        wishes.data,
        rows
          .filter(({ take }, at) => there[at]?.enabled ?? take)
          .map(({ query }) => query),
      );
  /** How many searches and how many titles are added. */
  const searches = sites.length ? taken.length : 0;
  const titles = looking?.fits && keep ? looking.count : 0;
  const adds = [
    (searches || !titles) && plural(searches, "search", "searches"),
    titles && plural(titles, "title"),
  ]
    .filter(Boolean)
    .join(" and ");
  const into = `${plural(titles, "title")} ${titles === 1 ? "goes" : "go"} into What I look for.`;
  const kept = `Added ${plural(titles, "title")} to What I look for.`;
  const link = (
    <a className="ch-link" href={href("preferences")}>
      What I look for
    </a>
  );
  const set = (at: number, part: Partial<Row>) =>
    onChange({
      ...value,
      rows: rows.map((row, index) =>
        index === at ? { ...row, ...part } : row,
      ),
    });
  return (
    <>
      <fieldset className="bare stack" disabled={add.isPending}>
        <h2 className="ch-sign">
          {first
            ? "Search job sites"
            : "Which of these should chai search for?"}
        </h2>
        {!sources.data && (
          <Trouble short="Could not load your sources.">
            Chai cannot tell which of these searches you have already.{" "}
            <TextButton
              busy={sources.isFetching && "Trying again"}
              onClick={() => void sources.refetch()}
            >
              Try again
            </TextButton>
          </Trouble>
        )}
        <ul className="bare rows">
          {rows.map((row, at) => (
            <OneName
              key={at}
              row={row}
              source={row.added ? undefined : there[at]}
              fresh={at === fresh}
              onChange={(part) => set(at, part)}
            />
          ))}
        </ul>
        <div>
          <TextButton
            onClick={() => {
              setFresh(rows.length);
              onChange({
                ...value,
                rows: [
                  ...rows,
                  rowOf({
                    place: rows[0].place,
                    city: rows[0].city,
                    country: rows[0].country,
                  }),
                ],
              });
            }}
          >
            Another search
          </TextButton>
        </div>
        {looking && (
          <div>
            <Check
              checked={keep && looking.fits}
              disabled={!looking.fits}
              onChange={() => onChange({ ...value, keep: !keep })}
            >
              <strong>Also put these titles into What I look for</strong>
            </Check>
            <p className="thin">
              {looking.fits ? (
                "With AI turned on, chai then knows that you would do this work too, uses these titles to help choose which ads to check first, and checks again the jobs it has checked before."
              ) : (
                <>
                  One sentence there cannot hold them all. Untick some of them,
                  or make the sentence shorter in {link}.
                </>
              )}
            </p>
            {titles > 0 && (
              <p className="thin any">
                <strong>Chai keeps it like this:</strong> “{looking.sentence}”
              </p>
            )}
          </div>
        )}
        {!wishes.data && (
          <Trouble short="Could not load What I look for.">
            Chai cannot put the titles there now.{" "}
            <TextButton
              busy={wishes.isFetching && "Trying again"}
              onClick={() => void wishes.refetch()}
            >
              Try again
            </TextButton>
          </Trouble>
        )}
        {rows.some((row) => row.city) && (
          <p>
            Chai checks the places after the site sends the ads. Jobs with
            unclear places stay in Jobs.
            {sites.includes("arbeitsagentur") &&
              " Arbeitsagentur gets the distance too."}
          </p>
        )}
        <div className="stack s" role="group" aria-label="Job sites">
          <strong>Job sites</strong>
          {choices.map(([id, label]) => {
            const site = terms.find((one) => one.site === id);
            return (
              <div key={id}>
                <Check
                  checked={sites.includes(id)}
                  onChange={() =>
                    onChange({
                      ...value,
                      sites: choices
                        .map(([one]) => one)
                        .filter((one) => sites.includes(one) !== (one === id)),
                    })
                  }
                >
                  <strong>{label}</strong>
                </Check>
                {site && (
                  <p className="thin">
                    {id === "linkedin"
                      ? "LinkedIn forbids automatic reading. LinkedIn may refuse searches for a while."
                      : site.note}{" "}
                    {site.url && <Terms site={site} />}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </fieldset>
      {add.error && (
        <NotDone
          error={add.error}
          what="Nothing was added."
          unsure={
            <>
              The titles may be in {link} already. Look there before you try
              again.
            </>
          }
        >
          {isConflict(add.error) ? (
            <>
              {link} was changed in another window. Look at it before you try
              again.
            </>
          ) : (
            refusal(add.error)
          )}
        </NotDone>
      )}
      <div className="ch-note">
        <div className="ch-row wrap">
          <div className="grow" role="status">
            <div className="ch-lead">
              {missingCountry && searches
                ? "Choose a country for each search."
                : searches
                  ? promise(searches, sites)
                  : titles
                    ? into
                    : !taken.length
                      ? "Nothing is ticked that chai could add."
                      : looking === null
                        ? "These titles are in What I look for already."
                        : "Choose at least one job site."}
            </div>
            {searches && !terms.length ? (
              "Reload if the site rules do not appear."
            ) : searches ? (
              <>
                {first && notice
                  ? "Chai waits for Start."
                  : (notice ?? "Chai looks there right away.")}{" "}
                {titles ? into : ""}
              </>
            ) : titles ? (
              "No search is added."
            ) : (
              taken.length > 0 &&
              looking === null &&
              "To search for them, choose at least one job site."
            )}
          </div>
          <span className="ch-acts">
            <fieldset className="bare" disabled={add.isPending}>
              {other}
            </fieldset>
            <Button
              main
              disabled={
                !(searches || titles) ||
                (!!searches &&
                  (missingCountry || !sources.data || !terms.length)) ||
                offline
              }
              busy={add.isPending && "Adding"}
              onClick={(event) => {
                // The second press of a double click can come before `isPending`.
                if (event.detail > 1) return;
                const begun = { ...value, begun: true };
                onChange(begun);
                add.mutate(
                  {
                    looking: titles ? looking!.body : undefined,
                    rows,
                    sites,
                    taken: searches ? taken : [],
                    onRows: (rows) => onChange({ ...begun, rows }),
                    onAdded: () => {
                      onDone();
                      say({
                        text: (
                          <>
                            {!!searches && (
                              <>
                                Added {plural(searches, "search", "searches")}.{" "}
                                {notice ?? "Chai looks there now."}{" "}
                              </>
                            )}
                            {!!titles && kept}
                          </>
                        ),
                      });
                      if (here.current)
                        navigate(
                          setup
                            ? href(
                                "setup",
                                {},
                                { step: searches ? "done" : "jobs" },
                              )
                            : href(searches ? "sources" : "preferences"),
                        );
                    },
                  },
                  { onSuccess: (all) => !all && titles && say({ text: kept }) },
                );
              }}
            >
              Add {adds}
            </Button>
          </span>
        </div>
      </div>
    </>
  );
}

/** One search: its words and place, to change, and why it was proposed. */
function OneName({
  row,
  source,
  fresh,
  onChange,
}: {
  row: Row;
  /** chai has this search already. */
  source?: SourceView;
  /** It was asked for just now. */
  fresh: boolean;
  onChange: (part: Partial<Row>) => void;
}) {
  const { query, place, country, remote, because, added, wrong } = row;
  const market = marketName(country);
  if (added)
    return (
      <li>
        <strong className="any">{query}</strong>,{" "}
        {remote ? `from home in ${place || market}` : place || market}
        <br />
        Added.
      </li>
    );
  return (
    <li className="one">
      <Check
        checked={row.take && !source && !!query.trim()}
        disabled={!!source || !query.trim()}
        onChange={(event) => onChange({ take: event.target.checked })}
      >
        <span className="unseen">Search for {query || "this"}</span>
      </Check>
      <Field
        label="Job title"
        error={!source && wrong && `Not added. ${wrong}`}
      >
        <Input
          autoFocus={fresh}
          autoComplete="off"
          maxLength={300}
          value={query}
          onChange={(event) =>
            onChange({ query: event.target.value, wrong: "" })
          }
        />
      </Field>
      {remote ? (
        <Field group label="Place">
          <span className="home any">From home{place && ` in ${place}`}</span>
        </Field>
      ) : (
        <Field label="Place">
          <Input
            autoComplete="off"
            maxLength={200}
            placeholder={`All of ${market}`}
            value={place}
            onChange={(event) =>
              onChange({
                place: event.target.value,
                city: undefined,
                wrong: "",
              })
            }
          />
        </Field>
      )}
      <Field label="Country">
        <Countries
          value={country}
          onChange={(country) => onChange({ country, wrong: "" })}
        />
      </Field>
      {!remote && (
        <WithinSearch
          city={row.city}
          onChange={(city) =>
            onChange({
              city,
              place: city?.name ?? place,
              country:
                city && city.id !== row.city?.id
                  ? countryIn(city.country) || country
                  : country,
              wrong: "",
            })
          }
        />
      )}
      {(because || source) && (
        <p>
          {because}
          {because && source && <br />}
          {source &&
            (source.enabled ? (
              "Chai already looks for this."
            ) : (
              <>
                You have this search, but it is paused.{" "}
                <a
                  className="ch-link"
                  href={href("sources", {}, { source: source.id })}
                >
                  Turn it on
                </a>
              </>
            ))}
        </p>
      )}
    </li>
  );
}
