import { useEffect, useState, type ReactNode } from "react";
import { onDevice } from "../../api/client";
import { href, useRoute } from "../../shell/router";
import { TextButton } from "../../ui/Button";
import { countryName } from "../../ui/countries";
import { plural } from "../../ui/format";
import { languageName } from "../../ui/languages";
import { recordsOf } from "../profile/records";
import { staysOut } from "../profile/StaysOut";
import { useQuestions } from "../profile/questions";
import { allSkills, groups } from "../profile/model";
import { AtLogin } from "../settings/AtLogin";
import { kindOf, together } from "../sources/model";
import { lookedInto, scheduleWords } from "../sources/words";
import { within } from "../sources/city";
import { fromCv } from "./fromCv";
import { aboutFrom, otherSentences } from "./model";
import type { Seen } from "./Review";

/** One part of the sheet and the way back to its editor. */
function Row({
  title,
  to,
  children,
}: {
  title: string;
  to: "profile" | "preferences" | "sources" | "ai";
  children: ReactNode;
}) {
  const returnTo = useRoute().query.get("part");
  useEffect(() => {
    if (returnTo === to) document.getElementById(to)?.focus();
  }, [returnTo, to]);
  return (
    <section className="any" aria-labelledby={to}>
      <div className="ch-row">
        <h2 className="ch-lead" tabIndex={-1} id={to}>
          {title}
        </h2>
        <a
          className="ch-link"
          href={
            to === "ai"
              ? href("settings", {}, { section: "preparation", from: "review" })
              : href(to, {}, { from: "review" })
          }
        >
          Change
        </a>
      </div>
      {children}
    </section>
  );
}

/** What the person supplied, separate from the work they want. */
function About({ profile, entries, highlights, wishes, list }: Seen) {
  const cv = fromCv(entries, "");
  const languages = [
    ...(cv?.languages.map(({ code }) => languageName(code)) ?? []),
    ...(cv?.unread ?? []),
  ];
  const spoken = wishes.settings.spoken_languages.map(languageName);
  const skills = allSkills(
    entries.map(({ kind, skills, title }) => ({
      skills: kind === "skill" && !skills.length ? [title] : skills,
    })),
  );
  const records = recordsOf(entries, highlights, []);
  const left = records.flatMap((record) => record.checks);
  const waiting = records.filter((record) =>
    record.checks.some((f) => f.needs_check),
  );
  const questions = useQuestions().data?.length;
  const lines = (name: string) =>
    wishes.sections.find((s) => s.section === name)?.items.map((i) => i.text) ??
    [];
  const wanted = lines("looking_for");
  const out = lines("ruled_out");
  const { work: role, place } = aboutFrom(profile, wishes);
  const work = profile.headline || cv?.jobs.find((job) => job.dates)?.title;
  const undated = entries.find(
    (e) =>
      e.kind === "experience" &&
      e.visibility === "visible" &&
      !e.dates?.start &&
      !e.dates?.end,
  );
  return (
    <>
      <Row title="Profile" to="profile">
        <p>
          {[profile.name || "No name yet", work].filter(Boolean).join(", ")}
        </p>
        {undated && (
          <p>No dates for {undated.organization || undated.title}.</p>
        )}
        <p>
          {(languages.length ? languages : spoken).join(", ") ||
            "No languages listed"}
        </p>
        <p>
          {plural(entries.length, "entry", "entries")} ·{" "}
          {skills.length ? plural(skills.length, "skill") : "No skills listed"}
          {!left.length &&
            entries.some((e) => e.visibility !== "hidden") &&
            " · All facts checked"}
        </p>
        {left.length > 0 && (
          <div className="ch-note">
            <strong>{plural(left.length, "fact")} not checked.</strong>{" "}
            {waiting.length === 1 ? (
              <>
                {waiting[0].entry.title}.{" "}
                {staysOut(
                  waiting[0].entry,
                  waiting[0].lines.filter((line) => line.needs_check).length,
                )}
              </>
            ) : (
              waiting.length > 1 && (
                <>
                  Job checks can use{" "}
                  {plural(left.filter((f) => f.needs_check).length, "fact")}{" "}
                  only after you check them in Profile.
                </>
              )
            )}
            <div>
              <a
                className="ch-link"
                href={href("facts", {}, { from: "review" })}
              >
                Check my facts
              </a>
            </div>
          </div>
        )}
        {!!questions && (
          <a
            className="ch-link"
            href={href("questions", {}, { from: "review" })}
          >
            Answer {plural(questions, "question")}
          </a>
        )}
      </Row>
      <Row title="What I look for" to="preferences">
        <p>
          {wanted.join(" · ") ||
            (!out.length && !wishes.settings.city && "No wishes yet.")}
        </p>
        {wishes.settings.city && <p>{within(wishes.settings.city)}.</p>}
        {role &&
          !wishes.settings.city &&
          !place &&
          !otherSentences(wishes) &&
          !list.some((s) => s.config.location || s.around?.length) && (
            <p>No separate place chosen.</p>
          )}
        {!!out.length && (
          <>
            <h3 className="ch-lead">I rule out</h3>
            <p>{out.join(" · ")}</p>
          </>
        )}
        {languages.length > 0 && spoken.join() !== languages.join() && (
          <p>Languages for jobs: {spoken.join(", ") || "none chosen"}</p>
        )}
        {wishes.settings.country && (
          <p>I live in {countryName(wishes.settings.country)}.</p>
        )}
      </Row>
    </>
  );
}

/** Equal schedules share a line, including the place and sites of a search. */
function Where({ list, checks, automation, collection }: Seen) {
  const on = list.filter((site) => site.enabled);
  const reviewed = checks.before_start?.reviewed;
  const [all, show] = useState(false);
  const times = groups(all ? on : on.slice(0, 4), scheduleWords);
  return (
    <Row title="Where chai looks" to="sources">
      {!!reviewed?.names.length && (
        <p>
          {plural(reviewed.names.length, "reviewed source")} for your places.{" "}
          {together(all ? reviewed.names : reviewed.names.slice(0, 3))}.{" "}
          {!all && reviewed.names.length > 3 && (
            <TextButton onClick={() => show(true)}>
              Show all {reviewed.names.length} sources
            </TextButton>
          )}{" "}
          <a className="ch-link" href={href("reviewed", {}, { from: "setup" })}>
            Change the list
          </a>
        </p>
      )}
      {!!reviewed?.searches.length && (
        <p>Chai sends “{reviewed.searches.join("”, “")}” to some sources.</p>
      )}
      {[...times].map(([time, sites]) => (
        <p key={time}>
          {together(
            sites.map((s) =>
              kindOf(s) === "search"
                ? lookedInto(s, {})
                : typeof s.config.board === "string" &&
                    s.config.board.toLowerCase() !== s.name.toLowerCase()
                  ? s.name + " (" + s.config.board + ")"
                  : s.name,
            ),
          )}{" "}
          {time}.
        </p>
      ))}
      {!all && on.length > 4 && (
        <TextButton onClick={() => show(true)}>
          Show all {on.length} sites
        </TextButton>
      )}
      {!on.length && !reviewed && (
        <p>
          {list.length ? "All sites are off." : "No sites chosen."}{" "}
          <a
            className="ch-link"
            href={href("setup", {}, { step: "jobs", from: "review" })}
          >
            Add sites
          </a>
        </p>
      )}
      {list.some((site) => site.managed) &&
        !list.some((site) => kindOf(site) === "search") && (
          <p>
            Chai can also check LinkedIn, Indeed, Glassdoor, Arbeitsagentur,
            Eleman.net or Kariyer.net regularly.{" "}
            <a className="ch-link" href={href("names", {}, { from: "setup" })}>
              Search job sites
            </a>
          </p>
        )}
      {!!checks.waiting && (
        <p>
          {plural(checks.waiting, "ad")} waiting.{" "}
          <a className="ch-link" href={href("jobs")}>
            Read {checks.waiting === 1 ? "the ad" : "the ads"}
          </a>
        </p>
      )}
      {automation.recovery ? (
        <p>Review your restored data first.</p>
      ) : (
        (automation.paused || !collection.enabled) && <p>Looking is paused.</p>
      )}
    </Row>
  );
}

/** The saved choices with the proposed harness and its account. */
export default function Summary({
  seen,
  children,
}: {
  seen: Seen;
  children: ReactNode;
}) {
  return (
    <div className="ch-rows review">
      <About {...seen} />
      <Where {...seen} />
      <Row title="Which jobs fit?" to="ai">
        {children}
      </Row>
      {!onDevice && <AtLogin review />}
    </div>
  );
}
