// Keeping what a sheet of Profile changed: the steps, one after the other, and
// what happens when another window was quicker or one step is refused.
import { useRef, useState } from "react";
import { ApiError, type Schema } from "../../api/client";
import { newKey } from "../../api/key";
import { isRefusal } from "../../api/refusal";
import { upload } from "../../api/upload";
import { isConflict, useApiMutation } from "../../query/mutation";
import type { Resource } from "../../query/query";
import type { Clash } from "../../ui/Both";
import { keepDraft, readDraft, useDraft } from "../../ui/drafts";
import { useSlip } from "../../ui/Slip";
import { cached, writes, type Entry, type EntryFile } from "./data";
import { batchesOf, byPosition, datesOf, placeNew } from "./model";
import type { Failure } from "../ai/programs";
import {
  changed,
  placed,
  same,
  takenOut,
  written,
  type About,
  type EntryDraft,
  type Line,
  type MeDraft,
} from "./entry";
import { failure } from "./failure";
import { partOf } from "./display";

/** The files of an entry that are added or taken out with the rest. */
export interface FileChanges {
  added: File[];
  removed: EntryFile[];
}

/** Make room for a new entry where its dates put it: its position. */
async function makeRoom(about: About) {
  const part = byPosition(cached.entries()).filter(
    (entry) => partOf(entry.kind) === partOf(about.kind),
  );
  const { position, moves } = placeNew(part, storedDates(about));
  for (const move of moves)
    await writes.updateEntry(move.id, {
      expected_version: part.find((entry) => entry.id === move.id)!.version,
      position: move.position,
    });
  return position;
}

type Kept = (change: Partial<EntryDraft>, files?: FileChanges) => void;

/**
 * A create that is sent again gets what it stored the first time, as it is
 * now. With a later version somebody changed it meanwhile.
 */
function onlyCreated({ version }: { version: number }) {
  if (version > 1) throw new ApiError({ code: "version_conflict" }, 409);
}

/** The dates of a form as they are stored. */
function storedDates({ dates }: About) {
  const read = datesOf(dates);
  if (read.error !== undefined) throw Error(read.error);
  return read.dates && { ...read.dates, current: Boolean(read.dates.current) };
}

/** What the form says of an entry, as it is stored. */
function fieldsOf(about: About, stored?: Entry) {
  const metadata = { ...stored?.metadata };
  if (about.place.trim()) metadata.location = about.place.trim();
  else delete metadata.location;
  if (about.kind === "experience" && about.employment)
    metadata.employment_kind = about.employment;
  else delete metadata.employment_kind;
  if (about.kind === "experience" && about.level)
    metadata.job_level = about.level;
  else delete metadata.job_level;
  return {
    kind: about.kind,
    title: about.title.trim(),
    organization: about.organization.trim(),
    narrative: about.narrative.trim(),
    skills: about.skills,
    dates: storedDates(about),
    metadata,
  };
}

/**
 * Create the entry. What is sent goes into the draft first (`hold`): after a
 * lost answer the same is sent again, whatever was typed since, and gives the
 * entry it stored.
 */
async function create(draft: EntryDraft, hold: Kept) {
  const { about } = draft.now;
  const sent = draft.sent ?? { about, position: await makeRoom(about) };
  hold({ sent });
  try {
    const entry = await writes.createEntry({
      ...fieldsOf(sent.about),
      position: sent.position,
      idempotency_key: draft.key,
    });
    return { entry, about: sent.about };
  } catch (error) {
    // Refused, nothing is stored under the key. In a conflict another window
    // used the key of this draft for other words.
    if (isRefusal(error))
      hold({ sent: null, key: isConflict(error) ? newKey() : draft.key });
    throw error;
  }
}

/** Store the entry itself: a new one, or only what the person changed. */
async function keepAbout(draft: EntryDraft, kept: Kept, hold: Kept) {
  const { about } = draft.now;
  let { id, versions, was } = draft;
  /** Go on from what is stored now. */
  function stored(entry: Entry, now: About) {
    const { checked, visibility } = was.about;
    id = entry.id;
    versions = { ...versions, [id]: entry.version };
    // Whether it is checked and used comes at the end.
    was = { ...was, about: { ...now, checked, visibility } };
    kept({ id, versions, was, sent: null });
  }
  if (!id) {
    const made = await create(draft, hold);
    stored(made.entry, made.about);
    onlyCreated(made.entry);
  }
  // What was not changed here may have changed elsewhere, and stays.
  const mine = new Set<string>(changed(was.about, about));
  const patch = Object.fromEntries(
    Object.entries(
      fieldsOf(
        about,
        cached.entries().find((entry) => entry.id === id),
      ),
    ).filter(([key]) =>
      key === "metadata"
        ? mine.has("place") || mine.has("employment") || mine.has("level")
        : mine.has(key),
    ),
  );
  if (Object.keys(patch).length)
    stored(
      await writes.updateEntry(id!, {
        ...patch,
        expected_version: versions[id!],
      }),
      about,
    );
  return id!;
}

/** Store one line, new or changed. */
async function keepLine(at: EntryDraft, line: Line, kept: Kept) {
  const old = at.was.lines.find((other) => other.key === line.key);
  if (
    old &&
    same(old.text, line.text) &&
    old.always === line.always &&
    old.position === line.position
  )
    return;
  const body = {
    text: line.text.trim(),
    always_include: line.always,
    position: line.position,
  };
  const saved = old
    ? await writes.updateHighlight(line.key, {
        ...body,
        expected_version: at.versions[line.key],
      })
    : await writes.createHighlight({
        ...body,
        career_id: at.id!,
        idempotency_key: line.key,
        approved: false,
      });
  const now: Line = { ...line, key: saved.id, stored: true };
  const before: Line = {
    ...now,
    checked: old?.checked ?? false,
    hidden: old?.hidden ?? false,
  };
  /** The lines with this one in its place. */
  const swap = (lines: Line[], to: Line) =>
    lines.map((other) => (other.key === line.key ? to : other));
  kept({
    versions: { ...at.versions, [saved.id]: saved.version },
    was: {
      ...at.was,
      lines: old ? swap(at.was.lines, before) : [...at.was.lines, before],
    },
    now: { ...at.now, lines: swap(at.now.lines, now) },
  });
  if (!old) onlyCreated(saved);
}

/** What a review can say of a fact. */
type Said = Pick<About, "checked" | "visibility">;
const saidOfLine = (line: Line): Said => ({
  checked: line.checked,
  visibility: line.hidden ? "hidden" : "visible",
});

/** What is left to say of the entry and its lines, in one review. */
function reviewsOf(at: EntryDraft) {
  const { was, now } = at;
  /** One fact: only what differs from what is stored. */
  function item(type: "entry" | "highlight", id: string, from: Said, to: Said) {
    const change = {
      ...(from.checked !== to.checked && { verified: to.checked }),
      ...(from.visibility !== to.visibility && { visibility: to.visibility }),
    };
    return Object.keys(change).length
      ? [{ type, id, expected_version: at.versions[id], ...change }]
      : [];
  }
  const before = new Map(was.lines.map((line) => [line.key, line]));
  return [
    ...item("entry", at.id!, was.about, now.about),
    ...written(now.lines).flatMap((line) =>
      item(
        "highlight",
        line.key,
        saidOfLine(before.get(line.key)!),
        saidOfLine(line),
      ),
    ),
  ];
}

/** The draft after a review, with what the service now holds. */
function reviewed(
  at: EntryDraft,
  items: Schema<"ReviewedFact">[],
): Partial<EntryDraft> {
  const done = new Map(items.map((item) => [item.id, item]));
  /** One half of the draft: what it was, or what it is. */
  const half = ({ about, lines }: EntryDraft["now"]) => {
    const own = done.get(at.id!);
    return {
      about: own
        ? {
            ...about,
            checked: own.verified,
            visibility: own.visibility,
          }
        : about,
      lines: lines.map((line) => {
        const item = done.get(line.key);
        return item
          ? {
              ...line,
              checked: item.verified,
              hidden: item.visibility === "hidden",
            }
          : line;
      }),
    };
  };
  return {
    versions: {
      ...at.versions,
      ...Object.fromEntries(items.map((item) => [item.id, item.version])),
    },
    was: half(at.was),
    now: half(at.now),
  };
}

/**
 * Keep an entry with its lines and files, step by step. `step` gets what is
 * left after each one, so that nothing kept is sent twice, and `hold` the
 * draft that has to outlast a lost answer.
 */
export async function keepEntry(
  draft: EntryDraft,
  files: FileChanges,
  step: (draft: EntryDraft, files: FileChanges) => void,
  hold: (draft: EntryDraft) => void = () => undefined,
) {
  let at = draft;
  const kept: Kept = (change, left = files) => {
    at = { ...at, ...change };
    files = left;
    step(at, files);
  };
  const id = await keepAbout(at, kept, (change) => {
    at = { ...at, ...change };
    hold(at);
  });
  for (const line of takenOut(at)) {
    await writes.deleteHighlight(line.key, at.versions[line.key]);
    const lines = at.was.lines.filter((other) => other.key !== line.key);
    kept({ was: { ...at.was, lines } });
  }
  for (const line of placed(written(at.now.lines)))
    await keepLine(at, line, kept);
  for (const batch of batchesOf(reviewsOf(at)))
    kept(reviewed(at, (await writes.review(batch)).items));
  for (const file of files.removed) {
    await writes.deleteFile(file.id, file.version);
    const removed = files.removed.filter((other) => other !== file);
    kept({}, { ...files, removed });
  }
  for (const file of files.added) {
    await upload("career", id, file);
    const added = files.added.filter((other) => other !== file);
    kept({}, { ...files, added });
  }
}

/** Keep what the person says about themselves: only what they changed. */
export function keepMe({ version, was, now }: MeDraft) {
  const patch: Schema<"ProfileUpdate"> = { expected_version: version };
  for (const key of changed(was, now))
    if (key === "links")
      patch.links = now.links
        .map(({ label, url }) => ({ label: label.trim(), url: url.trim() }))
        .filter((link) => link.url);
    else patch[key] = now[key].trim();
  return writes.profile(patch);
}

const ELSEWHERE = {
  gone: {
    what: "This was deleted in another window.",
    help: "What you typed is still here. Copy it into a new entry if you want to keep it.",
  },
  unread: {
    what: "This was changed in another window.",
    help: "Chai could not read it again. What you typed is still here. Try again.",
  },
  again: {
    what: "This keeps changing in another window.",
    help: "What you typed is still here. Try again.",
  },
} satisfies Record<string, Failure>;

/**
 * The form of a sheet: its draft in this browser, and keeping it. When another
 * window changed the same record, the draft goes on top of it: by itself where
 * the two do not touch each other, and otherwise the person sees both.
 */
export function useForm<Draft>({
  key,
  start,
  write,
  read,
  rebase,
  onKept,
  touches = ["career", "documents", "files"],
  unread = cached.entryInvalidated,
}: {
  /** Where the draft is kept. It holds what it started from, so an older one
   * is put on top of a newer record and not over it. */
  key: string;
  /** The record as it is stored now. */
  start: Draft;
  /** All steps; `step` gets the draft after each, `hold` one to go on from
   * although nothing was kept yet. */
  write: (
    draft: Draft,
    step: (draft: Draft) => void,
    hold: (draft: Draft) => void,
  ) => Promise<unknown>;
  /** The record as it was read last, or null when it is gone. */
  read: (draft: Draft) => Draft | null;
  rebase: (draft: Draft, there: Draft) => { draft: Draft; clashes: Clash[] };
  onKept: (draft: Draft) => void;
  touches?: readonly Resource[];
  /** Whether the record could not be read again after the write. */
  unread?: () => boolean;
}) {
  // The own draft on top of the other change. Before one of the two is chosen
  // the draft itself stays as it was, so the next try asks again.
  const [asked, ask] = useState<ReturnType<typeof rebase> | null>(() => {
    const left = readDraft(key, start);
    if (!left) return null;
    const next = rebase(left, start);
    if (next.clashes.length) return next;
    keepDraft(key, next.draft);
    return null;
  });
  const { value: draft, change, reset } = useDraft(key, start);
  const { take } = useSlip();
  const [trouble, setTrouble] = useState<Failure | null>(null);
  const [busy, setBusy] = useState(false);
  // The draft after the last step, and whether any step was kept.
  const steps = useRef({ draft, some: false });
  const mutation = useApiMutation({
    touches,
    mutationFn: (draft: Draft) =>
      write(
        draft,
        (next) => (steps.current = { draft: next, some: true }),
        (next) => {
          steps.current.draft = next;
          keepDraft(key, next);
        },
      ),
  });

  /** One try; after a change elsewhere that touches nothing here, another. */
  async function attempt(draft: Draft, tries: number): Promise<void> {
    steps.current.draft = draft;
    try {
      await mutation.mutateAsync(draft);
      reset();
      return onKept(steps.current.draft);
    } catch (cause) {
      const left = steps.current.draft;
      const old = unread();
      const there = old ? null : read(left);
      const next = there ? rebase(left, there) : { draft: left, clashes: [] };
      const clash = next.clashes.length > 0;
      change(clash ? left : next.draft);
      if (clash) ask(next);
      if (!there && !old) setTrouble(ELSEWHERE.gone);
      else if (!isConflict(cause))
        setTrouble(failure(cause as Error, steps.current.some));
      else if (!there) setTrouble(ELSEWHERE.unread);
      else if (clash) return;
      else if (tries) await attempt(next.draft, tries - 1);
      else setTrouble(ELSEWHERE.again);
    }
  }

  return {
    draft,
    change,
    reset,
    busy,
    trouble,
    clashes: asked?.clashes ?? [],
    /** Put the question about the two windows away, undecided. */
    later: () => ask(null),
    /** Keep it: over the other change if that was shown. */
    keep: async () => {
      if (busy) return;
      // What an earlier one says would look like the answer to this one.
      take();
      const mine = asked?.draft ?? draft;
      steps.current = { draft: mine, some: false };
      ask(null);
      setTrouble(null);
      setBusy(true);
      try {
        await attempt(mine, 2);
      } finally {
        setBusy(false);
      }
    },
  };
}

/** What `useForm` gives to the sheet around the form. */
export type Forms<Draft> = ReturnType<typeof useForm<Draft>>;
