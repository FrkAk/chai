import {
  Fragment,
  useCallback,
  useMemo,
  useLayoutEffect,
  useState,
  type ReactNode,
} from "react";
import type { ApiError, Schema } from "../../api/client";
import { href } from "../../shell/router";
import { peekDraft } from "../../ui/drafts";
import { Fold } from "../../ui/Fold";
import { inert } from "../../ui/format";
import { PROGRAMS } from "../ai/programs";
import { ME_WORDS } from "../profile/display";
import type { Run } from "./cv";
import { sheet } from "./sheets";

const Editor = sheet("Change this line", () => import("./EditLine"));

/** The first unfinished line in reading order, including edits from another visit. */
function firstEdit(
  run: Run,
  places: Map<string, Schema<"WrittenLine">[]>,
  done?: string,
) {
  const { headline, summary, competencies } = run.page!;
  const lines = [
    headline,
    summary,
    ...competencies,
    ...["competencies", ...places.keys()].map((n) => ({
      id: n,
      words: "",
    })),
    ...Object.values(run.page!.titles ?? {}),
    ...Object.values(run.page!.labels ?? {}),
    ...run.sections!.flatMap(({ entries }) =>
      entries.flatMap((n) => places.get(n) ?? []),
    ),
  ];
  const start = { words: "", version: 0, before: "" };
  for (const { id, words } of lines) {
    const saved = peekDraft(`edit-${run.id}-${id}`, start);
    // Another window may still keep words for the line just saved or discarded.
    if (id !== done && saved && saved.words !== words) return id;
  }
  return "";
}

/** Read the page in order. A refused save or Use leads back to the citation. */
export default function Fresh({
  run,
  onChanged,
  refusal,
}: {
  run: Run;
  onChanged: (changed: boolean) => void;
  refusal: ApiError | null;
}) {
  const page = run.page!;
  const lang = page.labels?.language?.words ?? run.language;
  const places = useMemo(
    () =>
      new Map(
        [...page.jobs, ...page.projects, ...(page.other ?? [])].map((place) => [
          place.entry,
          place.lines,
        ]),
      ),
    [page],
  );
  const [initial] = useState(() => firstEdit(run, places));
  const [opened, open] = useState(initial);
  const [editing, edit] = useState(initial);
  const [error, refuse] = useState<ApiError | null>(null);
  const change = useCallback(
    (id: string) => {
      if (id === editing) return;
      const next = id || firstEdit(run, places, editing);
      edit(next);
      if (next) open(next);
    },
    [editing, run, places],
  );
  const own = (n: string) => {
    const value = run.cited?.[n.trim()];
    return inert(typeof value === "string" ? value : n);
  };
  useLayoutEffect(() => onChanged(!!editing), [editing, onChanged]);
  // Copied only as it arrives, so that what typing clears does not come back.
  useLayoutEffect(() => {
    if (refusal) refuse(refusal);
  }, [refusal]);
  const details = error?.details as { fact?: string; line_id?: string } | null;
  const refused = details?.line_id;
  const fact = details?.fact && run.cited?.[details.fact];
  const message = error && (
    <p role="alert" id="desk-fact" tabIndex={-1}>
      {fact ? (
        <>This CV can no longer use “{inert(fact)}”.</>
      ) : (
        "Your profile has changed since you started."
      )}{" "}
      Check Profile. To make a new CV, choose{" "}
      {run.document_id ? "“Throw it away”" : "“Start again”"}.
    </p>
  );
  useLayoutEffect(() => {
    if (initial)
      document.getElementById(initial)?.scrollIntoView({ block: "center" });
  }, [initial]);
  useLayoutEffect(() => {
    if (!error) return;
    const id = refused ?? "desk-fact";
    const target = document.getElementById(id);
    if (refused) open(refused);
    target?.focus();
    target?.scrollIntoView({ block: "center" });
  }, [error, refused]);
  /** A printed heading followed by its lines. */
  function section(
    title: string,
    children: ReactNode,
    key = title,
    nested = false,
  ) {
    const Heading = nested ? "h3" : "h2";
    return (
      <section key={key}>
        <Heading lang={lang} className="ch-lead">
          {title}
        </Heading>
        {children}
      </section>
    );
  }
  /** Open one line without unmounting unfinished work. */
  function row(item: Schema<"WrittenLine"> | string, removable = false) {
    const line = typeof item === "string" ? undefined : item;
    const id = typeof item === "string" ? item : item.id;
    const number = line?.facts[0];
    const isTitle = number && page.titles?.[number] === line;
    const heading = isTitle ? run.entry_headings?.[number] : undefined;
    const sources = isTitle ? [] : (line?.facts ?? []);
    return (
      <details
        className="ch-fold"
        open={opened === id || editing === id}
        key={id}
      >
        <summary
          className="fold"
          id={id}
          onClick={(event) => {
            event.preventDefault();
            if (editing !== id) open(opened === id ? "" : id);
          }}
        >
          {line ? (
            <span className="grow">
              {line.out && <strong>Taken out: </strong>}
              <bdi lang={lang}>{inert(heading ?? line.words)}</bdi>
            </span>
          ) : (
            <span className="grow">
              <strong>
                {item === "competencies" ? "Add a competency" : "Add a line"}
              </strong>
            </span>
          )}
        </summary>
        {(opened === id || editing === id) && (
          <div className="stack s">
            {refused === id && message}
            {line?.own && <strong>You wrote this line.</strong>}
            {line?.why && !line.out && !run.ad_changed && (
              <p className="ch-soft">
                Why it’s here: <bdi lang="">{inert(line.why)}</bdi>
              </p>
            )}
            {!!sources.length && <strong>From your profile</strong>}
            {sources.map((n, i) => (
              <p key={i} lang="" dir="auto">
                {own(n)}
              </p>
            ))}
            {editing && editing !== id ? (
              <p>Save or discard your other edit first.</p>
            ) : (
              <Editor
                run={run}
                id={id}
                removable={removable}
                line={line}
                edit={change}
                refuse={refuse}
              />
            )}
          </div>
        )}
      </details>
    );
  }
  /** Add at the end, even when the last line has been taken out. */
  function group(n: string, lines: Schema<"WrittenLine">[]) {
    return (
      <>
        {lines.map((line) => row(line, true))}
        {row(n)}
      </>
    );
  }
  /** A changed title stays beside the original, including the place and dates. */
  function title(n: string, original: string) {
    const line = page.titles?.[n];
    return line ? (
      <div key={n}>
        {row(line)}
        <p className="ch-soft">
          In Profile: <bdi lang="">{original}</bdi>
        </p>
      </div>
    ) : (
      <p key={n} lang={lang}>
        {inert(run.entry_headings?.[n] ?? original)}
      </p>
    );
  }
  return (
    <>
      <p>
        {run.reopened
          ? "You’re editing a copy of the CV you kept."
          : `${PROGRAMS[run.provider].name} wrote this draft from your facts, so read it before you use it.`}{" "}
        Save or discard your line edits before you use this CV.
      </p>
      <div className="desk-marked any">
        {!refused && message}
        <h2 className="ch-lead">{ME_WORDS.headline}</h2>
        {row(page.headline)}
        <h2 className="ch-lead" lang={page.labels?.summary ? lang : undefined}>
          {page.labels?.summary?.words ?? ME_WORDS.summary}
        </h2>
        {row(page.summary)}
        {section(
          run.competencies_heading!,
          group("competencies", page.competencies),
        )}
        {run.sections!.map(({ heading, entries, lines: printed }) =>
          section(
            heading,
            entries.map((n) => {
              const lines = places.get(n);
              const employer = run.employer_headings?.[n];
              const content = (
                <>
                  {employer && (
                    <h3 className="ch-lead" lang={lang}>
                      {inert(employer)}
                    </h3>
                  )}
                  {lines && !page.titles?.[n] ? (
                    section(
                      inert(run.entry_headings?.[n] ?? own(n)),
                      group(n, lines),
                      n,
                      true,
                    )
                  ) : (
                    <>
                      {title(n, own(n))}
                      {lines
                        ? group(n, lines)
                        : printed?.[n]?.map((words, i) =>
                            title(n + "." + (i + 1), inert(words)),
                          )}
                    </>
                  )}
                </>
              );
              return run.under_jobs?.includes(n) ? (
                <div key={n} className="under-job">
                  {content}
                </div>
              ) : (
                <Fragment key={n}>{content}</Fragment>
              );
            }),
          ),
        )}
        {!!page.skills.length &&
          section(
            run.skills_heading!,
            page.skills.some((n) => page.titles?.[n]) ? (
              page.skills.map((n) => title(n, own(n)))
            ) : (
              <span lang={lang}>{page.skills.map(own).join(", ")}</span>
            ),
          )}
      </div>
      {page.labels?.language && (
        <Fold
          title="Headings and dates"
          open={Object.values(page.labels).some((line) => line.id === initial)}
        >
          <p>YYYY stands for the year.</p>
          {Object.entries(page.labels).map(([key, line]) => (
            <div key={key} className="any">
              <strong>
                {key === "language"
                  ? "Language tag"
                  : key[0].toUpperCase() + key.slice(1).replaceAll("_", " ")}
              </strong>
              {row(line)}
            </div>
          ))}
        </Fold>
      )}
      {!!page.left_out.length && (
        <Fold title="What was left out">
          {page.left_out.map(({ what, why }, i) => (
            <p key={i} lang="" dir="auto">
              {what.split(",").map(own).join(", ")}
              <br />
              {inert(why)}
            </p>
          ))}
        </Fold>
      )}
      {!!page.questions.length && (
        <section className="stack s">
          <h2 className="ch-lead">Questions for you</h2>
          {page.questions.map((q, i) => (
            <p key={i} lang="" dir="auto">
              {inert(q)}
            </p>
          ))}
          <p>
            Chai uses your answers in Profile for the next CV. This draft stays
            as it is.
          </p>
          <a className="ch-link" href={href("profile")}>
            Add facts in Profile
          </a>
        </section>
      )}
    </>
  );
}
