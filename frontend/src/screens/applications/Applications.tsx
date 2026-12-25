import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href, navigate, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { today } from "../../ui/days";
import { Field, Input, OneOf, Select } from "../../ui/Field";
import { formatNumber, plural } from "../../ui/format";
import { listIndex, plainKey } from "../../ui/keys";
import { useChoice } from "../../ui/look";
import { Menu } from "../../ui/Menu";
import { PickedBar, usePicked } from "../../ui/Pick";
import { useSlip } from "../../ui/Slip";
import { Groups, Panel } from "../../ui/Tabs";
import { Trouble, Waiting } from "../../ui/Trouble";
import { useLocalDay } from "../../ui/useLocalDay";
import { sourceName } from "../sources/labels";
import { rememberList } from "./back";
import { useChanges } from "./changes";
import {
  ChangedApplication,
  PAGE,
  useApplicationList,
  useStageCounts,
  type ApplicationRow,
} from "./data";
import {
  DEADLINES,
  everything,
  filterCount,
  readFilters,
  unfiltered,
  writeFilters,
  type Filters,
} from "./filters";
import { useRowFocus } from "./focus";
import { Going, PERIODS } from "./Going";
import {
  canAll,
  canAnswer,
  canNoReply,
  reopened,
  SORTS,
  sortRows,
  STAGE_FILTERS,
  tabCount,
  type SortKey,
} from "./list";
import { Rows, type RowActions } from "./Rows";
import type { SlipName } from "./Asking";
import { AppSlip, SetPriority } from "./Slips";
import { EndTogether } from "./stamps";
import { ENDS, nameOf, PRIORITIES, STAGE_NAMES } from "./words";
import "./list.css";

/** Street as buildings or as this list. The choice stays. */
function View() {
  const [only, setOnly] = useChoice("list-only");
  const { say } = useSlip();
  return (
    <PickOne
      label="View"
      options={[
        { value: "street", label: "Street" },
        { value: "list", label: "List only" },
      ]}
      value="list"
      onChange={(view) => {
        if (view === "street") {
          setOnly("no");
          navigate(href("street"));
        } else if (only === "no") {
          setOnly("yes");
          say({
            text: "Street opens as this list from now on.",
            actions: [{ label: "Undo", undo: true, run: () => setOnly("no") }],
          });
        }
      }}
    />
  );
}

const PRIORITY_VALUES = Object.fromEntries(
  PRIORITIES.map((word, index) => [index + 1, word]),
);

/** The four ways to narrow the list. */
function Filter({
  filters,
  sources,
  set,
  onClear,
}: {
  filters: Filters;
  sources: string[];
  set: (patch: Partial<Filters>) => void;
  onClear: () => void;
}) {
  const sites = new Set([...sources, filters.source].filter(Boolean));
  return (
    <section className="ch-sheet" aria-label="Filter">
      <div className="bar">
        <strong>Filter</strong>
        <TextButton onClick={onClear}>Clear</TextButton>
      </div>
      <div className="in">
        <div className="cols narrow">
          <OneOf
            label="Priority"
            options={PRIORITY_VALUES}
            value={filters.priority}
            onChange={(priority) => set({ priority })}
          />
          <OneOf
            label="Deadline"
            options={DEADLINES}
            value={filters.deadline}
            onChange={(deadline) => set({ deadline })}
          />
          <OneOf
            label="Job site"
            options={Object.fromEntries(
              [...sites].map((site) => [site, sourceName(site)]),
            )}
            value={filters.source}
            onChange={(source) => set({ source })}
          />
          <OneOf
            label="How it ended"
            options={ENDS}
            value={filters.outcome}
            onChange={(outcome) => set({ outcome })}
          />
        </div>
      </div>
    </section>
  );
}

/** Nothing to list: why, and the one way on. */
function Nothing({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action: ReactNode;
}) {
  return (
    <div className="stack nothing">
      <h2 className="ch-sign">{title}</h2>
      <p>{children}</p>
      <div className="ch-acts">{action}</div>
    </div>
  );
}

/**
 * Every application as a list, the most urgent first, to find one and to act
 * on it. It works with the pointer, with a finger and with the keyboard alone.
 */
export default function Applications() {
  // Days read differently after midnight, also when nothing else changed.
  useLocalDay();
  const route = useRoute();
  const filters = readFilters(route.query);
  const period =
    PERIODS.find(({ value }) => value === route.query.get("period"))?.value ??
    "90d";
  /** The address of the list with other filters or another period. */
  const address = (patch: Partial<Filters>, span = period) =>
    href(
      "applications",
      {},
      {
        ...writeFilters({ ...filters, ...patch }),
        period: span === "90d" ? undefined : span,
      },
    );
  const set = (patch: Partial<Filters>) =>
    navigate(address(patch), { replace: true });
  useEffect(() => rememberList("#" + route.hash), [route.hash]);

  const [typed, setTyped] = useState(filters.q);
  const [asked, setAsked] = useState(filters.q);
  if (asked !== filters.q) {
    // The address changed: by the search itself, or by Back.
    setAsked(filters.q);
    if (typed.trim() !== filters.q) setTyped(filters.q);
  }
  const find = useRef<HTMLInputElement>(null);
  const searched = address({ q: typed.trim() });
  useEffect(() => {
    if (typed.trim() === filters.q) return;
    const timer = setTimeout(() => navigate(searched, { replace: true }), 250);
    return () => clearTimeout(timer);
  }, [typed, filters.q, searched]);

  // "Show more" reads the next rows; another list starts from one page.
  const [shown, setShown] = useState({ hash: route.hash, limit: PAGE });
  const limit = shown.hash === route.hash ? shown.limit : PAGE;
  const list = useApplicationList(filters, limit);
  const rows = sortRows(list.items, filters.sort);
  const order = rows.map(({ id }) => id);

  const filtered = filterCount(filters);
  const narrowed = filtered > 0 || !!filters.q || !!filters.waiting;
  const found = rows.length > 0;
  // The counts follow the search. When it finds nothing they are of no use:
  // then the tabs show what there is, and a press on one leaves the search.
  const nothing = !!list.data && !list.isPlaceholderData && !found && narrowed;
  const whole = useStageCounts(nothing);
  const counts = nothing ? (whole.data ?? list.counts) : list.counts;
  const all = counts ? tabCount(counts, "all") : 0;
  const goTo = (stage: Filters["stage"]) =>
    set(nothing ? { ...everything, stage } : { stage });

  // Open while something is set, until it is opened or closed by hand.
  const [opened, setOpened] = useState<boolean | null>(null);
  const filtering = opened ?? filtered > 0;
  const picked = usePicked();
  const { clear } = picked;
  useEffect(() => clear(), [route.hash, clear]);
  const chosen = rows.filter(({ id }) => picked.ids.has(id));
  const gone = picked.ids.size > 0 && !chosen.length;
  useEffect(() => {
    if (gone) clear();
  }, [gone, clear]);

  const [open, setSlip] = useState<{
    name: SlipName;
    app: ApplicationRow;
  } | null>(null);
  const [together, setTogether] = useState<{
    what: "end" | "priority";
    /** As they were when the slip opened. */
    apps: ApplicationRow[];
  } | null>(null);
  const { one, several, refuse, busy } = useChanges(rows);
  const listing = useRef<HTMLDivElement>(null);
  const focus = useRowFocus(listing, order);

  /** Change a row at once, without a slip that asks. */
  const quick = (...[app, ...change]: Parameters<typeof one>) =>
    void focus.act(app.id, () => one(app, ...change)).catch(refuse);
  const noReply = (app: ApplicationRow) =>
    quick(
      app,
      { stage: "closed", outcome: "no_response", closed_on: today() },
      <>
        Closed <strong>{nameOf(app)}</strong> as no reply.
      </>,
    );
  const actions = (app: ApplicationRow): RowActions => ({
    open: (name) => setSlip({ name, app }),
    noReply: () => noReply(app),
    askedAgain: () =>
      quick(
        app,
        { asked_again_on: today() },
        <>
          Written down: you asked <strong>{nameOf(app)}</strong> again today.
        </>,
      ),
    reopen: () =>
      quick(
        app,
        reopened,
        <>
          Opened <strong>{nameOf(app)}</strong> again.
        </>,
      ),
  });
  /** Do one thing with what was picked. What was refused stays picked. */
  const withPicked = async (...what: Parameters<typeof several>) => {
    const left = await several(...what);
    clear();
    left.forEach(picked.toggle);
    return left;
  };
  /** Close all of these as no reply, on the person's own day. */
  const closeNoReply = () =>
    ({ close: { outcome: "no_response", closed_on: today() } }) as const;

  /** The keys of the list. They come before those of the whole of chai. */
  function onKey(event: KeyboardEvent) {
    const target = event.target as HTMLElement;
    const key = plainKey(event);
    if (!key || document.querySelector("dialog[open]")) return;
    if (target.closest("[role=menu], [role=tablist]")) return;
    const at = focus.index();
    const app = rows[at];
    const letter = /^[a-z/]$/i.test(key);
    // Arrows move only among the rows; elsewhere they scroll the page.
    const next =
      letter || target.closest("th a")
        ? listIndex(letter ? key.toLowerCase() : key, at, rows.length)
        : null;
    if (key === "/") find.current?.focus();
    else if (next !== null) {
      if (key === "J" || key === "K") {
        if (app && !picked.ids.has(app.id)) picked.toggle(app.id);
        picked.extend(order, order[next]);
      }
      focus.focus(next);
    } else if (key === "Escape" && picked.ids.size) clear();
    else if (key === "c" && chosen.length && canAll(chosen, "no_reply"))
      void withPicked(chosen, closeNoReply(), "Closed");
    else if (!app) return;
    else if (key === "x") picked.toggle(app.id);
    else if (key === "r" && canAnswer(app)) setSlip({ name: "answer", app });
    else if (key === "c" && !chosen.length && canNoReply(app)) noReply(app);
    else return;
    event.preventDefault();
  }
  const keys = useRef(onKey);
  useLayoutEffect(() => {
    keys.current = onKey;
  });
  useEffect(() => {
    const listen = (event: KeyboardEvent) => keys.current(event);
    document.addEventListener("keydown", listen, true);
    return () => document.removeEventListener("keydown", listen, true);
  }, []);

  /** Show everything again, with the focus where the next word is typed. */
  const showAll = () => {
    set(everything);
    setTyped("");
    find.current?.focus();
  };

  const showGoing =
    filters.stats ||
    (filters.stage === "all" && !narrowed && !filtering && !chosen.length);
  // An address with `section=stats` opens at that section, once each time.
  const scrolled = useRef(false);
  const ready = !!list.data;
  useEffect(() => {
    if (!filters.stats) scrolled.current = false;
    if (!filters.stats || scrolled.current || !ready) return;
    scrolled.current = true;
    // Another page starts at its top, which happens after this.
    requestAnimationFrame(() =>
      document.getElementById("going")?.scrollIntoView(),
    );
  }, [filters.stats, ready]);

  let body;
  if (found)
    body = (
      <>
        <Rows
          rows={rows}
          grouped={filters.sort === "needs"}
          picked={picked}
          actions={actions}
        />
        {list.more > 0 && (
          <Button
            busy={list.isPlaceholderData && "Reading more"}
            onClick={() => setShown({ hash: route.hash, limit: limit + PAGE })}
          >
            {list.more > PAGE
              ? `Show ${PAGE} more of ${formatNumber(list.more)}`
              : `Show the other ${formatNumber(list.more)}`}
          </Button>
        )}
      </>
    );
  else if (!all)
    body = (
      <Nothing
        title="No applications yet"
        action={
          <a className="ch-btn main" href={href("jobs")}>
            Go to Jobs
          </a>
        }
      >
        Circle a job you like. It gets a place on your street.
      </Nothing>
    );
  else {
    const button = (words: string) => (
      <Button main onClick={showAll}>
        {words}
      </Button>
    );
    if (filters.waiting)
      body = (
        <Nothing
          title="You went through them all"
          action={button(`Show all ${formatNumber(all)}`)}
        >
          Nobody else has been quiet for that long.
        </Nothing>
      );
    else if (filters.q)
      body = (
        <Nothing
          title={`Nothing matches “${filters.q}”`}
          action={button("Clear the search")}
        >
          Look for another word, or clear the filters to see all{" "}
          {formatNumber(all)}.
        </Nothing>
      );
    else if (filtered)
      body = (
        <Nothing
          title="Nothing matches this filter"
          action={button("Clear the filter")}
        >
          Choose something else, or clear it to see all {formatNumber(all)}.
        </Nothing>
      );
    else
      body = (
        <Nothing
          title={`Nothing under “${STAGE_NAMES[filters.stage as keyof typeof STAGE_NAMES]}”`}
          action={button(`Show all ${formatNumber(all)}`)}
        >
          An application comes here when it gets that far.
        </Nothing>
      );
  }

  return (
    <>
      <OldData reads={[list]} />
      <Main>
        <div className="stack">
          <div className="ch-row wrap">
            <h1 className="ch-sign-page">Applications</h1>
            <View />
          </div>
          {!list.data || !counts ? (
            list.isError ? (
              <Trouble
                page
                title="Could not load your applications"
                onRetry={() => void list.refetch()}
                trying={list.isFetching}
              >
                Chai did not answer. Nothing is lost. Check that chai is still
                running, then try again.
              </Trouble>
            ) : (
              <Waiting>Reading your applications</Waiting>
            )
          ) : (
            <>
              <div className="no-phone">
                <Groups
                  group="applications"
                  label="Status"
                  value={filters.stage}
                  onChange={goTo}
                  items={STAGE_FILTERS.map((id) => ({
                    id,
                    label: id === "all" ? "All" : STAGE_NAMES[id],
                    count: tabCount(counts, id),
                  }))}
                />
              </div>
              <div className="only-phone list-status">
                <Field label="Status">
                  <Select
                    value={filters.stage}
                    onChange={(event) =>
                      goTo(event.target.value as Filters["stage"])
                    }
                  >
                    {STAGE_FILTERS.map((id) => (
                      <option key={id} value={id}>
                        {id === "all" ? "All" : STAGE_NAMES[id]} (
                        {formatNumber(tabCount(counts, id))})
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
              <div className="ch-row wrap tools">
                <div className="search">
                  <Field label="Find one">
                    <Input
                      ref={find}
                      type="text"
                      enterKeyHint="search"
                      autoComplete="off"
                      aria-keyshortcuts="/"
                      placeholder="A role, company, place or word in the ad"
                      value={typed}
                      onChange={(event) => setTyped(event.target.value)}
                    />
                  </Field>
                </div>
                <div className="ch-acts">
                  <Button
                    aria-expanded={filtering}
                    onClick={() => setOpened(!filtering)}
                  >
                    Filter{filtered > 0 && !filtering && ` (${filtered})`}
                  </Button>
                  <Menu
                    name={`Order: ${SORTS[filters.sort]}`}
                    items={(Object.keys(SORTS) as SortKey[]).map((sort) => ({
                      label: SORTS[sort],
                      on: sort === filters.sort,
                      run: () => set({ sort }),
                    }))}
                  >
                    {SORTS[filters.sort]}
                  </Menu>
                </div>
              </div>
              {filtering && (
                <Filter
                  filters={filters}
                  sources={list.sources}
                  set={set}
                  onClear={() => {
                    setOpened(true);
                    set(unfiltered);
                  }}
                />
              )}
              {chosen.length > 0 && (
                <div className="held">
                  <PickedBar picked={{ ids: { size: chosen.length }, clear }}>
                    {canAll(chosen, "no_reply") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          void withPicked(chosen, closeNoReply(), "Closed")
                        }
                      >
                        Close as no reply
                      </Button>
                    )}
                    {canAll(chosen, "close") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          setTogether({ what: "end", apps: chosen })
                        }
                      >
                        Close
                      </Button>
                    )}
                    {canAll(chosen, "reopen") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          void withPicked(
                            chosen,
                            { change: reopened },
                            "Opened",
                          )
                        }
                      >
                        Reopen
                      </Button>
                    )}
                    {canAll(chosen, "priority") && (
                      <Button
                        disabled={busy}
                        onClick={() =>
                          setTogether({ what: "priority", apps: chosen })
                        }
                      >
                        Set priority
                      </Button>
                    )}
                    {!canAll(chosen, "close") && !canAll(chosen, "reopen") && (
                      <span>Pick only open ones, or only closed ones.</span>
                    )}
                  </PickedBar>
                </div>
              )}
              {filters.waiting && found && (
                <div className="ch-row wrap quiet">
                  <p className="grow">
                    <strong>
                      {filters.waiting === "close"
                        ? `${plural(list.total, "application")} without an answer for ${list.noReplyDays} days or more.`
                        : `${plural(list.total, "application")} you could ask about again.`}
                    </strong>{" "}
                    {filters.waiting === "close"
                      ? list.total === 1
                        ? "Ask again, or close it."
                        : "Close them together, or decide one by one."
                      : "Write to them yourself. Then choose “I asked again today” under More."}
                  </p>
                  <div className="ch-acts">
                    {filters.waiting === "close" && (
                      <Button
                        main
                        busy={busy && "Closing"}
                        onClick={() =>
                          void several(rows, closeNoReply(), "Closed")
                        }
                      >
                        {rows.length === 1
                          ? "Close it as no reply"
                          : `Close ${list.more ? "these" : "all"} ${formatNumber(rows.length)} as no reply`}
                      </Button>
                    )}
                    <TextButton onClick={showAll}>
                      Show all applications
                    </TextButton>
                  </div>
                </div>
              )}
              <Panel
                group="applications"
                value={filters.stage}
                ref={listing}
                className="stack listing"
              >
                {body}
              </Panel>
              <p className="unseen" role="status">
                {narrowed && plural(list.total, "application")}
              </p>
              {showGoing && (all > 0 || filters.stats) && (
                <Going
                  period={period}
                  onPeriod={(span) =>
                    navigate(address({}, span), { replace: true })
                  }
                />
              )}
            </>
          )}
        </div>
        {open && (
          <AppSlip
            key={open.name}
            open={open.name}
            app={open.app}
            change={(patch, text, version = open.app.version) =>
              focus.act(open.app.id, () =>
                one(
                  { ...open.app, version },
                  (before) => {
                    if (open.name === "sent" && before.stage !== "shortlisted")
                      throw new ChangedApplication();
                    return patch;
                  },
                  text,
                ),
              )
            }
            onOpen={(name) => setSlip({ name, app: open.app })}
            onClose={() => setSlip(null)}
          />
        )}
        {together?.what === "end" && (
          <EndTogether
            apps={together.apps}
            close={(close) => withPicked(together.apps, { close }, "Closed")}
            onOpen={() => setTogether(together)}
            onClose={() => setTogether(null)}
          />
        )}
        {together?.what === "priority" && (
          <SetPriority
            apps={together.apps}
            set={(priority) =>
              withPicked(together.apps, { change: { priority } }, "Changed")
            }
            onClose={() => setTogether(null)}
          />
        )}
      </Main>
    </>
  );
}
