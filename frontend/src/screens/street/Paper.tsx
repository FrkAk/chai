import { useLastMatching } from "../../query/shell";
import { firstCheck } from "../../shell/limit";
import { useShell } from "../../shell/context";
import { href } from "../../shell/router";
import { useCollection } from "../../query/collection";
import { Button, TextButton } from "../../ui/Button";
import { formatNumber, plural } from "../../ui/format";
import { Verdict } from "../../ui/Marks";
import { Checks, Reason } from "../jobs/Checks";
import { ageOf, checksOf, langOf, uncheckedLine } from "../jobs/summary";
import { Waiting } from "../../ui/Trouble";
import { useSinceYesterday, type useNewJobs } from "./data";
import { whyNothing } from "./model";
import { Failed } from "./Part";

type NewJobs = NonNullable<ReturnType<typeof useNewJobs>["data"]>;
type Job = NewJobs["items"][number];

/** One ad: what and where, its age and any verdict with its reason. */
function Ad({ job, by }: { job: Job; by: string }) {
  const { verdict } = job;
  const lang = langOf(job);
  return (
    <div>
      <a lang={lang} href={href("jobs", {}, { job: job.id })}>
        {job.title || "A job without a title"}
      </a>
      <br />
      <span lang={lang}>
        {[job.company, job.location].filter(Boolean).join(", ")}
      </span>
      <br />
      {verdict && (
        <Verdict is={verdict.verdict === "no_fit" ? "no" : verdict.verdict}>
          <Reason verdict={verdict} by={by} />
        </Verdict>
      )}
      <div className="ch-soft">{ageOf(job).words}.</div>
      {job.signals.no_longer_listed && (
        <div className="ch-soft">No longer listed.</div>
      )}
      {verdict?.kept_at && <div className="ch-soft">You kept it.</div>}
      {verdict?.outdated && (
        <div className="ch-soft">Checked before a change.</div>
      )}
    </div>
  );
}

/** Before the first check: how many came lately, and that chai can check them. */
function NotChecked({ total }: { total: number }) {
  const recent = useSinceYesterday();
  const checking = firstCheck(useLastMatching());
  return (
    <>
      {recent.isError ? (
        <div className="ch-soft">
          Could not count the ones since yesterday.{" "}
          <TextButton
            busy={recent.isFetching && "Trying again"}
            onClick={() => void recent.refetch()}
          >
            Try again
          </TextButton>
        </div>
      ) : (
        !!recent.data &&
        recent.data < total && (
          <span className="ch-soft">
            {formatNumber(recent.data)} new since yesterday.
          </span>
        )
      )}
      <p>
        {checking ||
          "Chai can check new jobs against what you look for, with your own Claude Code or Codex."}
      </p>
      {!checking && (
        <a
          className="ch-link"
          href={href("settings", {}, { section: "preparation" })}
        >
          See how
        </a>
      )}
    </>
  );
}

/** No checks to show here. The hidden jobs still have their reasons. */
function HiddenJobs({ hidden }: { hidden: number }) {
  return (
    <>
      <p>{plural(hidden, "job is", "jobs are")} hidden.</p>
      <div className="ch-acts">
        <a className="ch-btn" href={href("jobs", {}, { verdict: "hidden" })}>
          See why
        </a>
        <a className="ch-link" href={href("preferences")}>
          Change what I look for
        </a>
      </div>
    </>
  );
}

/** No new job at all: whether chai looked everywhere, and what to do if not. */
function NothingNew({ before, led }: { before: boolean; led: boolean }) {
  const { addJob } = useShell();
  const sources = useCollection();
  const waiting = useLastMatching()?.before_start;
  if (sources.isError)
    return <Failed again={sources.refetch} trying={sources.isFetching} />;
  if (!sources.data) return <Waiting>Looking where jobs come from</Waiting>;
  if (waiting && sources.data.enabled_sources)
    return <p>New ads appear here once you start looking.</p>;
  const { text, action } = whyNothing(sources.data, before);
  const first = !sources.data.source_count;
  return (
    <>
      <p>{text}</p>
      {action && (
        <div className="ch-acts">
          {!(first && led) && (
            <a className="ch-btn" href={href("sources")}>
              {action}
            </a>
          )}
          {first && <Button onClick={addJob}>Add a job I found</Button>}
        </div>
      )}
    </>
  );
}

/** The new jobs: the best two, how many there are, and what is not checked. */
export function Paper({
  jobs,
  before,
  led,
}: {
  jobs: NewJobs;
  /** There were jobs before today. */
  before: boolean;
  /** The note beside it already leads to where jobs come from. */
  led: boolean;
}) {
  const { items, total, judged, verdicts } = jobs;
  const checks = checksOf(items);
  const { hidden_outdated: old } = verdicts;
  const unchecked = uncheckedLine(verdicts);
  return (
    <>
      {total ? (
        <>
          <Checks {...checks} />
          <div className="ch-rows paper-ads">
            {items.map((job) => (
              <Ad key={job.id} job={job} by={checks.by} />
            ))}
          </div>
          <div className="ch-acts">
            <a className="ch-btn" href={href("jobs")}>
              {total === 1 ? "Read it" : `Read all ${formatNumber(total)}`}
            </a>
          </div>
        </>
      ) : judged ? (
        <HiddenJobs hidden={verdicts.hidden} />
      ) : (
        <NothingNew before={before} led={led} />
      )}
      {unchecked && <span className="ch-soft">{unchecked}</span>}
      {old > 0 && (
        <span className="ch-soft">
          {plural(old, "hidden job was", "hidden jobs were")} checked before the
          ad, your search, your profile or chai changed.
        </span>
      )}
      {!judged && total > 0 && <NotChecked total={total} />}
    </>
  );
}
