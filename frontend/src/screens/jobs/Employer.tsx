import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { POLL_MS } from "../../query/query";
import { part } from "../../shell/part";
import { href } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { inert, plural } from "../../ui/format";
import { hostOf } from "../../ui/host";
import { Over } from "../../ui/Over";
import { SiteLink } from "../../ui/SiteLink";
import { Trouble } from "../../ui/Trouble";
import {
  deskHref,
  ENDS,
  STAGE_NAMES,
  type StageKey,
} from "../applications/words";
import { searchLine, useLookup } from "../ai/CompanySearch";
import { PROGRAMS } from "../ai/programNames";
import { useHarness } from "../ai/useHarness";
import { jobLink } from "./link";
import type { Job } from "./model";
import { Checks, Reason } from "./Checks";
import { actorPhrase, checksOf, dayText } from "./summary";

const LookUp = part(() => import("./LookUp"), null);
/** How long a job is open before chai looks its company up. */
const READ_MS = 5_000;
const number = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 17 });

/** Keep fractional rates and one-sided offers as the ad gives them. */
function payLine({ currency, period, min, max }: Schema<"ReadPay">) {
  const amount =
    min === null
      ? `up to ${number.format(max!)}`
      : max === null
        ? `from ${number.format(min)}`
        : min === max
          ? number.format(min)
          : `${number.format(min)} to ${number.format(max)}`;
  return `${amount} ${currency} ${period === "hour" ? "an" : "a"} ${period}`;
}

/** A circled job need not have been sent. A missing reply is no outcome. */
function historyLine(app: Schema<"EmployerApplication">) {
  const {
    applied_at,
    first_recorded_reply,
    stage,
    recorded_outcome,
    closed_on,
  } = app;
  const lines = [];
  if (applied_at) lines.push(`Applied on ${dayText(applied_at)}`);
  if (first_recorded_reply)
    lines.push(`First recorded reply on ${dayText(first_recorded_reply)}`);
  if (stage === "applied" && !first_recorded_reply)
    lines.push("No reply recorded");
  if (stage === "shortlisted") lines.push("Circled");
  else if (stage === "closed") {
    const day = closed_on ? ` on ${dayText(closed_on)}` : "";
    const choice = recorded_outcome ? ` with “${ENDS[recorded_outcome]}”` : "";
    lines.push(`Closed${day}${choice}`);
  } else if (stage !== "applied" || !applied_at)
    lines.push(STAGE_NAMES[stage as StageKey]);
  return lines.join(". ") + ".";
}

/** Render the saved ads only once their fold has been opened. */
function OtherAds({ ads }: { ads: Schema<"OtherJob">[] }) {
  const checks = checksOf(ads.map(({ fit }) => ({ verdict: fit })));
  return (
    <>
      <Checks {...checks} />
      {ads.map((ad) => (
        <div key={ad.id}>
          <a
            className="ch-link"
            href={href("jobs", {}, jobLink(ad.id, ad.triage))}
          >
            <bdi>{inert(ad.title)}</bdi>
          </a>
          <p>
            <bdi>{inert(ad.company)}</bdi>
            {ad.triage === "dismissed" && " · Put aside"}
            {ad.likely_duplicate && " · Possible duplicate"}
          </p>
          {ad.fit && (
            <p>
              <strong>Fits.</strong> <Reason verdict={ad.fit} by={checks.by} />
            </p>
          )}
        </div>
      ))}
    </>
  );
}

/** Keep long notes and the lookup of their titles inside the fold. */
function Notes({ job, employer }: { job: Job; employer: Schema<"Employer"> }) {
  const titles = new Map(
    employer.other_jobs.map(({ id, title }) => [id, title]),
  );
  return employer.notes.map((note) => (
    <div key={note.id}>
      <strong>
        <bdi>{inert(titles.get(note.job_id) ?? job.title)}</bdi>
      </strong>
      <p className="ch-soft">
        {dayText(note.created_at)} {actorPhrase(note.author)}
      </p>
      <p className="note">
        <bdi>{inert(note.body)}</bdi>
      </p>
    </div>
  ));
}

/** A read of its own so that the ad never waits for the employer. */
export default function Employer({ job }: { job: Job }) {
  const { data: preview, write, trouble } = useLookup(job.id);
  const { program, provider, choosing } = useHarness(!!preview?.due);
  const [stayed, setStayed] = useState(false);
  const running = useRef(false);
  const started = useRef(false);
  const title = useRef<HTMLHeadingElement>(null);
  const [asking, ask] = useState<"press" | "look">();
  const [forget, setForget] = useState<Schema<"LookupChange">>();
  const { data, isError, refetch } = useQuery({
    queryKey: ["jobs", "employer", job.id, job.company],
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/jobs/{job_id}/employer", {
          params: { path: { job_id: job.id } },
          signal,
        }),
      ),
    refetchInterval: POLL_MS,
    gcTime: 0,
  });
  // The run can finish between two polls of the saved result.
  useEffect(() => {
    if (running.current && !preview?.running) void refetch();
    running.current = !!preview?.running;
  }, [preview?.running, refetch]);
  useEffect(() => {
    const timer = setTimeout(() => setStayed(true), READ_MS);
    return () => clearTimeout(timer);
  }, []);
  const { mutate } = write;
  // Reading a job marked Fits is enough, once. Without a yes nothing starts and nothing is asked.
  useEffect(() => {
    // Who pressed a button here decides there.
    if (asking) started.current = true;
    if (!stayed || !preview?.due || started.current) return;
    if (choosing || !program?.permission?.current) return;
    started.current = true;
    mutate({
      action: "open",
      job_id: job.id,
      digest: preview.digest,
      provider,
      account: program.account,
      login_version: program.login_version ?? null,
    });
  }, [stayed, asking, preview, choosing, program, provider, job.id, mutate]);
  if (isError)
    return (
      <Trouble short="Could not read the saved ads for this employer.">
        <TextButton onClick={() => void refetch()}>Try again</TextButton>
      </Trouble>
    );
  if (!data) return null;
  const { profile, employer } = data;
  const local = employer?.names.includes(job.company) && employer;
  const search = preview?.sent && preview.code !== "demo" ? preview : undefined;
  if (!local && !profile && !search && !trouble) return null;
  const line = search && searchLine(search);
  return (
    <section className="stack any" aria-labelledby="employer">
      <h2 id="employer" ref={title} tabIndex={-1} className="ch-lead">
        At this employer
      </h2>
      {profile && <WebLines profile={profile} />}
      {trouble ||
        (search && (
          <div className="stack s">
            {line && <p role="status">{line}</p>}
            <div className="ch-acts">
              <Button
                busy={
                  search.running === "company"
                    ? "Searching"
                    : (search.running || write.isPending) && "Please wait"
                }
                onClick={() => ask("press")}
              >
                {profile ? "Look again" : "Look up this company"}
              </Button>
              <TextButton onClick={() => ask("look")}>See what goes</TextButton>
              {profile && (
                <TextButton
                  atComputer
                  disabled={write.isPending}
                  onClick={() =>
                    setForget({
                      action: "delete",
                      job_id: job.id,
                      digest: search.digest,
                      expected_version: profile.version,
                    })
                  }
                >
                  Forget this
                </TextButton>
              )}
            </div>
            {asking && (
              <LookUp
                job_id={job.id}
                look={asking === "look"}
                send={write.mutateAsync}
                onClose={() => ask(undefined)}
              />
            )}
            {forget && (
              <Over
                title="Forget a company search"
                onClose={() => setForget(undefined)}
              >
                <h2 className="ch-sign">Forget this company search?</h2>
                <p>
                  Remove web results and stop automatic searches for every
                  employer with this name, in all cities? Your ads and notes
                  stay.
                </p>
                <div className="foot">
                  <Button onClick={() => setForget(undefined)}>Keep it</Button>
                  <Button
                    onClick={() => {
                      setForget(undefined);
                      mutate(forget, {
                        onSuccess: () => title.current?.focus(),
                      });
                    }}
                  >
                    Forget it
                  </Button>
                </div>
              </Over>
            )}
          </div>
        ))}
      {local && profile && <h3 className="ch-lead">Already in chai</h3>}
      {local && <Saved job={job} employer={local} />}
    </section>
  );
}

/** Number pages in reading order. The router owns the hash, so move focus directly. */
function WebLines({ profile }: { profile: Schema<"CompanyProfile"> }) {
  const groups = Object.entries({
    "What they do": ["product", "size"],
    "Working there": ["experience", "office"],
    Pay: ["pay"],
    News: ["news"],
    "What to ask": ["question"],
  });
  const sources: Schema<"SourceLine">[] = [];
  return (
    <div className="stack">
      <h3 className="ch-lead">From the web</h3>
      {groups.map(([heading, kinds]) => {
        const lines = profile.lines.filter((line) => kinds.includes(line.kind));
        return (
          lines.length > 0 && (
            <div key={heading}>
              <strong>{heading}</strong>
              {lines.map((line) => {
                const index = sources.findIndex(
                  (item) => item.url === line.url,
                );
                const number =
                  index >= 0
                    ? index + 1
                    : hostOf(line.url) && sources.push(line);
                return (
                  <p key={line.text}>
                    <bdi>{inert(line.text)}</bdi>
                    {number && (
                      // The spaces that do not break hold its place at the last word.
                      <span className="source-mark">
                        {"\u00a0".repeat(4)}
                        <TextButton
                          aria-label={`Source ${number}, ${inert(line.site)}`}
                          onClick={() => {
                            const link = document.getElementById(
                              `source-${number}`,
                            );
                            link?.focus();
                            link?.scrollIntoView({ block: "center" });
                          }}
                        >
                          <sup>{number}</sup>
                        </TextButton>
                      </span>
                    )}
                  </p>
                );
              })}
            </div>
          )
        );
      })}
      {sources.length > 0 && (
        <div className="ch-soft sources">
          <span>Sources</span>
          {sources.map(({ url, site, date }, i) => (
            <span key={url}>
              <SiteLink id={`source-${i + 1}`} url={url}>
                <span>
                  {i + 1} <bdi>{inert(site)}</bdi>,{" "}
                  {date ? dayText(date) : "No date given"}
                </span>
              </SiteLink>
            </span>
          ))}
        </div>
      )}
      <p className="ch-soft web-check">
        On {dayText(profile.checked_at)}, {PROGRAMS[profile.program].name}{" "}
        {profile.lines.length
          ? "found this on the web. Open the source before relying on it."
          : "found nothing on the web."}
        {profile.outdated && " Out of date."}
        {profile.attempted_at &&
          ` Searched again on ${dayText(profile.attempted_at)}. Showing earlier results.`}
      </p>
    </div>
  );
}

/** Local facts can be absent even when the web search found something. */
function Saved({ job, employer }: { job: Job; employer: Schema<"Employer"> }) {
  const {
    names,
    name_match_only,
    reviewed_name,
    cities,
    industries,
    careers,
    applications,
    other_jobs,
    ads,
    ads_with_pay,
    ads_with_unclear_pay,
    pay,
    notes,
  } = employer;
  const fits = other_jobs.filter((job) => job.fit).length;
  return (
    <>
      <div className="stack s">
        {ads > 1 && (
          <p>
            {name_match_only ? "Same name" : "Same board"} in{" "}
            {plural(ads, "saved ad")}.
          </p>
        )}
        <p>
          <bdi>{inert(names.join(" · "))}</bdi>
        </p>
        {name_match_only && (ads > 1 || reviewed_name) && (
          <p>These may be different employers.</p>
        )}
      </div>
      {reviewed_name && (
        <div>
          <strong>On the reviewed list</strong>
          <p>
            <bdi>{reviewed_name}</bdi>
          </p>
          <p>
            {industries.join(", ")}
            {cities.length > 0 && ` · ${cities.join(", ")}`}
          </p>
          <SiteLink url={careers}>Careers page</SiteLink>
        </div>
      )}
      {applications.length > 0 && (
        <div>
          <strong>Your recorded applications</strong>
          {applications.map((app) => (
            <div key={app.id}>
              <a className="ch-link" href={deskHref(app.id)}>
                <bdi>{inert(app.title)}</bdi>
              </a>
              <p>{historyLine(app)}</p>
            </div>
          ))}
        </div>
      )}
      {(ads_with_pay > 0 || ads_with_unclear_pay > 0) && (
        <div>
          {ads_with_pay > 0 && (
            <strong>
              Job sites or checks gave pay for {ads_with_pay} of{" "}
              {plural(ads, "saved ad")}.
            </strong>
          )}
          {pay.map(payLine).map((line) => (
            <p key={line}>{line}</p>
          ))}
          {ads_with_unclear_pay > 0 && (
            <p>
              Pay was unclear in {plural(ads_with_unclear_pay, "saved ad")}.
            </p>
          )}
        </div>
      )}
      {(other_jobs.length > 0 || notes.length > 0) && (
        <div>
          {other_jobs.length > 0 && (
            <Fold
              title={
                plural(other_jobs.length, "other saved ad") +
                (fits ? `, ${fits} marked “Fits”` : "")
              }
            >
              <OtherAds ads={other_jobs} />
            </Fold>
          )}
          {notes.length > 0 && (
            <Fold title={plural(notes.length, "note")}>
              <Notes job={job} employer={employer} />
            </Fold>
          )}
        </div>
      )}
      <div>
        <p>Search for the name on these sites. Each opens in a new tab.</p>
        <div className="ch-acts">
          <SiteLink url="https://www.kununu.com/de/search">Kununu</SiteLink>
          <SiteLink url="https://www.glassdoor.com/Reviews/index.htm">
            Glassdoor
          </SiteLink>
          <SiteLink url="https://www.levels.fyi/companies">Levels.fyi</SiteLink>
        </div>
      </div>
    </>
  );
}
