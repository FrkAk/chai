import type { ReactNode } from "react";
import { useShell } from "../../shell/context";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { formatNumber, plural } from "../../ui/format";
import { useVisits } from "./data";
import {
  NO_INTERNET,
  NO_MATCH,
  failedLine,
  groupLabel,
  groupOfAside,
  nextCheck,
  othersLine,
  outdatedLine,
  triesAgain,
  type Group,
} from "./model";
import type { Find } from "./useFind";

/** Explain what the active filters can tell from an ad. */
function NoMatch({ find }: { find: Find }) {
  const { work_mode, employment, only_with_pay, requires, signal } =
    find.view.filters;
  if (
    work_mode ||
    employment ||
    only_with_pay ||
    requires ||
    signal === "language_required"
  )
    return "These filters use the job site’s fields or details from a job check.";
  if (find.view.filters.hide_unspoken === "true" && find.unspoken?.count)
    return "Clear Only languages I speak to see jobs that need another language.";
  return "Try another search or remove a filter.";
}

/** Said when a group is empty while others are not. */
const NONE: Record<Group, string> = {
  relevant: "That is all for today",
  unchecked: "No unchecked ads",
  hidden: "Nothing is hidden",
  unlisted: "Every job is still listed",
  all: "That is all for today",
};
const NONE_ASIDE: Record<string, string> = {
  "": "Nothing is put aside",
  owner: "You have put nothing aside",
  agent: "AI has put nothing aside",
  system: "No source has put a job aside",
  unknown: "Nothing is put aside",
};

/** Why nothing is here, in the place of the list. */
function Empty({
  title,
  children,
  acts,
}: {
  title: string;
  children: ReactNode;
  acts: ReactNode;
}) {
  return (
    <div className="stack nothing">
      <h2 className="ch-sign">{title}</h2>
      <p>{children}</p>
      <div className="ch-acts">{acts}</div>
    </div>
  );
}

/** No new job in this group: what was done, and where to go on. */
function NoneNew({ find, again }: { find: Find; again: boolean }) {
  const shell = useShell();
  const { data, isError, start: notice, paused, retry } = useVisits();
  const start = paused ? (
    <a className="ch-link" href={href("sources")}>
      See the sources
    </a>
  ) : (
    notice
  );
  const { view, filtered, counts, today } = find;
  const group = view.group || "all";
  // An ad that is no longer listed is in one of the other groups already.
  const others =
    counts && group !== "all"
      ? (["relevant", "unchecked", "hidden"] as const).filter(
          (id) => id !== group && counts[id],
        )
      : [];
  /** The way to another group, with how many it has. */
  const lookAt = (id: Group, main?: boolean) => (
    <Button main={main} onClick={() => find.showGroup(id)}>
      Look at the {formatNumber(counts![id])} {groupLabel(id).toLowerCase()}
    </Button>
  );
  if (filtered)
    return (
      <Empty
        title={NO_MATCH[others.length ? group : "all"]}
        acts={
          <>
            {others.length > 0 && lookAt(others[0], true)}
            <Button main={!others.length} onClick={find.clearFilters}>
              Show all again
            </Button>
          </>
        }
      >
        {others.length ? othersLine(counts!, others) : <NoMatch find={find} />}
      </Empty>
    );
  const went = today ? today.circled + today.aside : 0;
  const failing = !isError && data?.sources_failing;
  // Where there may be more, that is not "all for today".
  const title =
    NONE[group] !== NONE.all
      ? NONE[group]
      : isError || again || start
        ? "No new jobs here"
        : retry
          ? NO_INTERNET
          : NONE.all;
  return (
    <>
      <Empty
        title={title}
        acts={
          <>
            <a className="ch-btn main" href={href("street")}>
              Back to Street
            </a>
            {others.includes("unchecked") && lookAt("unchecked")}
            {data?.source_count === 0 ? (
              <a className="ch-btn" href={href("sources")}>
                Add a source
              </a>
            ) : (
              !others.length && (
                <Button onClick={shell.addJob}>Add a job</Button>
              )
            )}
          </>
        }
      >
        {went > 0 &&
          `You went through ${plural(went, "job")}. You circled ${today!.circled} and put ${today!.aside} aside. `}
        {isError
          ? "Chai could not read your sources, so there may be more."
          : data?.source_count === 0
            ? "You have no sources yet, so no new ads can arrive."
            : (start ??
              (retry
                ? `${title === NO_INTERNET ? "" : `${NO_INTERNET}. `}${triesAgain(retry)}`
                : data?.next_run_at &&
                  `Your sources are checked next ${nextCheck(data.next_run_at)}.`))}
      </Empty>
      {!!failing && (
        <div className="ch-row wrap after">
          <span className="grow">
            <strong>{plural(failing, "source")} could not be read.</strong>{" "}
            {failedLine(data!.source_failures ?? [])}
          </span>
          <a className="ch-link" href={href("sources")}>
            See the {failing === 1 ? "source" : "sources"}
          </a>
        </div>
      )}
      {others.includes("hidden") && (
        <div className="ch-row wrap after">
          <span className="grow">
            {plural(counts!.hidden, "job is", "jobs are")} hidden.
            {!!counts!.hidden_outdated &&
              ` ${outdatedLine(counts!.hidden_outdated)}.`}
          </span>
          <TextButton onClick={() => find.showGroup("hidden")}>
            Look at {counts!.hidden === 1 ? "it" : "them"}
          </TextButton>
        </div>
      )}
    </>
  );
}

/** Nothing in this list. */
export default function Nothing({
  find,
  again,
}: {
  find: Find;
  again: boolean;
}) {
  const shell = useShell();
  const { view } = find;
  if (view.section === "new") return <NoneNew find={find} again={again} />;
  if (find.filtered)
    return (
      <Empty
        title="No ad matches"
        acts={
          <Button main onClick={find.clearFilters}>
            Show all again
          </Button>
        }
      >
        <NoMatch find={find} />
      </Empty>
    );
  if (view.section === "dismissed")
    return (
      <Empty
        title={NONE_ASIDE[groupOfAside(view)]}
        acts={
          <a className="ch-btn main" href={href("jobs")}>
            Back to Jobs
          </a>
        }
      >
        What is put aside stays here, so that it never comes back as new.
      </Empty>
    );
  return (
    <Empty
      title="No jobs yet"
      acts={
        <>
          <Button main onClick={shell.addJob}>
            Add a job
          </Button>
          <a className="ch-btn" href={href("sources")}>
            Add a source
          </a>
        </>
      }
    >
      Add one that you have found, or a source that finds some for you.
    </Empty>
  );
}
