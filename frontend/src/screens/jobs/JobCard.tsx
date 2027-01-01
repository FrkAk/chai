import type { MouseEvent } from "react";
import { useOffline } from "../../ui/Frame";
import { TextButton } from "../../ui/Button";
import { cx } from "../../ui/cx";
import { formatFull } from "../../ui/format";
import { PenIcon } from "../../ui/Icon";
import { Verdict } from "../../ui/Marks";
import { Tick } from "../../ui/Pick";
import { href } from "../../shell/router";
import {
  DELETED,
  adNotes,
  isHidden,
  payOf,
  viewQuery,
  type JobSummary,
} from "./model";
import { Reason } from "./Checks";
import { ageOf, langOf } from "./summary";
import { DECIDE, useJobRow } from "./useJobRow";
import type { Find } from "./useFind";

interface Props {
  job: JobSummary;
  find: Find;
}

export const titleOf = (job: Pick<JobSummary, "title">) =>
  job.title || "A job without a title";

/** Company and place, as far as they are known. */
export const placeOf = (job: Pick<JobSummary, "company" | "location">) =>
  [job.company, job.location].filter(Boolean).join(", ");

/** The name of a job, which opens it here or, like any link, in a new tab. */
export function Title({ job, find }: Props) {
  return (
    <a
      href={href("jobs", {}, viewQuery({ ...find.view, job: job.id }))}
      lang={langOf(job)}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        find.openJob(job.id);
      }}
    >
      {titleOf(job)}
    </a>
  );
}

/** Only the first press of a double click counts: the next ad has moved up. */
export const once = (run: () => void) => (event: MouseEvent) => {
  if (event.detail < 2) run();
};

/** The tick of a job while some are picked. */
export function PickRow({ job, find: { picked, ids } }: Props) {
  if (!picked.ids.size) return null;
  return <Tick id={job.id} name={titleOf(job)} order={ids} picked={picked} />;
}

/** Start to pick several: there while the pointer or the focus is on the ad. */
export function PickFirst({ job, find: { picked } }: Props) {
  if (picked.ids.size) return null;
  return (
    <TextButton
      className="pick"
      aria-label={`Pick ${titleOf(job)}`}
      onClick={() => picked.toggle(job.id)}
    >
      Pick
    </TextButton>
  );
}

/**
 * One ad on the page: what it is, whether it fits and why, and the decision.
 * The words of an ad and of a verdict are plain text in their own direction.
 */
export function Ad({
  job,
  find,
  lead,
  edge,
  by,
}: Props & {
  /** The one to read first: twice as wide, on the yellow note. */
  lead: boolean;
  by: string;
  /** The first of its row. */
  edge: boolean;
}) {
  const offline = useOffline();
  const { verdict } = job;
  const age = ageOf(job, find.view.sort === "found");
  // Pay that only the text names is not known here, so nothing is said about it.
  const pay = payOf(job);
  const first = isHidden(job) ? "keep" : "shortlisted";
  const where = find.where.get(job.id);
  return (
    <article
      className={cx(
        "job-card",
        lead && "lead",
        edge && "edge",
        !find.seen.has(job.id) && "new",
      )}
      {...useJobRow(job, find)}
    >
      <div className="card-title">
        <h2>
          <Title job={job} find={find} />
        </h2>
        <Tick
          id={job.id}
          name={titleOf(job)}
          order={find.ids}
          picked={find.picked}
        >
          {!find.picked.ids.size && "Pick"}
        </Tick>
      </div>
      <div className="any">{placeOf(job)}</div>
      {verdict && (
        <div>
          <Verdict is={verdict.verdict === "no_fit" ? "no" : verdict.verdict}>
            <Reason verdict={verdict} by={by} />
          </Verdict>
        </div>
      )}
      <div className="ch-soft">
        {pay && <bdi>{pay + (pay.endsWith(".") ? "" : ".")} </bdi>}
        <time dateTime={age.at} title={formatFull(age.at)}>
          {`${age.words}.`}
        </time>
        {verdict?.outdated && " Checked before a change."}
      </div>
      {adNotes(job, !!find.grouped).map((note) => (
        <strong key={note}>{note}</strong>
      ))}
      {where && (
        <strong>
          <bdi>{where}</bdi>
        </strong>
      )}
      {job.triage === "new" && where !== DELETED && (
        <div className="row">
          <button
            type="button"
            className="pen"
            disabled={offline}
            onClick={once(() => void find.decide([job], first))}
          >
            {first === "shortlisted" && <PenIcon />}
            {DECIDE[first]}
          </button>
          <TextButton
            disabled={offline}
            onClick={once(() => void find.decide([job], "dismissed"))}
          >
            {DECIDE.dismissed}
          </TextButton>
        </div>
      )}
    </article>
  );
}

/** One job in the small print of a very long list. */
export function Line({ job, find }: Props) {
  const where = find.where.get(job.id);
  return (
    <div {...useJobRow(job, find)}>
      <PickRow job={job} find={find} />
      <strong>
        <Title job={job} find={find} />
      </strong>
      <br />
      <span className="any">{placeOf(job)}</span>
      <br />
      {where ? (
        <strong>
          <bdi>{where}</bdi>
        </strong>
      ) : (
        <span className="ch-soft">
          {ageOf(job, find.view.sort === "found").words}
        </span>
      )}
      <PickFirst job={job} find={find} />
    </div>
  );
}
