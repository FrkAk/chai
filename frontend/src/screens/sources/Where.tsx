import {
  Fragment,
  Suspense,
  lazy,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import { loaded } from "../../shell/Broken";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Select } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { formatNumber, plural } from "../../ui/format";
import { listIndex, plainKey } from "../../ui/keys";
import { Over } from "../../ui/Over";
import { Table } from "../../ui/Table";
import { Trouble } from "../../ui/Trouble";
import { Recovery } from "../settings/Recovery";
import { AllChecks } from "./Checks";
import CompanyOffer from "./CompanyOffer";
import { ARBEITNOW_URL } from "./labels";
import {
  INTERVALS,
  commonInterval,
  completeSources,
  intervalOf,
  kindOf,
  slowedBy,
  type SourceView,
} from "./model";
import { NamesOffer } from "./NamesOffer";
import SearchOffer from "./SearchOffer";
import { useStartNotice } from "./StartNotice";
import { useSelection } from "./reviewed";
import { useGate, useKindLabels, useSources } from "./queries";
import { useSourceActions, type SourceActions } from "./useSourceActions";
import { atTime, type Gate } from "./waiting";
import {
  everyWords,
  inOrder,
  lookedInto,
  notStarted,
  pausedSearch,
  overview,
  scheduleWords,
  soFar,
  standing,
  type Standing,
} from "./words";
import "./sources.css";

const Chosen = lazy(() => loaded(() => import("./Chosen")));

const COLUMNS = [
  { label: "Source", width: "38%" },
  { label: "Last check", width: "27%" },
  { label: "So far", width: "22%" },
  { label: "", width: "13%" },
];

/** Nothing is looked into yet: the three ways to begin. */
function None() {
  return (
    <section className="ch-note">
      <div className="stack">
        <div className="ch-lead">Chai does not look anywhere yet</div>
        <div className="ch-acts">
          <a className="ch-btn main" href={href("reviewed")}>
            See the reviewed sources
          </a>
          <a className="ch-btn" href={href("source", {}, { kind: "company" })}>
            Follow a company
          </a>
          <a className="ch-btn" href={href("names")}>
            Search job sites
          </a>
        </div>
      </div>
    </section>
  );
}

/** Asked before one interval for all makes chai look less often anywhere. */
function LessOften({
  slowed,
  of,
  minutes,
  onYes,
  onClose,
}: {
  slowed: number;
  of: number;
  minutes: number;
  onYes: () => void;
  onClose: () => void;
}) {
  const every = scheduleWords({ schedule: { kind: "interval", minutes } });
  return (
    <Over title="Look less often?" size="slim" onClose={onClose}>
      <p>
        <strong>
          {of === 1
            ? "Chai looks into your source more often now."
            : slowed === of
              ? `Chai looks into your ${of} sources more often now.`
              : `Chai looks into ${slowed} of your ${of} sources more often now.`}
        </strong>{" "}
        If it looks only {every}, you see new ads there later. The reviewed
        sources keep their own times.
      </p>
      <div className="foot">
        <TextButton onClick={onClose}>Leave it as it is</TextButton>
        <Button main onClick={onYes}>
          Look {every}
        </Button>
      </div>
    </Over>
  );
}

/** How often chai looks, when it looks next, and all checks at once. */
function Schedule({
  own,
  reviewedRefused,
  complete,
  interval,
  actions: { bulk, collection },
}: {
  /** Without the reviewed ones, which have times of their own. */
  own: SourceView[];
  reviewedRefused: boolean;
  /** Whether the whole list is here, so that all can be changed at once. */
  complete: boolean;
  interval: number | null;
  actions: SourceActions;
}) {
  const offline = useOffline();
  const { on, next, unread } = collection;
  const start = useStartNotice();
  const [slower, setSlower] = useState<number>();
  const running = own.filter(({ enabled }) => enabled);
  const targets = running.filter((source) => source.automatic_collection);
  const known = interval == null || INTERVALS.includes(interval);
  const options = known
    ? INTERVALS
    : [...INTERVALS, interval].sort((a, b) => a - b);
  return (
    <div className="ch-row wrap">
      {own.length ? (
        <span className="ch-date">
          {interval == null ? "Look" : "Look every"}{" "}
          <Select
            aria-label="How often"
            value={interval ?? "mixed"}
            disabled={!complete || offline || bulk.pending}
            onChange={({ target }) => {
              const minutes = Number(target.value);
              if (slowedBy(running, minutes).length) setSlower(minutes);
              else bulk.run(own, minutes);
            }}
          >
            {interval == null && (
              <option value="mixed" disabled>
                at different times
              </option>
            )}
            {options.map((minutes) => (
              <option key={minutes} value={minutes}>
                {interval == null && "every "}
                {everyWords(minutes)}
              </option>
            ))}
          </Select>
        </span>
      ) : complete && !start && !reviewedRefused ? (
        <span>Chai checks reviewed sources at their own times.</span>
      ) : null}
      {slower && (
        <LessOften
          slowed={slowedBy(running, slower).length}
          of={running.length}
          minutes={slower}
          onYes={() => {
            setSlower(undefined);
            bulk.run(own, slower);
          }}
          onClose={() => setSlower(undefined)}
        />
      )}
      <span className="ch-acts">
        {on === false ? (
          <strong>All checks are paused</strong>
        ) : on ? (
          (collection.hasEnabledSources && start) ||
          (next && <span>Next check {atTime(next)}</span>)
        ) : (
          unread && <span>Could not load when chai looks next</span>
        )}
        {own.length > 0 && (
          <Button
            disabled={!complete || offline || !targets.length}
            busy={bulk.pending && "Starting"}
            onClick={() => bulk.run(targets)}
          >
            Check all now
          </Button>
        )}
        {on !== undefined && (
          <Button
            disabled={offline}
            busy={collection.pending && (on ? "Pausing" : "Going on")}
            onClick={(event) => {
              // The second press of a double click would take back the first.
              if (event.detail < 2) collection.toggle();
            }}
          >
            {on ? "Pause all" : "Go on"}
          </Button>
        )}
      </span>
    </div>
  );
}

/** One source: what it looks into, how it stands, and the way to its sheet. */
function Row({
  source,
  is,
  labels,
  apart,
  open,
  actions,
  onOpen,
}: {
  source: SourceView;
  is: Standing;
  labels: Record<string, string>;
  /** It has another schedule than the one above the list. */
  apart: boolean;
  open: boolean;
  actions: SourceActions;
  onOpen: () => void;
}) {
  const offline = useOffline();
  const run = source.last_run?.id;
  const { collection, stopping } = actions;
  const troubled = is.is === "failed" || is.is === "unable";
  const stops = is.is === "checking" && typeof run === "string";
  const held = is.is === "held";
  const name = source.managed ? `Reviewed: ${source.name}` : source.name;
  return (
    <tr data-source={source.id}>
      <th scope="row">
        {stops || held ? (
          <button type="button" className="name-only" onClick={onOpen}>
            {name}
          </button>
        ) : (
          <span>{name}</span>
        )}
        <br />
        <span className="thin">
          {kindOf(source) === "arbeitnow" && (
            <a href={ARBEITNOW_URL} target="_blank" rel="noreferrer">
              Arbeitnow
            </a>
          )}
          {lookedInto(source, labels)}
          {apart && !source.access_refused && `, ${scheduleWords(source)}`}
        </span>
      </th>
      <td data-name={COLUMNS[1].label}>
        {troubled ? <strong>{is.line}</strong> : is.line}
      </td>
      <td data-name={COLUMNS[2].label}>{soFar(source.counts) || <br />}</td>
      <td className="act">
        {stops ? (
          <Button
            aria-label={`Stop checking ${source.name}`}
            disabled={offline || (!!stopping && stopping !== run)}
            busy={stopping === run && "Stopping"}
            onClick={() => actions.stop(run, source.name)}
          >
            Stop
          </Button>
        ) : held ? (
          <Button
            aria-label="Go on with all checks"
            disabled={offline}
            busy={collection.pending && "Going on"}
            onClick={collection.toggle}
          >
            Go on
          </Button>
        ) : (
          <Button
            aria-label={
              troubled ? `Why? ${source.name}` : `More about ${source.name}`
            }
            aria-expanded={open}
            onClick={onOpen}
          >
            {troubled ? "Why?" : "More"}
          </Button>
        )}
      </td>
    </tr>
  );
}

/** Rows that are not here yet, so that the page keeps its shape. */
function Ghosts() {
  return [0, 1, 2, 3].map((row) => (
    <tr key={row} aria-hidden="true">
      <td>
        <i className="ghost" />
        <i className="ghost" />
      </td>
      <td>
        <i className="ghost" />
      </td>
      <td>
        <i className="ghost" />
      </td>
      <td className="act" />
    </tr>
  ));
}

/** The list, with the chosen source beside it or, on a phone, below it. */
function List({
  sources,
  gate,
  interval,
  actions,
}: {
  sources: SourceView[];
  gate: Gate;
  interval: number | null;
  actions: SourceActions;
}) {
  const labels = useKindLabels();
  const [allChecks, setAllChecks] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const beside = useRef<HTMLDivElement>(null);
  const ordered = inOrder(sources);
  const searches = ordered.filter((source) => kindOf(source) === "search");
  const others = ordered.filter((source) => kindOf(source) !== "search");
  const rows = [...searches, ...others].map((source) => ({
    source,
    is: standing(source, gate),
  }));
  // The one the address names is open from the start, or one that needs a
  // look. It stays when it is mended.
  const { query } = useRoute();
  const named = query.get("source") ?? query.get("edit") ?? query.get("copy");
  const [chosen, setChosen] = useState<{ id?: string; asked?: true }>(() => ({
    id: named ?? rows.find(({ is }) => is.is === "failed")?.source.id,
    // The form of a source leads back to it.
    asked: query.has("source") || undefined,
  }));
  const open = rows.find(({ source }) => source.id === chosen.id);

  // Nobody waits for a source once it is opened.
  useEffect(() => void import("./Chosen").catch(() => {}), []);

  // Who asked for it reads on there, also where it stands below the list.
  useEffect(() => {
    const sheet = beside.current;
    if (!chosen.asked || !sheet) return;
    // The page takes the focus as it opens, and this comes after it.
    const frame = requestAnimationFrame(() => {
      sheet.focus({ preventScroll: true });
      const { top } = sheet.getBoundingClientRect();
      const { scrollPaddingTop } = getComputedStyle(document.documentElement);
      if (top < (parseFloat(scrollPaddingTop) || 0) || top > innerHeight / 2)
        sheet.scrollIntoView({ block: "start" });
    });
    return () => cancelAnimationFrame(frame);
  }, [chosen]);

  /** The control at the end of a row. */
  const control = (id?: string) =>
    box.current?.querySelector<HTMLElement>(
      `[data-source="${CSS.escape(id ?? "")}"] .act button`,
    );
  /** Close the sheet, with the focus back in its row. */
  function close() {
    control(chosen.id)?.focus();
    setChosen({});
  }

  /** j and k move, e edits, c checks and p pauses, as in every list. */
  function onKeyDown(event: KeyboardEvent) {
    if (event.defaultPrevented) return;
    const target = event.target as HTMLElement;
    if (event.key === "Escape" && beside.current?.contains(target))
      return close();
    const key = plainKey(event.nativeEvent);
    // The arrows scroll a sheet; only the letters reach the list from there.
    if (!key || (key.length > 1 && beside.current?.contains(target))) return;
    const id =
      target.closest<HTMLElement>("[data-source]")?.dataset.source ?? chosen.id;
    const at = rows.findIndex(({ source }) => source.id === id);
    const next = listIndex(key, at, rows.length);
    if (next !== null) {
      event.preventDefault();
      control(rows[next].source.id)?.focus();
      return;
    }
    const source = rows[at]?.source;
    if (!source || source.managed) return;
    // Show the address or terms before the first visit.
    const show =
      notStarted(source) || pausedSearch(source)
        ? () => setChosen({ id: source.id, asked: true })
        : null;
    const run = {
      e: () => (location.hash = href("source", {}, { edit: source.id })),
      c: show ?? (() => actions.check(source)),
      p: show ?? (() => actions.toggle(source)),
    }[key.toLowerCase()];
    if (!run) return;
    event.preventDefault();
    run();
  }

  return (
    <div
      ref={box}
      className={open ? "cols looks open" : "cols looks"}
      role="group"
      aria-label="Sources"
      aria-keyshortcuts="J K E C P"
      onKeyDown={onKeyDown}
    >
      <div>
        <Table label="Your sources" columns={COLUMNS}>
          {rows.map(({ source, is }, index) => (
            <Fragment key={source.id}>
              {searches.length > 0 &&
                (index === 0 || index === searches.length) && (
                  <tr className="grp">
                    <th scope="colgroup" colSpan={COLUMNS.length}>
                      {index === 0 ? (
                        <div className="ch-row wrap">
                          Job site searches
                          <a className="ch-link" href={href("names")}>
                            New search
                          </a>
                        </div>
                      ) : (
                        "Other sources"
                      )}
                    </th>
                  </tr>
                )}
              <Row
                source={source}
                is={is}
                labels={labels}
                apart={
                  interval == null || intervalOf(source.schedule) !== interval
                }
                open={source.id === chosen.id}
                actions={actions}
                onOpen={() => setChosen({ id: source.id, asked: true })}
              />
            </Fragment>
          ))}
        </Table>
      </div>
      {open && (
        <div ref={beside} className="chosen stays" tabIndex={-1}>
          <Suspense>
            <Chosen
              key={open.source.id}
              {...open}
              actions={actions}
              onClose={close}
            />
          </Suspense>
        </div>
      )}
      <div>
        <TextButton onClick={() => setAllChecks(true)}>
          See the last checks of all sources
        </TextButton>
      </div>
      {allChecks && (
        <AllChecks actions={actions} onClose={() => setAllChecks(false)} />
      )}
    </div>
  );
}

/** Show an update on the first visit to Sources in this browser. */
function NewSources() {
  const { data } = useSelection();
  const [seen] = useState(() => {
    try {
      return localStorage.getItem("chai-reviewed-seen");
    } catch {
      return null;
    }
  });
  const added = data?.confirmed?.added;
  const notice =
    added && data
      ? `${data.generation}/${data.confirmation_version}/${data.directory_revision}`
      : null;
  useEffect(() => {
    if (notice) {
      try {
        localStorage.setItem("chai-reviewed-seen", notice);
      } catch {
        /* Show it again if storage is unavailable. */
      }
    }
  }, [notice]);
  if (!data) return null;
  if (
    !data.selection &&
    !data.confirmation_version &&
    !data.yours &&
    !data.suggested
  )
    return (
      <p>
        <a className="ch-link" href={href("reviewed")}>
          Choose a place
        </a>{" "}
        for the reviewed sources.
      </p>
    );
  if (!added || notice === seen) return null;
  return (
    <p>
      Chai added {plural(added, "reviewed source")}.{" "}
      <a className="ch-link" href={href("reviewed")}>
        Change the list
      </a>
    </p>
  );
}

/** Where jobs come from: each source, whether it works, and what to do. */
export default function Where() {
  const sources = useSources();
  const actions = useSourceActions();
  const list = sources.data?.items ?? [];
  const total = sources.data?.total;
  const whole = completeSources(list, total);
  const complete = sources.isSuccess && whole;
  const own = list.filter((source) => !source.managed);
  const interval = whole ? commonInterval(own) : null;
  // Why something waits or was paused is asked only when it is shown.
  const gate = useGate(
    list.some(
      ({ managed, enabled, last_run }) =>
        !enabled || (managed && last_run?.state === "queued"),
    ),
  );
  const none = total === 0;
  const failed = sources.isError && !sources.data;
  return (
    <>
      {sources.data && <OldData reads={[sources, ...gate.reads]} />}
      <Main>
        <div className="stack l">
          <div>
            <a className="ch-link" href={href("jobs")}>
              Back to Jobs
            </a>
          </div>
          <div className="ch-row wrap">
            <h1 className="ch-sign-page">Where jobs come from</h1>
            {!none && (
              <span className="ch-acts source-ways">
                <a className="ch-btn main" href={href("source")}>
                  Add a source
                </a>
                <a className="ch-btn" href={href("reviewed")}>
                  Reviewed sources
                </a>
                <a className="ch-btn" href={href("names")}>
                  Search job sites
                </a>
              </span>
            )}
          </div>
          <SearchOffer />
          {sources.data &&
            (!whole ||
              list.some((s) => s.kind === "career_ops" && s.enabled)) && (
              <CompanyOffer />
            )}
          <Recovery on="sources" />
          <NamesOffer />
          <NewSources />
          {none ? (
            <None />
          ) : failed ? (
            <Trouble
              title="Could not load your sources"
              onRetry={() => void sources.refetch()}
              trying={sources.isFetching}
            >
              Chai did not answer. Nothing is lost. Check that chai is still
              running, then try again.
            </Trouble>
          ) : (
            <>
              <div className="ch-trouble">
                <strong className="band" role="status">
                  {sources.isPending
                    ? "Loading your sources."
                    : whole
                      ? overview(list, gate)
                      : `${formatNumber(list.length)} of ${formatNumber(total)} sources are shown.`}
                </strong>
                {sources.data && !whole && (
                  <p>
                    To change all of them at once, chai needs the whole list.
                  </p>
                )}
              </div>
              {sources.data ? (
                <>
                  <Schedule
                    own={own}
                    reviewedRefused={list.some(
                      (source) => source.managed && source.access_refused,
                    )}
                    complete={complete}
                    interval={interval}
                    actions={actions}
                  />
                  <List
                    sources={list}
                    gate={gate}
                    interval={interval}
                    actions={actions}
                  />
                </>
              ) : (
                <>
                  <div className="soon" />
                  <Table label="Your sources" columns={COLUMNS}>
                    <Ghosts />
                  </Table>
                </>
              )}
            </>
          )}
        </div>
      </Main>
    </>
  );
}
