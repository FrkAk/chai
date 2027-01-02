import {
  Fragment,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";
import { holdOf, notNow } from "../../shell/ai";
import { nameOf, OLDEST_CHECKED } from "../../shell/limit";
import { useMatching } from "../../query/shell";
import { part } from "../../shell/part";
import { href } from "../../shell/router";
import { AdLine, JobText, MarkedAs } from "../../ui/JobText";
import { Button, TextButton } from "../../ui/Button";
import { useOffline } from "../../ui/Frame";
import { formatFull, formatNumber } from "../../ui/format";
import { PenIcon } from "../../ui/Icon";
import { Verdict } from "../../ui/Marks";
import { Menu } from "../../ui/Menu";
import { AdLink } from "../../ui/SiteLink";
import { marksIn, type Mark } from "../../ui/quoted";
import { Trouble, Waiting } from "../../ui/Trouble";
import { once, placeOf, titleOf } from "./JobCard";
import { useDuplicate } from "./opened";
import { checkedLine, listedLine, onDay, reasonsLine } from "./facts";
import type { Finder } from "./Answer";
import { SAYS, marksOf, pointsOf } from "./marks";
import {
  VERDICTS,
  asideLine,
  capMarks,
  groupLabel,
  inSentences,
  isHidden,
  payOf,
  type Job,
  type JobSummary,
} from "./model";
import { CheckNow, isAsked, needsPermission } from "./CheckNow";
import { Past } from "./Past";
import type { OpenSheet } from "./sheets";
import { Checks, Reason } from "./Checks";
import { adDateText, adDates, checksOf, langOf, pointsLine } from "./summary";
import { DECIDE, choicesOf } from "./useJobRow";
import type { Find } from "./useFind";

/** A missing optional script leaves the ad and its decisions in place. */
const without = (name: string) => () => ({
  default: () => (
    <Trouble short={`Could not load ${name}.`}>
      <TextButton onClick={() => location.reload()}>Reload the page</TextButton>
    </Trouble>
  ),
});

const Employer = part<{ job: Job }>(
  () => import("./Employer").catch(without("At this employer")),
  null,
);
const Answer = part<ComponentProps<typeof import("./Answer").default>>(
  () => import("./Answer").catch(without("what the answer rests on")),
  null,
);
const SiteFacts = part<{ job: Job }>(
  () =>
    import("./SiteFacts").catch(without("the pay, the place and the source")),
  null,
);
const Unread = part(() => import("./Unread"), null);

/** How many jobs stand beside the opened one. */
const BESIDE = 8;

/** The jobs around the opened one, in the order of the list it is from. */
function Beside({ find, name }: { find: Find; name: string }) {
  const { rows, index, view } = find;
  // From the first one, and further down with the one before the opened job.
  const start = index < BESIDE ? 0 : Math.min(index - 1, rows.length - BESIDE);
  const jobs = rows.slice(start, start + BESIDE);
  const checks = checksOf(jobs);
  return (
    <aside className="no-phone beside" aria-label={name}>
      <div className="ch-row">
        <strong>
          {name}
          {index >= 0 && `, ${place(find)}`}
        </strong>
      </div>
      <Checks {...checks} />
      {jobs.map((job) => (
        <a
          key={job.id}
          href={href("jobs", {}, { job: job.id })}
          aria-current={job.id === view.job || undefined}
          onClick={(event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey) return;
            event.preventDefault();
            find.openJob(job.id);
          }}
        >
          <strong lang={langOf(job)}>{titleOf(job)}</strong>
          <br />
          {job.company}
          <br />
          {job.verdict && (
            <>
              {answerOf(job.verdict)}.{" "}
              <Reason verdict={job.verdict} by={checks.by} />
            </>
          )}
        </a>
      ))}
    </aside>
  );
}

const BEFORE = ", checked before a change";
/** The answer in short. One from before a change says so. */
const answerOf = ({
  verdict,
  outdated,
}: Pick<NonNullable<JobSummary["verdict"]>, "verdict" | "outdated">) =>
  VERDICTS[verdict].replace("'", "’") + (outdated ? BEFORE : "");

/** Where the opened job is in its list: "12 of 34". */
const place = ({ offset, index, total }: Find) =>
  `${formatNumber(offset + index + 1)} of ${formatNumber(total)}`;

/** The decision about a job, the one that matters most first. */
function Decision({
  job,
  find,
  brief,
}: {
  job: JobSummary;
  find: Find;
  /** On a phone there is room for two. */
  brief?: boolean;
}) {
  const offline = useOffline();
  if (job.triage === "shortlisted")
    return job.application ? (
      <a
        className="ch-btn main"
        href={href("application", { id: job.application.id })}
      >
        See your application
      </a>
    ) : null;
  const [first, ...rest] = choicesOf(job);
  const all = [
    first,
    ...(isHidden(job) && !brief ? (["shortlisted"] as const) : []),
    ...rest,
  ];
  return all.map((choice, index) => (
    <Button
      key={choice}
      main={!index}
      disabled={offline}
      onClick={once(() => void find.decide([job], choice))}
    >
      {choice === "shortlisted" && <PenIcon />}
      {DECIDE[choice]}
    </Button>
  ));
}

/** The opinion in short. It takes the focus when the check the person asked for ends. */
const Lead = ({ children }: { children: ReactNode }) => (
  <div className="ch-lead" tabIndex={-1}>
    {children}
  </div>
);

/** What the AI, or the person, made of a job, with what it stands on. */
function Opinion({ job, finder }: { job: Job; finder: Finder }) {
  const { verdict } = job;
  if (job.triage === "dismissed")
    return (
      <>
        <Lead>Put aside</Lead>
        <p>
          <bdi>{asideLine(job.dismissal)}.</bdi>{" "}
          <bdi>{job.dismissal?.reason || "No reason written."}</bdi>
        </p>
      </>
    );
  if (job.triage === "shortlisted")
    return (
      <>
        <Lead>You circled this one</Lead>
        <p>It has a place on your street now.</p>
      </>
    );
  if (!verdict) return <CheckStatus job={job} />;
  const counted = pointsLine(verdict);
  const answer = (
    <Answer verdict={verdict} points={pointsOf(verdict)} finder={finder} />
  );
  return (
    <>
      <Lead>
        {answerOf(verdict)}
        {!verdict.outdated &&
          verdict.verdict !== "maybe" &&
          " what you look for"}
      </Lead>
      <p className="reason no-phone">
        <bdi>{capMarks(verdict.reason)}</bdi>
      </p>
      {/* On a phone the points stand below the title. */}
      {counted ? (
        <div className="no-phone">
          <div className="stack">
            <p>{counted}</p>
            {answer}
          </div>
        </div>
      ) : (
        answer
      )}
      {verdict.judged_by && (
        <p className="ch-soft checked">
          <bdi>{checkedLine(verdict)}</bdi>
        </p>
      )}
      {job.group?.refusal && <CheckStatus job={job} />}
    </>
  );
}

const whyRefused = {
  reason_too_long: "The agent’s reason was longer than 600 characters.",
  verdict_reason: "Chai could not use the agent’s reason.",
  verdict_rows: "The agent did not explain how you match the points in the ad.",
  tool_violation: "The agent tried to use a tool during the check.",
  posting_incomplete:
    "The agent said the job fits, but part of the ad is missing.",
  quote_not_found:
    "The agent gave no quote from the ad that showed why the job doesn’t fit.",
  schema_rejected: "Chai could not read the agent’s answer.",
  validation: "The agent’s answer was incomplete or in the wrong form.",
  failed: "Nothing has changed here.",
};

/** Why the last check gave no opinion, or what the job waits for. */
function CheckStatus({ job }: { job: Job }) {
  const { data } = useMatching();
  const hold =
    data && holdOf(needsPermission(data) ? { ...data, enabled: true } : data);
  const refusal = job.group?.refusal;
  const asked = isAsked(data, job);
  if (refusal && !asked)
    return (
      <>
        {!job.verdict && <Lead>The check gave no opinion</Lead>}
        <p>
          {job.verdict &&
            (refusal === "failed"
              ? "The check gave no opinion. "
              : "The last check gave no opinion. ")}
          {whyRefused[refusal]}{" "}
          {hold && (!data.harness || needsPermission(data)) && (
            <a className="ch-link" href={hold.to}>
              {hold.act}
            </a>
          )}
        </p>
      </>
    );
  if (job.verdict) return null;
  return (
    <>
      <Lead>Not checked</Lead>
      {asked ? null : job.signals.no_longer_listed ? (
        <p>
          This ad is no longer listed, so AI does not check it by itself. You
          decide.
        </p>
      ) : job.group?.why === "old" ? (
        <p>
          This ad is older than {OLDEST_CHECKED} days, so AI does not check it
          by itself. You decide.
        </p>
      ) : hold ? (
        <p>
          {notNow(hold, nameOf(data))} You decide.{" "}
          <a className="ch-link" href={hold.to}>
            {hold.act}
          </a>
        </p>
      ) : (
        data && (
          <p>
            Chai uses your job titles and profile to choose which new ads to
            check first.
          </p>
        )
      )}
    </>
  );
}

/** What stands in the way of a fair look: another record, or half a text. */
function Callouts({
  job,
  find,
  open,
}: {
  job: Job;
  find: Find;
  open: OpenSheet;
}) {
  const offline = useOffline();
  const id = job.signals.duplicate?.job_id;
  const otherId = typeof id === "string" ? id : null;
  const { other, reasons } = useDuplicate(job.id, otherId);
  return (
    <>
      {other && (
        <div className="ch-trouble">
          <div className="stack s">
            <strong>
              This may be the same job as{" "}
              <a href={href("jobs", {}, { job: other.id })}>{titleOf(other)}</a>
              {other.company && ` at ${other.company}`}, found{" "}
              {onDay(other.created_at)}.
            </strong>
            {reasonsLine(reasons) && <span>{reasonsLine(reasons)}</span>}
            <div className="ch-acts">
              <Button
                atComputer
                disabled={offline}
                onClick={() => void find.merge(job, other)}
              >
                Merge into one job
              </Button>
              <TextButton
                disabled={offline}
                onClick={() => void find.keepBoth(job, other)}
              >
                Keep both
              </TextButton>
            </div>
          </div>
        </div>
      )}
      {job.complete === false && job.url && !job.posting.trim() ? (
        <Unread key={job.url} job={job} url={job.url} open={open} />
      ) : (
        job.complete === false && (
          <div className="ch-trouble">
            <div className="stack s">
              <strong>Only the first part of this ad could be read.</strong>
              <span>Paste the whole text to get a fair verdict.</span>
              <div className="ch-acts">
                <Button
                  disabled={offline}
                  onClick={() => open({ kind: "correct", job })}
                >
                  Paste the full text
                </Button>
                <AdLink job={job} aria-keyshortcuts="O" />
              </div>
            </div>
          </div>
        )
      )}
      {!other && job.complete !== false && <hr />}
    </>
  );
}

/** What the marks of an ad mean, as far as it has them, and if they are from before a change. */
function MarkKey({ marks, old }: { marks: readonly Mark[]; old?: boolean }) {
  const kinds = Object.values(SAYS).flatMap(
    (says) => marks.find(({ note }) => note === says) ?? [],
  );
  if (!kinds.length) return null;
  return (
    <p className="mark-key">
      Marked in this ad{old && BEFORE}:{" "}
      {kinds.map(({ kind, note }) => (
        <Fragment key={note}>
          <MarkedAs kind={kind}>{note}</MarkedAs>{" "}
        </Fragment>
      ))}
    </p>
  );
}

/** The job itself: its ad in the middle, what was made of it at the side. */
function Opened({
  job,
  loading,
  behind,
  find,
  open,
}: {
  job: Job;
  /** Only its row is known yet. */
  loading: boolean;
  /** It changed and could not be read again: how to try once more. */
  behind?: () => void;
  find: Find;
  open: OpenSheet;
}) {
  const offline = useOffline();
  // Nobody waits for a sheet once it is asked for.
  useEffect(() => void import("./JobSheets"), []);
  const { verdict } = job;
  // The words somebody looks for belong to this job, not to the one opened next.
  const [sought, seek] = useState({ job: "", quote: "" });
  const at = sought.job === job.id ? sought.quote : undefined;
  // What is known of an older text says nothing about this one.
  const marks = verdict && !loading && !behind ? marksOf(verdict) : [];
  const marked = [titleOf(job), job.posting].flatMap((text) =>
    marksIn(text, marks).map(({ mark }) => mark),
  );
  const article = useRef<HTMLElement>(null);
  const finder: Finder = (wanted) =>
    marked.some(({ quote }) => quote === wanted)
      ? (quote) => {
          flushSync(() => seek({ job: job.id, quote }));
          const words = article.current?.querySelector<HTMLElement>(".q.at");
          words?.focus({ preventScroll: true });
          words?.scrollIntoView({ block: "center" });
        }
      : undefined;
  const listed = !loading && listedLine(job);
  const counted =
    job.triage === "new" && !loading && !behind && pointsLine(verdict);
  // On a phone the facts are below the ad.
  const pay = inSentences([payOf(job)]);
  const read = find.seen.has(job.id);
  // It stands where the person decides: beside the buttons, on a phone below the title.
  // Without the whole text the ad is read there first: then the notice about it has the link.
  const toAd = (behind || job.complete !== false) && (
    <AdLink job={job} aria-keyshortcuts="O" />
  );
  return (
    <>
      <article ref={article} className="stack">
        <div>
          <h1
            id="job-title"
            tabIndex={-1}
            className="job-title"
            lang={langOf(job)}
          >
            <AdLine text={titleOf(job)} marks={marks} at={at} />
          </h1>
          <p className="job-place any">{placeOf(job)}</p>
          <p className="ch-soft">
            {pay && <bdi className="only-phone">{pay} </bdi>}
            {adDates(job).map((date) => (
              <Fragment key={date.label}>
                <time dateTime={date.at} title={formatFull(date.at)}>
                  {`${adDateText(date)}.`}
                </time>{" "}
              </Fragment>
            ))}
            {listed && `${listed}.`}
          </p>
        </div>
        <div className="only-phone">
          {job.triage === "new" && verdict && (
            <Verdict is={verdict.verdict === "no_fit" ? "no" : verdict.verdict}>
              <bdi>{capMarks(verdict.reason)}</bdi>
              {verdict.outdated && " Checked before a change."}
            </Verdict>
          )}
          {verdict && counted && (
            <details key={job.id}>
              <summary className="fold">{counted}</summary>
              <div className="stack inside">
                <Answer
                  verdict={verdict}
                  points={pointsOf(verdict)}
                  finder={finder}
                />
              </div>
            </details>
          )}
          {toAd}
        </div>
        {behind ? (
          <Trouble short="This job changed, and could not be read again.">
            <TextButton onClick={behind}>Try again</TextButton>
          </Trouble>
        ) : loading ? (
          <Waiting>Reading the ad</Waiting>
        ) : (
          <>
            <Callouts job={job} find={find} open={open} />
            <MarkKey marks={marked} old={verdict?.outdated} />
            {job.posting.trim() ? (
              <JobText
                text={job.posting}
                lang={langOf(job)}
                marks={marks}
                at={at}
              />
            ) : (
              <p>This job has no text yet.</p>
            )}
            <div className="stack s">
              <Past key={job.id} job={job} />
              <div className="ch-row last-row">
                <Menu
                  name={`More for ${titleOf(job)}`}
                  items={[
                    {
                      label: "Correct details",
                      disabled: offline,
                      run: () => open({ kind: "correct", job }),
                    },
                    {
                      label: "Merge with another job",
                      disabled: offline,
                      atComputer: true,
                      run: () => open({ kind: "merge", job }),
                    },
                    {
                      label: "Where this job was found",
                      run: () => open({ kind: "found", job }),
                    },
                    {
                      label: read ? "Mark as not read" : "Mark as read",
                      run: () => find.mark([job.id], !read),
                    },
                    {
                      label: "Forget for good",
                      hint: job.application_count
                        ? "With its application, papers and notes."
                        : "With its notes.",
                      disabled: offline,
                      last: true,
                      atComputer: true,
                      run: () => open({ kind: "forget", jobs: [job] }),
                    },
                  ]}
                />
              </div>
            </div>
          </>
        )}
      </article>
      <aside className="stack l" aria-label="What to make of it">
        <section className="ch-note">
          <div className="stack">
            <Opinion job={job} finder={finder} />
            {!loading && <CheckNow key={job.id} job={job} />}
            <div className="no-phone">
              <div className="ch-acts">
                <Decision job={job} find={find} />
                {toAd}
              </div>
            </div>
          </div>
        </section>
        {!loading && <SiteFacts job={job} />}
        {!loading && <Employer key={job.id} job={job} />}
      </aside>
    </>
  );
}

/** One job of the list on a page of its own, with the others beside it. */
export default function JobPage({
  find,
  open,
}: {
  find: Find;
  open: OpenSheet;
}) {
  const { view, index, rows, offset, after, move } = find;
  const { query, job, behind, gone } = find.opened;
  const name =
    view.section === "dismissed"
      ? "Put aside"
      : view.section === "all"
        ? "All jobs"
        : view.group
          ? groupLabel(view.group)
          : "New jobs";
  // Another job starts to be read at its name.
  useEffect(() => {
    const at = document.activeElement;
    if (!at || at === document.body || at.id === "content")
      document.getElementById("job-title")?.focus({ preventScroll: true });
  }, [view.job, job?.id, gone]);
  return (
    <>
      <div className="ch-row wrap toolrow way">
        <span>
          <TextButton onClick={find.close}>Back to the jobs</TextButton>
        </span>
        <span className="ch-acts">
          <span className="in-short no-phone">{index >= 0 && place(find)}</span>
          <Button
            disabled={index < 0 || offset + index === 0}
            onClick={() => move(-1)}
          >
            Previous
          </Button>
          <Button
            disabled={!after && index === rows.length - 1}
            onClick={() => move(1)}
          >
            Next
          </Button>
        </span>
      </div>
      {job ? (
        <>
          <div className="cols job">
            <Beside find={find} name={name} />
            <Opened
              job={job}
              loading={query.isPlaceholderData || behind}
              behind={behind ? () => void query.refetch() : undefined}
              find={find}
              open={open}
            />
          </div>
          {(job.triage !== "shortlisted" || job.application) && (
            <div className="thumb only-phone">
              <Decision job={job} find={find} brief />
            </div>
          )}
        </>
      ) : gone ? (
        <div className="gone">
          <div className="stack nothing">
            <h1 id="job-title" tabIndex={-1} className="ch-sign">
              This job is no longer here
            </h1>
            <p>It may have been forgotten or merged with another one.</p>
            <div className="ch-acts">
              <a className="ch-btn main" href={href("jobs")}>
                Back to Jobs
              </a>
            </div>
          </div>
        </div>
      ) : query.isError ? (
        <Trouble
          page
          title="Could not open this job"
          onRetry={() => void query.refetch()}
          trying={query.isFetching}
        >
          Chai did not answer. Nothing is lost. Try again in a moment.
        </Trouble>
      ) : (
        <Waiting>Opening the ad</Waiting>
      )}
    </>
  );
}
