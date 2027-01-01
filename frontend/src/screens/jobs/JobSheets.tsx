import { useState, type FormEvent, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, call } from "../../api/client";
import { isRefusal } from "../../api/refusal";
import { isConflict } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { DRAFT_STAYS, differing, forgetDraft, useDraft } from "../../ui/drafts";
import { Field, Input } from "../../ui/Field";
import { plural } from "../../ui/format";
import { useLeaving } from "../../ui/Leaving";
import { Over } from "../../ui/Over";
import { SiteLink } from "../../ui/SiteLink";
import { useSlip } from "../../ui/Slip";
import { useSettled } from "../../ui/useSettled";
import { placeOf, titleOf } from "./JobCard";
import { belongings } from "./belongings";
import { Compared } from "./Compared";
import { Details, draftOf } from "./Details";
import {
  detailsDraft,
  jobKeys,
  fetchJob,
  readJob,
  useCorrect,
  useJob,
} from "./data";
import { sourceName } from "../sources/labels";
import { sourceLabel, type Job, type JobSummary } from "./model";
import { addedBy, addedHere } from "./opened";
import type { SheetOf } from "./sheets";
import { dayText, langOf } from "./summary";
import type { Find } from "./useFind";

/** Why an address was refused, for its field; null if it was not. */
function refusedAddress(error: unknown) {
  if (!(error instanceof ApiError)) return null;
  if (error.code === "identity_conflict")
    return {
      error: "Another job has this address.",
      hint: "Merge the two instead, or write another one.",
    };
  return error.fields.some((field) => field.startsWith("url"))
    ? {
        error: "Chai cannot use this address.",
        hint: "It starts with https:// and has no password in it.",
      }
    : null;
}

/**
 * Put right what an ad says. A corrected detail stays when its source reads
 * the ad again. A change made somewhere else meanwhile is never written over.
 */
function Correct({ job, onClose }: { job: Job; onClose: () => void }) {
  const { say } = useSlip();
  // A draft keeps the version it was written against: after another change
  // both are shown, and neither is written over the other.
  const form = useDraft(detailsDraft(job.id), {
    ...draftOf(job),
    version: job.version,
  });
  const { version, ...draft } = form.value;
  // What the other change left, to compare before one of the two is kept.
  const [theirs, setTheirs] = useState<Job | null>(null);
  const save = useCorrect();
  const address = refusedAddress(save.error);
  const { leave, noRoom } = useLeaving(
    detailsDraft(job.id),
    () => {
      onClose();
      if (form.changed) say({ text: DRAFT_STAYS });
    },
    drop,
  );
  /** Close, and throw away what was changed. */
  function drop() {
    form.reset();
    onClose();
  }
  /** Keep the details, on top of the version the person has seen. */
  async function send(expected_version: number) {
    const now = theirs ?? job;
    // The same text alone says that it is whole. Beside a change it says nothing.
    const text =
      draft.posting === now.posting && differing(draft, draftOf(now)).length
        ? undefined
        : draft.posting;
    try {
      await save.mutateAsync({
        id: job.id,
        expected_version,
        ...draft,
        posting: text,
        url: draft.url === job.url ? undefined : draft.url,
        // A company that was not known can stay so.
        company: draft.company || undefined,
      });
    } catch (error) {
      if (!isConflict(error) || refusedAddress(error)) {
        // The form says what is wrong, also after a comparison.
        form.change({ ...draft, version: expected_version });
        return setTheirs(null);
      }
      const now = await fetchJob(job.id, 0).catch(() => null);
      if (!now) return setTheirs(null);
      // After an answer that was lost they are kept already.
      if (differing(draft, draftOf(now)).length) return setTheirs(now);
    }
    drop();
    say({
      text: (
        <>
          The details of <strong>{draft.title}</strong> are kept.
        </>
      ),
    });
  }
  if (theirs)
    return (
      <Compared
        draft={draft}
        theirs={theirs}
        keeping={save.isPending}
        onMine={() => void send(theirs.version)}
        onTheirs={() => {
          form.change({ ...draftOf(theirs), version: theirs.version });
          forgetDraft(detailsDraft(job.id));
          setTheirs(null);
        }}
        onClose={() => {
          leave();
          setTheirs(null);
        }}
      />
    );
  return (
    <Over title="Correct details" onClose={leave}>
      <form
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void send(version);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey))
            event.currentTarget.requestSubmit();
        }}
      >
        <Details
          draft={draft}
          onChange={(next) => form.change({ ...next, version })}
          companyNeeded={!!job.company}
          titleNeeded
          readOnly={save.isPending}
          address={address ?? {}}
          error={
            save.isError &&
            !address &&
            (isConflict(save.error)
              ? "This job was changed in another window, and chai could not read it again. Try again."
              : isRefusal(save.error)
                ? "The details were not kept."
                : "Chai did not answer. Try again.")
          }
        />
        {noRoom}
        <div className="foot">
          <TextButton onClick={drop}>Cancel</TextButton>
          <Button main type="submit" busy={save.isPending && "Keeping it"}>
            Keep it
          </Button>
        </div>
      </form>
    </Over>
  );
}

/** Jobs whose title or company matches, to merge with. */
function useJobSearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: jobKeys.search(q),
    enabled,
    staleTime: 30_000,
    queryFn: async ({ signal }) =>
      (
        await call(
          api.GET("/api/v1/jobs", {
            params: { query: { q, limit: 8 } },
            signal,
          }),
        )
      ).items,
  });
}

/** One job of two for the same vacancy: find the other one, which stays. */
function Merge({
  job,
  find,
  onClose,
}: {
  job: Job;
  find: Find;
  onClose: () => void;
}) {
  const [typed, setTyped] = useState(job.title);
  const [chosen, setChosen] = useState("");
  const q = useSettled(typed.trim(), 250);
  const found = useJobSearch(q, q.length >= 2);
  const others = (found.data ?? []).filter((item) => item.id !== job.id);
  const other = others.find((item) => item.id === chosen);
  return (
    <Over title="Merge two jobs" onClose={onClose}>
      <h2 className="ch-sign">Which one is the same?</h2>
      <Field label="Find it">
        <Input
          enterKeyHint="search"
          data-focus
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
      </Field>
      {others.length > 0 ? (
        <Choice
          label="The same job"
          value={chosen}
          onChange={setChosen}
          options={others.map((item) => ({
            value: item.id,
            label: <span lang={langOf(item)}>{titleOf(item)}</span>,
            hint: `${placeOf(item)}. ${
              item.triage === "dismissed"
                ? "Put aside"
                : `Found ${dayText(item.created_at)}`
            }`,
          }))}
        />
      ) : (
        <p role="status">
          {found.isError
            ? "Chai did not answer. Type again to look once more."
            : q.length < 2
              ? "Type a title or a company."
              : found.isPending
                ? "Looking."
                : "No other job matches."}
        </p>
      )}
      <p>
        The one you choose stays. It gets the notes, papers and applications of
        the other.
      </p>
      <div className="foot">
        <TextButton onClick={onClose}>Cancel</TextButton>
        <Button
          main
          disabled={!other}
          onClick={() => {
            onClose();
            if (other) void find.merge(job, other);
          }}
        >
          Merge them
        </Button>
      </div>
    </Over>
  );
}

/** What kind of source had an ad: the site where it is known. */
function kindOf(job: Job, { url, source_kind }: Job["postings"][number]) {
  if (url && url === job.url) return sourceLabel(job);
  return source_kind === "sites" ? "Search" : sourceName(source_kind!);
}

/** Since when a source has an ad, and when it had it last, unless today. */
function seen({ first_seen_at, last_seen_at }: Job["postings"][number]) {
  const last = dayText(last_seen_at);
  return `seen ${dayText(first_seen_at)}${last === dayText(new Date()) ? "" : `, last seen ${last}`}.`;
}

/** Where a job was seen: each source, since when, and whether it still is. */
function Found({ job: initial, onClose }: { job: Job; onClose: () => void }) {
  const { data: job = initial } = useQuery({
    queryKey: jobKeys.one(initial.id),
    queryFn: ({ signal }) => readJob(initial.id, signal),
    enabled: false,
  });
  return (
    <Over title="Where this job was found" onClose={onClose}>
      {job.postings.length ? (
        <div className="ch-rows">
          {job.postings.map((posting) => (
            <div key={posting.id}>
              <strong>
                {posting.source_name ||
                  (posting.source_id
                    ? "A removed source"
                    : addedBy(posting) || "Added here")}
              </strong>
              <br />
              {posting.unlisted_at
                ? `No longer listed there since ${dayText(posting.unlisted_at)}`
                : posting.source_kind
                  ? `${kindOf(job, posting)}, first ${seen(posting)}`
                  : `First ${seen(posting)}`}{" "}
              <SiteLink
                url={posting.url}
                aria-label={`Open the ad${posting.source_name ? ` from ${posting.source_name}` : ""}`}
              >
                Open
              </SiteLink>
            </div>
          ))}
        </div>
      ) : (
        <p>
          {addedHere(job)
            ? "It was added here. No source has seen it."
            : `${sourceLabel(job)} had it, but none of your sources lists it.`}
        </p>
      )}
    </Over>
  );
}

/** Delete jobs with all that belongs to them, after saying what that is. */
function Forget({
  jobs,
  find,
  onClose,
}: {
  jobs: JobSummary[];
  find: Find;
  onClose: () => void;
}) {
  const one = jobs.length === 1;
  const { job } = useJob(one ? jobs[0].id : "");
  const applications = jobs.reduce(
    (sum, { application_count }) => sum + application_count,
    0,
  );
  const fresh = jobs.filter((job) => job.triage === "new");
  const goes: ReactNode[] = [
    ...jobs.slice(0, 5).map((job) => titleOf(job)),
    jobs.length > 5 && `${jobs.length - 5} more`,
    job
      ? belongings(job)
      : `${one ? "Its" : "Their"} ${applications ? "applications, papers and " : ""}notes`,
  ].filter(Boolean);
  return (
    <Over
      title={one ? "Forget a job" : `Forget ${plural(jobs.length, "job")}`}
      onClose={onClose}
    >
      <h2 className="ch-sign">Forget {one ? "it" : "them"} for good?</h2>
      <div className="ch-two">
        <div>
          <strong>Goes</strong>
          <ul>
            {goes.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </div>
        <div>
          <strong>Good to know</strong>
          <ul>
            <li>
              If a source finds {one ? "it" : "one"} again, it comes back as new
            </li>
          </ul>
        </div>
      </div>
      {fresh.length > 0 && (
        <p>
          If you only want {one ? "it" : "them"} out of sight, put{" "}
          {one ? "it" : "them"} aside.
        </p>
      )}
      <div className="foot">
        {fresh.length > 0 && (
          <Button
            onClick={() => {
              onClose();
              void find.decide(fresh, "dismissed");
            }}
          >
            Put {one ? "it" : "them"} aside instead
          </Button>
        )}
        <Button
          onClick={() => {
            onClose();
            void find.decide(jobs, "forget");
          }}
        >
          Forget {one ? "it" : "them"} for good
        </Button>
      </div>
    </Over>
  );
}

/** The sheets over Jobs that are needed now and then. */
export default function Sheets({
  sheet,
  find,
  onClose,
}: {
  sheet: SheetOf;
  find: Find;
  onClose: () => void;
}) {
  if (sheet.kind === "forget")
    return <Forget jobs={sheet.jobs} find={find} onClose={onClose} />;
  if (sheet.kind === "correct")
    return <Correct job={sheet.job} onClose={onClose} />;
  if (sheet.kind === "merge")
    return <Merge job={sheet.job} find={find} onClose={onClose} />;
  return <Found job={sheet.job} onClose={onClose} />;
}
