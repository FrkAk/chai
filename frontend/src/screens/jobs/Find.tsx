import { Suspense, lazy, useRef, useState } from "react";
import { holdOf, notNow } from "../../shell/ai";
import { firstCheck, nameOf } from "../../shell/limit";
import { loaded } from "../../shell/Broken";
import { part } from "../../shell/part";
import { Main } from "../../shell/Main";
import { OldData } from "../../shell/OldData";
import { href } from "../../shell/router";
import { TRY_AGAIN } from "../../ui/computer";
import { formatNumber, plural } from "../../ui/format";
import { Button, TextButton } from "../../ui/Button";
import { PickOne } from "../../ui/Choice";
import { Menu } from "../../ui/Menu";
import { useOffline } from "../../ui/Frame";
import { PickedBar } from "../../ui/Pick";
import { Groups, Panel } from "../../ui/Tabs";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Ad, Line } from "./JobCard";
import { Checks } from "./Checks";
import { checksOf, uncheckedLine } from "./summary";
import { LIST } from "./keys";
import {
  ASIDE,
  GROUPS,
  arrivals,
  groupOfAside,
  mastLine,
  outdatedLine,
  sortsOf,
  titlesLine,
  type Group,
} from "./model";
import type { OpenSheet, SheetOf } from "./sheets";
import { FilterSheet, Near, Side, ToAside, type Filtering } from "./Side";
import { useFind, type Find } from "./useFind";
import "./jobs.css";

const Job = lazy(() => loaded(() => import("./Job")));
const Sheets = lazy(() => loaded(() => import("./JobSheets")));
const CheckedAgain = part(() => import("./CheckedAgain"), null);
const Chips = part(() => import("./Chips"), null);
const JobTable = part(() => import("./Rows"), <Ghosts />);

/** The longest name of a job that stands large on two columns. */
const LEAD_LETTERS = 60;

const Nothing = part(() => import("./Nothing"), null);
const SearchOffer = part(() => import("../sources/SearchOffer"), null);

/**
 * Above the jobs without a verdict: which stand first and, once other jobs
 * have one, when these get theirs.
 */
function Unchecked({
  find: { checks: data, counts, held, old, showArrivals, view },
}: {
  find: Find;
}) {
  const own = view.group === "unchecked";
  const hold = own && data ? holdOf(data) : null;
  const total = counts?.unchecked ?? 0;
  const titles =
    view.sort === "best" && !old && !held && total > 1
      ? titlesLine(counts!.close, total)
      : null;
  if (!own && !titles) return null;
  // One way at a time: what holds the checks comes before the titles.
  const way =
    hold ??
    (titles && {
      act: titles.act,
      to: href("setup", {}, { step: "about", ask: "work" }),
    });
  return (
    <div className="ch-row wrap intro">
      <span className="grow">
        {own && counts && uncheckedLine(counts)}{" "}
        {titles && !(hold && counts!.close === null) && titles.says}{" "}
        {hold && notNow(hold, nameOf(data!))}
      </span>
      {way && (
        <a className="ch-link" href={way.to}>
          {way.act}
        </a>
      )}
      {own && held > 0 && (
        <Button onClick={showArrivals}>
          {arrivals("new", held)}. Show them
        </Button>
      )}
    </div>
  );
}

/** Ads that are not here yet, so that the page keeps its shape. */
function Ghosts() {
  return (
    <div className="job-cards" aria-hidden="true">
      {[0, 1, 2, 3, 4, 5].map((index) => (
        <div key={index} className={index % 3 ? "job-card" : "job-card edge"}>
          <i className="ghost" />
          <i className="ghost" />
          <i className="ghost" />
          <i className="ghost" />
        </div>
      ))}
    </div>
  );
}

/** The rows of the list in the form that suits what it is. */
function Rows({ find }: { find: Find }) {
  const { view, rows } = find;
  if (view.section !== "new") return <JobTable find={find} />;
  // Jobs with a reason to read stay ads; a long list is small print.
  if (
    view.group === "unchecked"
      ? find.many
      : find.paged && (!view.group || view.group === "all")
  )
    return (
      <div className="lines">
        {rows.map((job) => (
          <Line key={job.id} job={job} find={find} />
        ))}
      </div>
    );
  // A name of several lines is not set larger still.
  const lead =
    view.group === "relevant" &&
    view.page === 1 &&
    (rows[0]?.title.length ?? 0) <= LEAD_LETTERS;
  const checks = checksOf(rows);
  return (
    <>
      <Checks {...checks} />
      <div className="job-cards">
        {rows.map((job, index) => (
          <Ad
            key={job.id}
            job={job}
            find={find}
            by={checks.by}
            lead={lead && !index}
            // The first ad takes two of the three columns of its row.
            edge={!index || (index + (lead ? 1 : 0)) % 3 === 0}
          />
        ))}
      </div>
    </>
  );
}

/** Below the list: its other pages, and the lists beside this one. */
function Foot({
  find,
  setFiltering,
}: {
  find: Find;
  setFiltering: (where: Filtering) => void;
}) {
  const { view, rows, offset, paged, after, turn } = find;
  const { section, group } = view;
  return (
    <>
      {paged && (
        <div className="ch-row wrap pages">
          <span>
            {formatNumber(offset + 1)} to {formatNumber(offset + rows.length)}{" "}
            of {formatNumber(find.total)}
          </span>
          <span className="turns">
            {offset > 0 && (
              <Button onClick={() => turn(-1)}>Previous page</Button>
            )}
            {after && <Button onClick={() => turn(1)}>Next page</Button>}
          </span>
        </div>
      )}
      {section === "new" ? (
        (group === "all" || !group) && (
          <p className="other">
            <a className="ch-link" href={href("jobs", {}, { section: "all" })}>
              See every job chai knows
            </a>
          </p>
        )
      ) : (
        <div className="ch-acts other">
          <a className="ch-link" href={href("jobs")}>
            Back to the new jobs
          </a>
          <span className="in-short">
            <Button onClick={() => setFiltering("over")}>Filter</Button>
          </span>
        </div>
      )}
    </>
  );
}

/** The jobs of the address, or what stands in their place. */
function List({
  find,
  setFiltering,
}: {
  find: Find;
  setFiltering: (where: Filtering) => void;
}) {
  const { view, rows, failed, loading, held, changed, counts, checks } = find;
  const own = view.group === "unchecked";
  const again = view.section === "new" && !own && !!checks?.again.jobs;
  const checkedAgain = again && <CheckedAgain checks={checks} />;
  if (failed)
    return (
      <div className="failed">
        <Trouble
          page
          title="Could not load your jobs"
          onRetry={() => void failed.refetch()}
          trying={failed.isFetching}
        >
          Chai did not answer. Nothing is lost. {TRY_AGAIN}
        </Trouble>
      </div>
    );
  if (loading)
    return (
      <>
        <p className="loading" role="status">
          Loading your jobs.
        </p>
        <Ghosts />
      </>
    );
  if (!rows.length && !held && (find.unclearCount || view.unclear))
    return (
      <p>
        {view.unclear
          ? "No more jobs with unclear places."
          : "Only jobs with unclear places match."}
      </p>
    );
  if (!rows.length && !held)
    return (
      <>
        {checkedAgain}
        <Nothing find={find} again={again} />
      </>
    );
  return (
    <>
      {view.section === "new" && (!view.group || own) && (
        <Unchecked find={find} />
      )}
      {(changed || (!own && held > 0)) && (
        <div className="ch-row wrap intro" role="status">
          <span className="grow">
            {changed ? `${changed} changed` : arrivals(view.section, held)}{" "}
            while you were reading.
          </span>
          <Button onClick={find.showArrivals}>
            {changed ? "Show the new order" : "Show them"}
          </Button>
        </div>
      )}
      {checkedAgain}
      {view.group === "hidden" &&
        checks &&
        !again &&
        !!counts?.hidden_outdated && (
          <p className="intro">{outdatedLine(counts.hidden_outdated)}.</p>
        )}
      <div
        id={LIST}
        role="group"
        aria-label="Jobs"
        tabIndex={-1}
        inert={find.standIn}
      >
        <Rows find={find} />
      </div>
      {own && checks && !holdOf(checks) && (
        <p className="intro">
          {nameOf(checks)} checks up to {formatNumber(checks.daily_limit)} a
          day, unless you let it go on.
        </p>
      )}
      <Foot find={find} setFiltering={setFiltering} />
    </>
  );
}

/** What can be done with the picked jobs. */
function Several({ find, open }: { find: Find; open: OpenSheet }) {
  const { picked, pickedJobs, decide, mark, seen } = find;
  const offline = useOffline();
  if (!pickedJobs.length) return null;
  const ids = pickedJobs.map((job) => job.id);
  const fresh = pickedJobs.filter((job) => job.triage === "new");
  const aside = pickedJobs.filter((job) => job.triage === "dismissed");
  const read = ids.every((id) => seen.has(id));
  return (
    <div className="held">
      <PickedBar picked={{ ids: { size: ids.length }, clear: picked.clear }}>
        {fresh.length > 0 && (
          <>
            <Button
              disabled={offline}
              onClick={() => void decide(fresh, "shortlisted")}
            >
              Circle
            </Button>
            <Button
              disabled={offline}
              onClick={() => void decide(fresh, "dismissed")}
            >
              Put aside
            </Button>
          </>
        )}
        {aside.length > 0 && !fresh.length && (
          <Button disabled={offline} onClick={() => void decide(aside, "new")}>
            Take back
          </Button>
        )}
        <Menu
          name="More for the picked jobs"
          items={[
            {
              label: read ? "Mark as not read" : "Mark as read",
              run: () => {
                mark(ids, !read);
                picked.clear();
              },
            },
            {
              label: "Take back",
              disabled: offline || !aside.length,
              run: () => void decide(aside, "new"),
            },
            {
              label: "Forget for good",
              hint: `Deletes ${plural(ids.length, "job")} with ${ids.length === 1 ? "its" : "their"} notes.`,
              disabled: offline,
              last: true,
              atComputer: true,
              run: () => open({ kind: "forget", jobs: pickedJobs }),
            },
          ]}
        />
      </PickedBar>
    </div>
  );
}

/** The groups of the list, if it has some; no counts while it loads. */
function useGroups(find: Find) {
  const { view, grouped, group, loading } = find;
  const counts = loading ? undefined : find.counts;
  const asideBy = loading ? undefined : find.asideBy;
  if (find.failed) return null;
  if (view.section === "new" && grouped !== false && (counts || loading))
    return {
      label: "New jobs",
      value: group as string,
      onChange: (id: string) => find.showGroup(id as Group),
      items: GROUPS.map(({ id, label }) => ({
        id: id as string,
        label,
        count: counts?.[id] ?? null,
      })),
    };
  if (view.section === "dismissed" && (asideBy || loading))
    return {
      label: "Put aside",
      value: groupOfAside(view) || "all",
      onChange: (id: string) =>
        find.setFilter("dismissed_by", id === "all" ? "" : id),
      items: [
        {
          id: "all",
          label: "All",
          count:
            asideBy &&
            Object.values(asideBy).reduce((sum, some) => sum + some, 0),
        },
        ...Object.entries(ASIDE)
          // Only an old record does not say who it was.
          .filter(([id]) => id !== "unknown" || asideBy?.[id])
          .map(([id, label]) => ({
            id,
            label,
            count: asideBy && (asideBy[id] ?? 0),
          })),
      ].map((item) => ({ ...item, count: item.count ?? null })),
    };
  return null;
}

/** The jobs as a page of ads, the best fit first. */
export default function FindJobs() {
  const searchRef = useRef<HTMLInputElement>(null);
  const [sheet, setSheet] = useState<SheetOf | null>(null);
  const find = useFind(searchRef, setSheet);
  const checking = firstCheck(find.checks);
  const { view, grouped, late, unclearCount } = find;
  const [filtering, setFiltering] = useState<Filtering>("");
  const groups = useGroups(find);
  const sorts =
    !find.failed &&
    (find.loading || find.rows.length > 0) &&
    sortsOf({ ...view, group: grouped === false ? "" : find.group });
  const order = sorts && (
    <PickOne
      label="Sort by"
      options={sorts}
      value={view.sort}
      onChange={find.setSort}
    />
  );
  const said = mastLine(view, {
    total: find.loading ? undefined : find.matching,
    all: find.every,
    fresh: find.fresh,
    close: find.counts?.close,
    // Its order would be that of the list as it is now.
    grouped: find.old || find.held ? null : grouped,
  });
  const over = sheet && (
    <Suspense>
      <Sheets sheet={sheet} find={find} onClose={() => setSheet(null)} />
    </Suspense>
  );
  const wrong = late.length > 0 && (
    <div className="tip">
      <Trouble short="An earlier change did not work.">
        {late.map((text, index) => (
          <span key={index}>{text} </span>
        ))}
        <TextButton onClick={find.forgetLate}>Close</TextButton>
      </Trouble>
    </div>
  );
  const old = <OldData reads={find.reads} />;
  if (view.job)
    return (
      <>
        {old}
        <Main>
          <Suspense fallback={<Waiting>Opening the ad</Waiting>}>
            {wrong}
            <Job find={find} open={setSheet} />
          </Suspense>
          {over}
        </Main>
      </>
    );
  const list = <List find={find} setFiltering={setFiltering} />;
  return (
    <>
      {old}
      <Main>
        <div className="cols find">
          <Side
            find={find}
            filtering={filtering === "beside"}
            setFiltering={setFiltering}
            searchRef={searchRef}
          />
          <div>
            <div className="mast">
              <h1 className="ch-sign-page">Jobs</h1>
              <span>
                {typeof said === "string" ? (
                  said
                ) : (
                  <>
                    <span className="no-phone">{said[0]} </span>
                    {said[1]}
                  </>
                )}
              </span>
            </div>
            <SearchOffer />
            {view.section === "new" && (
              <Near
                find={find}
                onFilter={() => setFiltering("over")}
                order={order}
              />
            )}
            {(groups || order) && (
              <div
                className={view.section === "new" ? "groups" : "aside-groups"}
              >
                {groups && <Groups group="jobs" {...groups} />}
                {order && <span className="order no-phone">{order}</span>}
              </div>
            )}
            {(view.unclear || !!unclearCount) && (
              <div className="ch-row wrap">
                {view.unclear && <strong>Jobs with unclear places</strong>}
                <TextButton onClick={find.toggleUnclear}>
                  {view.unclear
                    ? "Back to the other jobs"
                    : `Show ${formatNumber(unclearCount)} more ${unclearCount === 1 ? "job" : "jobs"} with unclear places`}
                </TextButton>
              </div>
            )}
            {wrong}
            {view.section === "new" &&
              grouped === false &&
              find.rows.length > 0 && (
                <div className="ch-trouble tip">
                  <div className="ch-row wrap">
                    <span className="grow">
                      {checking ||
                        "Chai can check new jobs against what you look for, with your own harness."}
                    </span>
                    {!checking && (
                      <a
                        className="ch-btn"
                        href={href("settings", {}, { section: "preparation" })}
                      >
                        See how
                      </a>
                    )}
                  </div>
                </div>
              )}
            <Several find={find} open={setSheet} />
            {find.filtered && <Chips find={find} />}
            {groups ? (
              <Panel group="jobs" value={groups.value}>
                {list}
              </Panel>
            ) : (
              list
            )}
            {view.section === "new" && (
              <p className="other only-phone">
                <ToAside find={find} />
              </p>
            )}
          </div>
        </div>
        {filtering === "over" && (
          <FilterSheet find={find} onClose={() => setFiltering("")} />
        )}
        {over}
      </Main>
    </>
  );
}
