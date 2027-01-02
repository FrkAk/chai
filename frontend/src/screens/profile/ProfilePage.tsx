import { Fragment, useEffect, useId, useState, type ReactNode } from "react";
import { Main } from "../../shell/Main";
import { href, useRoute } from "../../shell/router";
import { Button, TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { TRY_AGAIN } from "../../ui/computer";
import { peekDraft } from "../../ui/drafts";
import { Fact as State } from "../../ui/Marks";
import { Trouble, Waiting } from "../../ui/Trouble";
import { Over } from "../../ui/Over";
import { fileSize } from "../../ui/files";
import { named, plural } from "../../ui/format";
import { languageLabel } from "../../ui/languages";
import { placeOf, type Entry, type Profile } from "./data";
import {
  allSkills,
  groups,
  linkHref,
  linkText,
  type Dates,
  type Fact,
  type Kind,
} from "./model";
import { Photo } from "./Photo";
import { StaysOut } from "./StaysOut";
import { Editing, editor, useEdit } from "./Editing";
import {
  EMPLOYMENTS,
  LEVELS,
  ME_DRAFT,
  draftOf,
  entryDraft,
  meOf,
} from "./entry";
import {
  KIND_WORDS,
  PARTS,
  partOf,
  periodOf,
  stateOf,
  timeFor,
  type Part,
} from "./display";
import { useQuestions } from "./questions";
import { useCv, type CvRecord } from "./records";
import { OldLines } from "./OldLines";
import { OneJob } from "./OneJob";
import "./profile.css";

const GROUPING = { text: "Group my skills.", group_skills: true };
/** Entries of one part shown before "Show all". */
const FIRST = 8;
const AskProfile = editor(
  "ask-profile",
  async () => (await import("./AskProfile")).default,
);
const ProfileTalk = editor(
  "chat",
  async () => (await import("./ProfileTalk")).ProfileTalk,
);

/** Go to a part of the profile, with the focus on its heading. */
function jump(id: string) {
  const heading = document.getElementById(`cv-${id}`);
  heading?.scrollIntoView({ block: "start" });
  heading?.focus({ preventScroll: true });
}

/** Profile: everything the person has done, once. */
export default function ProfilePage() {
  const { cv, failed, trying, retry } = useCv();
  const toLanguages = useRoute().query.get("part") === "languages";
  const ready = !!cv;
  useEffect(() => {
    if (!ready || !toLanguages) return;
    // The shell scrolls to the top and focuses the page on navigation.
    const frame = requestAnimationFrame(() => jump("languages"));
    return () => cancelAnimationFrame(frame);
  }, [ready, toLanguages]);
  if (!cv)
    return (
      <Main>
        <div className="stack l">
          <h1 className="ch-sign-page">Profile</h1>
          {failed ? (
            <Trouble
              page
              title="Chai could not open your profile"
              onRetry={retry}
              trying={trying}
            >
              Nothing is lost. {TRY_AGAIN}
            </Trouble>
          ) : (
            <Waiting>Opening your profile</Waiting>
          )}
        </div>
      </Main>
    );

  const { name, headline, summary } = cv.profile;
  const empty =
    !toLanguages &&
    !cv.records.length &&
    ![name, headline, summary].some((it) => it.trim());
  return (
    <Main>
      {failed && (
        <div className="cv-stale">
          <Trouble short="Not all of your profile could be read just now.">
            What you see may be old or missing something. Nothing is lost.{" "}
            <TextButton busy={trying && "Trying again"} onClick={retry}>
              Try again
            </TextButton>
          </Trouble>
        </div>
      )}
      <Editing {...cv}>
        <Career {...cv} empty={empty} />
      </Editing>
    </Main>
  );
}

/** The page before anything is known about the person. */
function FirstDay({ open }: { open: () => void }) {
  const edit = useEdit();
  return (
    <div className="ch-sheet window">
      <div className="in">
        <h1 className="ch-sign-page">Profile</h1>
        <p className="cv-lead">
          Everything you have done, written down once. Every CV and letter is
          made from it.
        </p>
        <section className="ch-note">
          <div className="stack">
            <div className="ch-lead">Do you have an old CV?</div>
            <p>
              A connected harness can read your CV. You choose what to keep.
            </p>
            <div className="ch-acts">
              <a className="ch-btn main" href={href("import")}>
                Bring in my CV
              </a>
              <Button onClick={() => edit({ what: "me" })}>
                Start with my name
              </Button>
              <Button className="open-talk" onClick={open}>
                Chat with chai
              </Button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

/** The parts to jump to, each with how much is in it. */
interface Stop {
  id: string;
  title: string;
  count?: number;
}

/** What holds for every CV and letter: how they are written and look. */
const forEvery = (
  <>
    <a className="ch-link" href={href("writing")}>
      How to write for me
    </a>
    <a className="ch-link" href={href("templates")}>
      How my papers look
    </a>
  </>
);

/** The whole profile, with its parts on the left and what to do on the right. */
function Career({
  profile,
  records,
  empty,
}: {
  profile: Profile;
  records: CvRecord[];
  empty: boolean;
}) {
  const [talk, setTalk] = useState(useRoute().query.get("talk") === "1");
  const open = () => setTalk(true);
  /** The window that groups the skills, or shows the text before that. */
  const [grouping, setGrouping] = useState<"group" | "look">();
  /** Saving the first entry can replace the original opener. */
  function close() {
    setTalk(false);
    requestAnimationFrame(() =>
      document
        .querySelectorAll<HTMLButtonElement>(".open-talk")
        .forEach((button) => {
          if (button.checkVisibility()) button.focus();
        }),
    );
  }
  const [jumping, setJumping] = useState(false);
  const partsId = useId();
  const skills = profileSkills(records.map(({ entry }) => entry));
  const jobs = new Set(
    records
      .filter(({ entry }) => entry.kind === "experience")
      .map(({ entry }) => entry.id),
  );
  const projects = groups(
    records.filter(({ entry }) => entry.job_id && jobs.has(entry.job_id)),
    ({ entry }) => entry.job_id!,
  );
  const byPart = groups(
    records.filter(({ entry }) => !entry.job_id || !jobs.has(entry.job_id)),
    ({ entry }) => partOf(entry.kind),
  );
  const toCheck = records.flatMap(({ checks }) => checks).length;
  const toAsk = useQuestions().data?.length ?? 0;
  if (empty && !talk) return <FirstDay open={open} />;
  const stops: Stop[] = [
    { id: "me", title: "About me" },
    ...PARTS.map(({ id, title }) => ({
      id,
      title,
      count: id === "skills" ? skills.count : (byPart.get(id)?.length ?? 0),
    })),
  ];
  const jumps = (
    <div className="ch-rows">
      {stops.map(({ id, title, count }) => (
        <div className="ch-row" key={id}>
          <a
            href={href("profile")}
            onClick={(event) => {
              event.preventDefault();
              setJumping(false);
              jump(id);
            }}
          >
            {title}
          </a>
          <span>{count}</span>
        </div>
      ))}
    </div>
  );
  return (
    <div className="cols cv">
      <nav className="cv-parts stays" aria-label="Parts of my profile">
        {jumps}
        <div className="stack s">
          <strong>For every CV and letter</strong>
          {forEvery}
        </div>
      </nav>
      <div className="stack l cv-text">
        <div>
          <Me profile={profile} />
          <div className="cv-jump">
            <Button className="open-talk" onClick={open}>
              Chat with chai
            </Button>
            <div className="ch-acts">
              {toCheck > 0 && (
                <a className="ch-link" href={href("facts")}>
                  Check {plural(toCheck, "fact")}
                </a>
              )}
              {toAsk > 0 && (
                <a className="ch-link" href={href("questions")}>
                  Answer {plural(toAsk, "question")}
                </a>
              )}
              <TextButton
                aria-expanded={jumping}
                aria-controls={partsId}
                onClick={() => setJumping(!jumping)}
              >
                <span className="only-phone">More</span>
                <span className="no-phone">Jump to a part</span>
              </TextButton>
              {forEvery}
            </div>
            <div id={partsId} hidden={!jumping}>
              {jumps}
            </div>
          </div>
        </div>
        {PARTS.map((part) => (
          <Entries
            key={part.id}
            part={part}
            records={byPart.get(part.id) ?? []}
            projects={projects}
            skills={part.id === "skills" ? skills : undefined}
            onGroup={setGrouping}
          />
        ))}
      </div>
      {grouping && (
        <AskProfile
          question={GROUPING}
          look={grouping === "look"}
          onClose={() => setGrouping(undefined)}
          onSent={() => {
            setGrouping(undefined);
            open();
          }}
        />
      )}
      {talk && <ProfileTalk onClose={close} unchecked={toCheck} />}
      <aside className="stack l" hidden={talk}>
        <section className="stack s start-talk">
          <h2>Tell chai what changed</h2>
          <p>
            Describe a new job or correct a detail. You choose what to save.
          </p>
          <Button className="open-talk" onClick={open}>
            Chat with chai
          </Button>
        </section>
        {toCheck > 0 ? (
          <section className="ch-note" aria-labelledby={`${partsId}-check`}>
            <div className="stack">
              <h2 className="ch-sign" id={`${partsId}-check`}>
                {plural(toCheck, "fact")} to check
              </h2>
              <p>
                A CV for a job uses only facts you have checked. Read each one
                and say if it is true.
              </p>
              <div className="ch-acts">
                <a className="ch-btn main" href={href("facts")}>
                  Start checking
                </a>
              </div>
              <p>{timeFor(toCheck)}.</p>
            </div>
          </section>
        ) : (
          records.length > 0 && <p>You have checked every fact.</p>
        )}
        {toAsk > 0 && (
          <section className="stack s">
            <h2>Questions about my profile</h2>
            <p>
              These questions came from your old CV. Your answers become facts
              in Profile.
            </p>
            <a className="ch-btn" href={href("questions")}>
              Answer {plural(toAsk, "question")}
            </a>
          </section>
        )}
        <section className="stack s">
          <h2>Bring in more</h2>
          <p>A connected harness can read your CV. You choose what to keep.</p>
          <a className="ch-btn" href={href("import")}>
            Bring in a CV
          </a>
        </section>
      </aside>
    </div>
  );
}

/** Text with an empty line between its paragraphs. */
const paragraphs = (text: string) =>
  text
    .trim()
    .split(/\n{2,}/)
    .filter(Boolean)
    .map((words, index) => <p key={index}>{words}</p>);

/** What the button says that opens a form: it may hold a draft. */
const editWords = (key: string, stored: object) =>
  peekDraft(key, stored) ? "Go on editing" : "Edit";

/** The person: name, headline, where to reach them, and in their own words. */
function Me({ profile }: { profile: Profile }) {
  const edit = useEdit();
  const toEdit = editWords(ME_DRAFT, meOf(profile));
  const facts = [profile.location, profile.email, profile.phone].filter(
    (text) => text.trim(),
  );
  const links = (profile.links ?? [])
    .map(({ label, url }) => ({
      label: String(label ?? ""),
      url: String(url ?? ""),
    }))
    .filter((link) => link.url.trim());
  const name = profile.name.trim();
  return (
    <>
      <div className="cv-me">
        <div className="grow">
          <h1 className="ch-sign-page" id="cv-me" tabIndex={-1}>
            {name || "Profile"}
          </h1>
          {profile.headline.trim() && (
            <p className="cv-lead">{profile.headline}</p>
          )}
          {facts.length + links.length > 0 && (
            <p className="cv-reach">
              {facts.map((text, index) => (
                <span key={index}>{text}. </span>
              ))}
              {links.map((link, index) => (
                <span key={index}>
                  <a href={linkHref(link.url)} target="_blank" rel="noreferrer">
                    {linkText(link)}
                  </a>
                  {index < links.length - 1 && ", "}
                </span>
              ))}
            </p>
          )}
          {!name && (
            <TextButton onClick={() => edit({ what: "me" })}>
              Add my name
            </TextButton>
          )}
        </div>
        <Button
          aria-label={`${toEdit} about me`}
          onClick={() => edit({ what: "me" })}
        >
          {toEdit}
        </Button>
        <Photo />
      </div>
      <div className="cv-summary">
        {profile.summary.trim() ? (
          paragraphs(profile.summary)
        ) : (
          <TextButton onClick={() => edit({ what: "me", start: "summary" })}>
            Say in a few words who I am
          </TextButton>
        )}
      </div>
    </>
  );
}

/** One part of the profile: its heading, what can be done with it, and what is in it. */
function PartOfCv({
  id,
  title,
  action,
  children,
}: {
  id: string;
  title: string;
  action: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="stack l" aria-labelledby={`cv-${id}`}>
      <div className="ch-row cv-part">
        <h2 className="ch-sign" id={`cv-${id}`} tabIndex={-1}>
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

type Uses = Map<string, Entry[]>;

/** Keep skills with their named groups, even when a group is below “Show all”. */
function profileSkills(entries: Entry[]) {
  const all = allSkills(entries);
  const checked = entries
    .filter((entry) => entry.verified && entry.visibility === "visible")
    .flatMap((entry) =>
      entry.kind === "skill" && !entry.skills.length
        ? [entry.title]
        : entry.skills,
    );
  const uses: Uses = new Map();
  const grouped = new Set<string>();
  for (const entry of entries) {
    for (const word of entry.skills) {
      const key = word.toLowerCase();
      if (entry.kind === "skill") grouped.add(key);
      else {
        const list = uses.get(key) ?? [];
        list.push(entry);
        uses.set(key, list);
      }
    }
  }
  const other = all.filter((word) => !grouped.has(word.toLowerCase()));
  const parts = new Set(
    entries
      .filter((entry) =>
        entry.skills.some((word) => !grouped.has(word.toLowerCase())),
      )
      .map((entry) => partOf(entry.kind)),
  );
  const sources = [
    parts.has("work") && "jobs",
    parts.has("projects") && "projects",
    parts.has("education") && "studies",
    parts.has("languages") && "languages",
    parts.has("other") && "other activities",
  ].filter((part): part is string => !!part);
  return {
    count:
      all.length +
      entries.filter((entry) => entry.kind === "skill" && !entry.skills.length)
        .length,
    canGroup: checked.length >= 2,
    uses,
    other,
    sources: named(sources, sources.length),
  };
}

/** A part made of entries: the first ones when there are many. */
function Entries({
  part,
  records,
  projects,
  skills,
  onGroup,
}: {
  onGroup: (how: "group" | "look") => void;
  part: Part;
  records: CvRecord[];
  projects: Map<string, CvRecord[]>;
  /** In the part "Skills", every skill of the profile. */
  skills?: ReturnType<typeof profileSkills>;
}) {
  const edit = useEdit();
  const [all, setAll] = useState(false);
  const { uses, other, sources } = skills ?? {};
  const blocks = [
    ...groups(
      records,
      ({ entry }) => entry.employer_block ?? entry.id,
    ).values(),
  ];
  /** Keep attached projects immediately below the title, even at the fold. */
  function withProjects(record: CvRecord, grouped = false) {
    const attached = projects.get(record.entry.id);
    const item = (
      <Item
        key={record.entry.id}
        record={record}
        grouped={grouped}
        uses={uses}
      />
    );
    if (!attached) return item;
    return (
      <div key={record.entry.id} className="stack s cv-job">
        {item}
        {attached.map((project) => (
          <Item key={project.entry.id} record={project} attached />
        ))}
      </div>
    );
  }
  const shown = blocks.slice(0, all ? undefined : FIRST);
  return (
    <PartOfCv
      id={part.id}
      title={part.title}
      action={
        skills ? (
          <span className="ch-acts">
            {skills.canGroup && (
              <>
                <TextButton
                  aria-label="See what goes to group skills"
                  onClick={() => onGroup("look")}
                >
                  See what goes
                </TextButton>
                <Button onClick={() => onGroup("group")}>Group skills</Button>
              </>
            )}
            <Button onClick={() => edit({ what: "skills" })}>
              Edit skills
            </Button>
          </span>
        ) : (
          <Button onClick={() => edit({ what: "new", kind: part.kind })}>
            {part.add}
          </Button>
        )
      }
    >
      {!!uses?.size && (
        <p>Choose an underlined skill to see where you used it.</p>
      )}
      {shown.map((block) => {
        const [record] = block;
        if (block.length > 1)
          return (
            <section className="stack s cv-employer" key={record.entry.id}>
              <div className="ch-row wrap cv-top">
                <h3>{record.entry.organization}</h3>
                <span>
                  {periodOf(record.entry.employer_dates as Partial<Dates>)}
                </span>
              </div>
              {block.map((job) => {
                const { id } = job.entry;
                const same = block.filter(({ entry }) => entry.same_job === id);
                return (
                  <Fragment key={id}>
                    {same.length > 0 && (
                      <OneJob jobs={same.map(({ entry }) => entry)} />
                    )}
                    {withProjects(job, true)}
                  </Fragment>
                );
              })}
            </section>
          );
        return ["languages", "skills"].includes(part.id) && isShort(record) ? (
          <Short key={record.entry.id} record={record} uses={uses} />
        ) : (
          withProjects(record)
        );
      })}
      {!all && blocks.length > FIRST && (
        <TextButton onClick={() => setAll(true)}>
          Show all {records.length}
        </TextButton>
      )}
      {!!other?.length && (
        <div className="cv-short">
          <h3>From my {sources}</h3> {plural(other.length, "skill")}
          <Skills items={other} uses={uses} />
        </div>
      )}
    </PartOfCv>
  );
}

/** Whether a language is a name and a few words, or a list of skills only that. */
const isShort = ({ entry, lines, files }: CvRecord) =>
  !lines.length &&
  !files.length &&
  !entry.dates &&
  (entry.kind === "skill"
    ? !entry.narrative && !entry.organization && !placeOf(entry)
    : !entry.skills.length);

/** How many skills belong to this heading. */
const countOf = ({ kind, skills }: Entry) =>
  kind === "skill" && skills.length > 0 && plural(skills.length, "skill");

/** Only the Skills part opens the entries behind a word. */
function Skills({ items, uses }: { items: string[]; uses?: Uses }) {
  const [all, setAll] = useState(false);
  const [picked, pick] = useState("");
  if (!items.length) return null;
  const shown = uses && !all ? items.slice(0, 12) : items;
  const places = uses?.get(picked.toLowerCase());
  return (
    <>
      <div className="ch-words">
        {shown.map((skill) =>
          uses?.has(skill.toLowerCase()) ? (
            <TextButton
              key={skill}
              className="ch-word plain"
              aria-label={`Where you used ${skill}`}
              onClick={() => pick(skill)}
            >
              {skill}
            </TextButton>
          ) : (
            <span className="ch-word plain" key={skill}>
              {skill}
            </span>
          ),
        )}
      </div>
      {shown.length < items.length && (
        <TextButton onClick={() => setAll(true)}>
          Show all {items.length} skills
        </TextButton>
      )}
      {places && (
        <Over
          title={`Where you used ${picked}`}
          size="slim"
          onClose={() => pick("")}
        >
          <div className="ch-rows">
            {places.map((entry) => (
              <div key={entry.id} className="any">
                <strong>{entryLabel(entry)}</strong>
                <div>
                  {[
                    KIND_WORDS[entry.kind as Kind].is,
                    entry.organization,
                    periodOf(entry.dates as Partial<Dates> | null),
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </div>
              </div>
            ))}
          </div>
        </Over>
      )}
    </>
  );
}

/** What stands beside a fact. */
function StateOf({ fact }: { fact: Fact }) {
  const { is, words } = stateOf(fact);
  return <State is={is}>{words}</State>;
}

/** A language stands on its own here and on the Desk. */
const entryLabel = ({ kind, title }: Entry) =>
  kind === "language" ? languageLabel(title) : title;

/** The default list already has the name of the whole part. */
const headingOf = (entry: Entry) =>
  entry.kind === "skill" && entry.title.trim().toLowerCase() === "skills"
    ? "General"
    : entryLabel(entry);

/** The way to what is left to check of an entry. */
function ToCheck({ record: { entry, checks } }: { record: CvRecord }) {
  if (!checks.length) return null;
  const facts = plural(checks.length, "fact");
  return (
    <a
      className="ch-link"
      href={href("facts", {}, { entry: entry.id })}
      aria-label={`Check ${facts}: ${entryLabel(entry)}`}
    >
      Check {facts}
    </a>
  );
}

/** What the button of an entry calls it: "Edit skills" is the button of the part. */
const nameInButton = (entry: Entry) =>
  entry.kind === "skill" ? `the list ${entry.title}` : entryLabel(entry);

/** A language and how well it is spoken, or a list of skills, in one row. */
function Short({ record, uses }: { record: CvRecord; uses?: Uses }) {
  const edit = useEdit();
  const { entry } = record;
  const toEdit = editWords(entryDraft(entry), draftOf(entry, []));
  return (
    <article className="ch-row cv-short">
      <div className="grow">
        <div>
          <h3>{headingOf(entry)}</h3> {countOf(entry) || entry.narrative}
        </div>
        <Skills items={entry.skills} uses={uses} />
      </div>
      <span className="ch-acts">
        <StateOf fact={entry} />
        <ToCheck record={record} />
        <TextButton
          aria-label={`${toEdit} ${nameInButton(entry)}`}
          onClick={() => edit({ what: "entry", id: entry.id })}
        >
          {toEdit}
        </TextButton>
      </span>
      <StaysOut entry={entry} lines={[]} />
    </article>
  );
}

/** One entry: what it was, when, its lines, skills and files. */
function Item({
  record,
  uses,
  grouped,
  attached,
}: {
  record: CvRecord;
  uses?: Uses;
  grouped?: boolean;
  attached?: boolean;
}) {
  const edit = useEdit();
  const { entry, lines, files, checks } = record;
  const questions = useQuestions().data ?? [];
  const about = (id: string | null) =>
    questions
      .filter((q) => q.career_id === entry.id && q.highlight_id === id)
      .map((q) => (
        <span className="cv-old any" key={q.id}>
          {q.question} <span className="ch-soft">{q.because}</span>
        </span>
      ));
  const old = lines.filter((line) => line.cv_source);
  const draft = draftOf(entry, lines);
  const toEdit = editWords(entryDraft(entry), draft);
  const id = useId();
  // The part says what the others are.
  const kind = [
    "experience",
    "education",
    "project",
    "skill",
    "language",
  ].includes(entry.kind)
    ? ""
    : KIND_WORDS[entry.kind as Kind].is;
  // What does not count as years of regular work says so.
  const { employment } = entry;
  const was =
    employment && employment !== "work" ? EMPLOYMENTS[employment] : "";
  const level = draft.now.about.level;
  const where = [
    attached ? "Project" : kind,
    countOf(entry),
    was,
    entry.needs_check && level && LEVELS[level],
    !grouped && entry.organization,
    placeOf(entry),
  ]
    .filter(Boolean)
    .join(", ");
  return (
    <article className="stack s cv-entry" aria-labelledby={id}>
      <div className="ch-row wrap cv-top">
        <div className="grow">
          <h3 id={id}>{headingOf(entry)}</h3>
          {where}
        </div>
        <span>{periodOf(entry.dates as Partial<Dates> | null)}</span>
      </div>
      <div className="cv-said">
        {paragraphs(entry.narrative ?? "")}
        {about(null)}
      </div>
      {lines.length > 0 && (
        <ul>
          {lines.map((line) => (
            <li className="ch-row" key={line.id}>
              <div className="grow">
                {line.text} {about(line.id)}
                {line.always_include && (
                  <strong className="nowrap">Always in my CV</strong>
                )}
              </div>
              <StateOf fact={line} />
            </li>
          ))}
        </ul>
      )}
      {old.length > 0 && (
        <Fold title="Show my old CV lines">
          {old.map((line) => (
            <OldLines key={line.id} source={line.cv_source} titled={false} />
          ))}
        </Fold>
      )}
      <Skills items={entry.skills} uses={uses} />
      <StaysOut entry={entry} lines={lines} />
      {files.map((file) => (
        <p className="any" key={file.id}>
          <a
            href={`/api/v1/files/${encodeURIComponent(file.id)}/content`}
            target="_blank"
            rel="noreferrer"
          >
            {file.name}
          </a>{" "}
          <span className="nowrap">{fileSize(file.size)}</span>
        </p>
      ))}
      <div className="ch-acts">
        <Button
          aria-label={`${toEdit} ${nameInButton(entry)}`}
          onClick={() => edit({ what: "entry", id: entry.id })}
        >
          {toEdit}
        </Button>
        <ToCheck record={record} />
        {(entry.visibility !== "visible" || checks.includes(entry)) && (
          <StateOf fact={entry} />
        )}
      </div>
    </article>
  );
}
