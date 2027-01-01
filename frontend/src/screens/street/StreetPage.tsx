import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useSetup } from "../../query/setup";
import { useLastMatching } from "../../query/shell";
import { useUpdates } from "../../query/updates";
import { loaded } from "../../shell/Broken";
import { Main } from "../../shell/Main";
import { useShell } from "../../shell/context";
import { OldData } from "../../shell/OldData";
import { href, navigate, useRoute } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { dayName, formatNumber, isoDay } from "../../ui/format";
import { useChoice } from "../../ui/look";
import { Waiting } from "../../ui/Trouble";
import { useLocalDay } from "../../ui/useLocalDay";
import { StartLink } from "../sources/StartNotice";
import {
  deskHref,
  languageOf,
  lineHref,
  nameOf,
  nextWords,
  NO_REPLY_DAYS,
  type ApplicationRow,
} from "../applications/words";
import { useApplications, useNewJobs } from "./data";
import { SHOWN, standing, thingsSign, thingsToday } from "./model";
import { FirstSteps, Picked, Status } from "./Note";
import { Paper } from "./Paper";
import { Failed, NotRead, Part } from "./Part";
import { Street } from "./Street";
import { walk } from "./walk";

const Things = lazy(() => loaded(() => import("./Things")));

/** How the applications stand: a few of them, and the way to all. */
function Standing({ apps }: { apps: ApplicationRow[] }) {
  const open = apps.filter((app) => app.stage !== "closed").length;
  if (!apps.length)
    return (
      <p>Your street is empty. Circle a job to put up the first building.</p>
    );
  return (
    <>
      {open ? (
        <div className="ch-rows standing">
          {standing(apps).map((app) => (
            <div key={app.id} className="ch-row">
              <div className="grow">
                <a href={lineHref(app)} lang={languageOf(app)}>
                  <strong>{nameOf(app)}</strong>
                </a>
                <div>{nextWords(app)}</div>
                {app.last_reply?.kind === "other" &&
                  (app.snoozed_until ?? "") <= isoDay() && (
                    <a
                      className="ch-link"
                      href={deskHref(app.id) + "?tab=notes"}
                    >
                      Open Notes · {dayName(String(app.last_reply.date))}
                    </a>
                  )}
              </div>
              <Status app={app} />
            </div>
          ))}
        </div>
      ) : (
        <p>None is open now.</p>
      )}
      <div className="ch-acts">
        <a className="ch-btn" href={href("applications")}>
          {open > SHOWN
            ? `All ${formatNumber(open)} open applications`
            : apps.length > 1
              ? `All ${formatNumber(apps.length)} applications`
              : "All applications"}
        </a>
      </div>
    </>
  );
}

/**
 * Street, in one look: what needs the person today, what is new, and how
 * the applications stand. A building they go to takes the place of today.
 */
function MyStreet() {
  const { demo } = useShell();
  const updates = useUpdates(!demo);
  // Days read differently after midnight, also when nothing else changed.
  useLocalDay();
  const applications = useApplications("activity");
  const jobs = useNewJobs();
  const reads = [applications, jobs];
  const setup = useSetup();
  const checks = useLastMatching();
  const ready =
    checks?.before_start &&
    (checks.waiting ||
      checks.before_start.reviewed ||
      Object.keys(checks.before_start.sources).length);
  const walkway = useRef<HTMLDivElement>(null);
  const asked = useRoute().query.get("building");
  const apps = applications.data?.items;
  const lost = applications.isError && !apps;
  const picked = apps?.find((app) => app.id === asked && app.on_street);

  const things = thingsToday(
    apps ?? [],
    applications.data?.no_reply?.days ?? NO_REPLY_DAYS,
  );
  const next = setup.loaded && setup.items.find((item) => !item.done);
  const empty = apps?.length === 0;
  // Start all reads together. Never hold the day's work for a slow update check.
  const [elapsed, setElapsed] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setElapsed(true), 180);
    return () => clearTimeout(timer);
  }, []);
  const opening =
    !demo &&
    !elapsed &&
    !empty &&
    (applications.isPending || updates.isPending);
  const first = next && empty;
  if (next)
    things.push({
      title: "Finish the first steps",
      text: `${setup.done} of ${setup.total} done. Next, ${next.title[0].toLowerCase()}${next.title.slice(1)}`,
      action: next.action,
      href: href("setup", {}, { step: next.step }),
      apps: [],
    });
  /** Say nothing is scheduled only when everything was read. */
  const known = apps && (things.length > 0 || setup.loaded);

  /** Go to a building, or back to the tea house. The address keeps it. */
  const pick = (id: string | null) =>
    navigate(href("street", {}, { building: id ?? undefined }), {
      replace: true,
    });

  /** What today asks for, or why that is not known. */
  function today() {
    if (first) return <FirstSteps setup={setup} reviewing={!!ready} />;
    if (ready && empty)
      return <p>Review your profile, sites and job checks.</p>;
    if (known)
      return (
        <Suspense fallback={<Waiting>Looking at what needs you</Waiting>}>
          <Things things={things} />
        </Suspense>
      );
    if (lost)
      return (
        <Failed
          main
          again={() => reads.forEach((read) => read.isError && read.refetch())}
          trying={reads.some((read) => read.isFetching)}
        />
      );
    if (apps && setup.error)
      return <Failed main again={setup.retry} alone={!jobs.isError} />;
    return <Waiting>Looking at what needs you</Waiting>;
  }

  return (
    <>
      <OldData reads={reads} />
      <Street
        apps={apps}
        picked={picked?.id ?? null}
        onPick={pick}
        walkway={walkway}
      />
      <Main>
        <h1 className="unseen">Street</h1>
        <div className="cols street" hidden={opening}>
          {picked ? (
            <Picked
              key={picked.id}
              app={picked}
              onBack={() => {
                pick(null);
                walkway
                  .current!.querySelector("button")!
                  .focus({ preventScroll: true });
              }}
            />
          ) : (
            <Part
              note
              sign={
                ready && empty
                  ? "Before chai starts"
                  : first
                    ? "Three steps and chai is ready"
                    : known
                      ? thingsSign(things)
                      : "Today"
              }
            >
              {!!ready && (
                <StartLink className={empty ? "ch-btn main" : "ch-btn"} />
              )}
              {today()}
              {checks?.before_start && !ready && (
                <StartLink className="ch-link" />
              )}
            </Part>
          )}
          <Part sign="New in the paper">
            {jobs.data ? (
              <Paper
                jobs={jobs.data}
                before={setup.facts.jobs > 0}
                led={!!next && next.step === "jobs"}
              />
            ) : jobs.isError && lost ? (
              <NotRead />
            ) : jobs.isError ? (
              <Failed
                again={jobs.refetch}
                trying={jobs.isFetching}
                alone={!applications.isError}
              />
            ) : (
              <Waiting>Reading the new ads</Waiting>
            )}
          </Part>
          <Part
            sign="Applications"
            end={
              !!apps?.length && (
                <TextButton onClick={() => walk(walkway.current!)}>
                  Walk along the street
                </TextButton>
              )
            }
          >
            {apps ? (
              <Standing apps={apps} />
            ) : lost ? (
              <NotRead />
            ) : (
              <Waiting>Reading your applications</Waiting>
            )}
          </Part>
        </div>
      </Main>
    </>
  );
}

/** Street, or the plain list for who chose "List only". */
export default function StreetPage() {
  const [only] = useChoice("list-only");
  useEffect(() => {
    if (only === "yes") navigate(href("applications"), { replace: true });
  }, [only]);
  return only === "yes" ? (
    <Main>
      <Waiting>Opening your list</Waiting>
    </Main>
  ) : (
    <MyStreet />
  );
}
