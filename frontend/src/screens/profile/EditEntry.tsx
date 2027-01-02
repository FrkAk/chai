// One entry of the profile: what it was, when, what the person did there, with
// which skills, and its files.
import { useState, type ReactNode } from "react";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import {
  Check,
  Field,
  Input,
  Month,
  Select,
  Textarea,
  useChooser,
} from "../../ui/Field";
import { useSlip } from "../../ui/Slip";
import { Words } from "../../ui/Words";
import { fileSize } from "../../ui/files";
import { cached, type Entry, type EntryFile, type Highlight } from "./data";
import {
  allSkills,
  byPosition,
  datesOf,
  type DateDraft,
  type Kind,
} from "./model";
import { EditSheet } from "./EditSheet";
import { Lines } from "./Lines";
import { StaysOut, staysOut } from "./StaysOut";
import {
  CONTENT,
  LEVELS,
  USES,
  changesOf,
  draftOf,
  entryDraft,
  newDraft,
  rebase,
  same,
  type About,
  type EntryDraft,
} from "./entry";
import { KIND_WORDS, PARTS, partOf, periodOf } from "./display";
import { keepEntry, useForm, type FileChanges } from "./save";
import { DeleteEntry, Employment } from "./sheets";

/** So many lines are read in a slip before a yes to them. */
const IN_SLIP = 3;

const NO_FILES: FileChanges = { added: [], removed: [] };
/** The files of a draft. A browser cannot keep them, so they live as long as
 * the page does. */
const waiting = new Map<string, FileChanges>();

/** The entry of a draft as it was read last, or null when it is gone. */
function storedOf(draft: EntryDraft, known: Set<string>) {
  const { kind, title } = (draft.sent ?? draft.now).about;
  // The answer to a new one may be lost: it is there, with an id nobody saw.
  const entry = cached
    .entries()
    .find((entry) =>
      draft.id
        ? entry.id === draft.id
        : !known.has(entry.id) &&
          entry.kind === kind &&
          entry.title === title.trim(),
    );
  if (entry)
    return draftOf(
      entry,
      byPosition(cached.highlights()).filter(
        (line) => line.career_id === entry.id,
      ),
    );
  return draft.id ? null : draft;
}

const joined = (year: string, month: string) => year + (month && `-${month}`);

/** From when until when. A wrong day is marked once its field is left. */
function Dates({
  value,
  tried,
  onChange,
}: {
  value: DateDraft;
  tried: boolean;
  onChange: (dates: DateDraft) => void;
}) {
  const [left, setLeft] = useState({ start: false, end: false });
  const read = datesOf(value);
  const wrong = read.error === undefined ? null : read;
  /** One of the two days, with what is wrong about it. */
  const day = (at: "start" | "end", label: string, tick?: ReactNode) => (
    <div
      className="cv-form"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget))
          setLeft({ ...left, [at]: true });
      }}
    >
      <Field
        group
        label={label}
        error={
          wrong?.at === at && (tried || left[at]) ? wrong.error : undefined
        }
      >
        <Month
          label={at === "start" ? "Start" : "End"}
          value={joined(value[`${at}Year`], value[`${at}Month`])}
          disabled={at === "end" && value.current}
          wrong={wrong?.part}
          onChange={(next) => {
            const [year, month = ""] = next.split("-");
            onChange({ ...value, [`${at}Year`]: year, [`${at}Month`]: month });
          }}
        >
          {tick}
        </Month>
      </Field>
    </div>
  );
  return (
    <>
      {day("start", "From")}
      {day(
        "end",
        "Until",
        <Check
          checked={value.current}
          onChange={(event) =>
            onChange({
              ...value,
              current: event.target.checked,
              endMonth: "",
              endYear: "",
            })
          }
        >
          Until now
        </Check>,
      )}
    </>
  );
}

/** The files of the entry: added and taken out when the entry is kept. */
function Files({
  stored,
  value,
  onChange,
}: {
  stored: EntryFile[];
  value: FileChanges;
  onChange: (files: FileChanges) => void;
}) {
  const chooser = useChooser(
    (files) => onChange({ ...value, added: [...value.added, ...files] }),
    { several: true },
  );
  /** One file, with its button at the end. */
  const row = (
    key: string,
    file: { name: string; size: number },
    end: ReactNode,
  ) => (
    <div className="ch-row" key={key}>
      <span className="grow">
        {file.name}{" "}
        <span className="ch-soft nowrap">{fileSize(file.size)}</span>
      </span>
      {end}
    </div>
  );
  return (
    <Field group label="Files">
      {stored.length + value.added.length > 0 && (
        <div className="ch-rows">
          {stored.map((file) => {
            const out = value.removed.some(({ id }) => id === file.id);
            return row(
              file.id,
              file,
              <TextButton
                atComputer
                aria-label={`${out ? "Put back" : "Take out"} ${file.name}`}
                onClick={() =>
                  onChange({
                    ...value,
                    removed: out
                      ? value.removed.filter(({ id }) => id !== file.id)
                      : [...value.removed, file],
                  })
                }
              >
                {out ? "Put it back" : "Take out"}
              </TextButton>,
            );
          })}
          {value.added.map((file, index) =>
            row(
              `new-${index}`,
              file,
              <TextButton
                aria-label={`Take out ${file.name}`}
                onClick={() =>
                  onChange({
                    ...value,
                    added: value.added.filter((other) => other !== file),
                  })
                }
              >
                Take out
              </TextButton>,
            ),
          )}
        </div>
      )}
      <div>
        <Button onClick={chooser.open}>Add a file</Button>
      </div>
      {chooser.field}
    </Field>
  );
}

/** What is rarely changed: when it is used, if it is true. */
function More({
  about,
  set,
}: {
  about: About;
  set: (fields: Partial<About>) => void;
}) {
  return (
    <details>
      <summary>More choices</summary>
      <div className="stack l">
        <Field group label="When a CV is made">
          <Choice
            label="When a CV is made"
            options={Object.entries(USES).map(([value, label]) => ({
              value: value as About["visibility"],
              label,
            }))}
            value={about.visibility}
            onChange={(visibility) => set({ visibility })}
          />
        </Field>
        <Check
          checked={about.checked}
          onChange={(event) => set({ checked: event.target.checked })}
        >
          I have read this, and it is true
        </Check>
      </div>
    </details>
  );
}

export function EditEntry({
  entry,
  lines = [],
  files = [],
  kind = "experience",
  onKept,
  onOpen,
  onClose,
}: {
  /** The entry, or nothing for a new one of this kind. */
  entry?: Entry;
  lines?: Highlight[];
  files?: EntryFile[];
  kind?: Kind;
  onKept?: () => void;
  onOpen: () => void;
  onClose: () => void;
}) {
  const { say } = useSlip();
  const [stored] = useState(() =>
    entry ? draftOf(entry, lines) : newDraft(kind),
  );
  const [known] = useState(
    () => new Set(cached.entries().map((entry) => entry.id)),
  );
  const [tried, setTried] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const key = entryDraft(entry ?? kind);
  const [changedFiles, showFiles] = useState(
    () => waiting.get(key) ?? NO_FILES,
  );
  /** Take other files into the draft. */
  function setFiles(files: FileChanges) {
    waiting.set(key, files);
    showFiles(files);
  }
  const form = useForm({
    key,
    start: stored,
    write: (draft, step, hold) =>
      keepEntry(
        draft,
        changedFiles,
        (draft, files) => {
          setFiles(files);
          step(draft);
        },
        hold,
      ),
    read: (draft) => storedOf(draft, known),
    rebase,
    onKept: ({ now, id, versions }) => {
      waiting.delete(key);
      const name = now.about.organization.trim() || now.about.title.trim();
      // What could not be read again is on the page, with a word about it.
      const entry = cached.entryInvalidated()
        ? undefined
        : cached.entries().find((entry) => entry.id === id);
      const lines = byPosition(cached.highlights()).filter(
        (line) => line.career_id === id && line.needs_check,
      );
      if (entry && (entry.needs_check || lines.length)) {
        // The slip shows the lines. The entry is what the form showed, unless
        // another window changed it before or after the save.
        const seen =
          lines.length <= IN_SLIP &&
          (!entry.needs_check ||
            (entry.version === versions[entry.id] &&
              CONTENT.every((key) => same(now.about[key], about[key]))));
        say({
          text: (
            <>
              Kept <strong>{entry.needs_check ? entry.title : name}</strong>
              {entry.needs_check &&
                entry.organization &&
                ` at ${entry.organization}`}
              .{!seen && ` ${staysOut(entry, lines.length)}`}
            </>
          ),
          children: seen && <StaysOut entry={entry} lines={lines} />,
        });
      } else
        say({
          text: (
            <>
              Kept <strong>{name}</strong>.
            </>
          ),
        });
      onClose();
      onKept?.();
    },
  });
  const { draft, change } = form;
  const { about } = draft.now;
  /** Take a new value for some fields. */
  const set = (fields: Partial<About>) =>
    change({
      ...draft,
      now: { ...draft.now, about: { ...about, ...fields } },
    });
  const jobs =
    about.kind === "project"
      ? cached
          .entries()
          .filter((job) => job.kind === "experience" && job.id !== draft.id)
      : [];
  const words = KIND_WORDS[about.kind];
  const part = PARTS.find(({ id }) => id === partOf(about.kind))!;
  // A language is a name and how well it is spoken, unless there is more.
  const short = about.kind === "language";
  const title = !entry
    ? part.add
    : ["other", "skills"].includes(part.id)
      ? "Edit this entry"
      : `Edit ${words.is.toLowerCase()}`;

  return (
    <>
      <EditSheet
        title={title}
        what="This entry"
        draftKey={key}
        form={form}
        changes={
          changesOf(draft) +
          changedFiles.added.length +
          changedFiles.removed.length
        }
        ready={() => {
          setTried(true);
          const wrong = datesOf(about.dates);
          const first = !about.title.trim()
            ? "[name=title]"
            : wrong.error !== undefined &&
              `[aria-label="${wrong.at === "start" ? "Start" : "End"} ${wrong.part}"]`;
          if (first)
            document.querySelector<HTMLElement>(`.ch-over ${first}`)?.focus();
          return !first;
        }}
        first={
          entry && (
            <TextButton atComputer onClick={() => setDeleting(true)}>
              Delete this entry
            </TextButton>
          )
        }
        drop={() => {
          waiting.delete(key);
          return () => waiting.set(key, changedFiles);
        }}
        onOpen={onOpen}
        onClose={onClose}
      >
        <div className="cols cv-pair">
          <Field label="Kind">
            <Select
              value={about.kind}
              onChange={(event) => set({ kind: event.target.value as Kind })}
            >
              {Object.entries(KIND_WORDS).map(([kind, { is }]) => (
                <option key={kind} value={kind}>
                  {is}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label={words.title}
            error={
              tried && !about.title.trim() ? "This cannot be empty." : undefined
            }
          >
            <Input
              name="title"
              data-focus=""
              autoComplete="off"
              maxLength={500}
              value={about.title}
              onChange={(event) => set({ title: event.target.value })}
            />
          </Field>
          {(!short || about.organization) && (
            <Field label={words.where}>
              <Input
                autoComplete="off"
                maxLength={500}
                value={about.organization}
                onChange={(event) => set({ organization: event.target.value })}
              />
            </Field>
          )}
          {(!short || about.place) && (
            <Field label="Place">
              <Input
                autoComplete="off"
                maxLength={300}
                value={about.place}
                onChange={(event) => set({ place: event.target.value })}
              />
            </Field>
          )}
          {about.kind === "project" && (
            <Field
              label="Job for this project"
              hint={periodOf(
                jobs.find((job) => job.id === about.job_id)?.dates,
              )}
            >
              <Select
                value={about.job_id ?? ""}
                onChange={(event) =>
                  set({ job_id: event.target.value || null })
                }
              >
                <option value="">Show on its own</option>
                {jobs.map((job) => (
                  <option value={job.id} key={job.id}>
                    {[job.title, job.organization, periodOf(job.dates)]
                      .filter(Boolean)
                      .join(", ")}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {about.kind === "experience" && (
            <Check
              checked={about.separate ?? false}
              onChange={(event) => set({ separate: event.target.checked })}
            >
              Show this title separately
            </Check>
          )}
          {about.kind === "experience" && (
            <Employment
              value={about.employment}
              onChange={(employment) => set({ employment })}
            />
          )}
          {about.kind === "experience" && (
            <Field label="Level" hint="Say it if the title does not.">
              <Select
                value={about.level}
                onChange={(event) =>
                  set({ level: event.target.value as About["level"] })
                }
              >
                {Object.entries(LEVELS).map(([value, name]) => (
                  <option key={value} value={value}>
                    {name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
        </div>
        {(!short || about.dates.startYear) && (
          <Dates
            value={about.dates}
            tried={tried}
            onChange={(dates) => set({ dates })}
          />
        )}
        <Field label={short ? "How well" : "In short"}>
          <Textarea
            rows={2}
            maxLength={20000}
            value={about.narrative}
            onChange={(event) => set({ narrative: event.target.value })}
          />
        </Field>
        {(!short || draft.now.lines.length > 0) && (
          <Lines
            value={draft.now.lines}
            onChange={(lines) =>
              change({ ...draft, now: { ...draft.now, lines } })
            }
          />
        )}
        {(!short || about.skills.length > 0) && (
          <Field group label="Skills">
            <Words
              add="Add a skill"
              value={about.skills}
              known={allSkills(cached.entries())}
              onChange={(skills) => set({ skills })}
            />
          </Field>
        )}
        {(!short || files.length > 0) && (
          <Files stored={files} value={changedFiles} onChange={setFiles} />
        )}
        <More about={about} set={set} />
      </EditSheet>
      {deleting && entry && (
        <DeleteEntry
          entry={entry}
          lines={lines.length}
          files={files.length}
          onClose={() => setDeleting(false)}
          onDeleted={() => {
            waiting.delete(key);
            form.reset();
            onClose();
          }}
        />
      )}
    </>
  );
}
