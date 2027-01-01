import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { isRefusal } from "../api/refusal";
import { isConflict } from "../query/mutation";
import { useAddJob, useKnownJob } from "../query/shell";
import { placeOf, titleOf } from "../screens/jobs/JobCard";
import {
  fetchJob,
  toItsDesk,
  useCorrect,
  useJob,
  useDecide,
} from "../screens/jobs/data";
import { Compared } from "../screens/jobs/Compared";
import { Details, EMPTY, draftOf, type Draft } from "../screens/jobs/Details";
import { onDay } from "../screens/jobs/facts";
import { jobLink } from "../screens/jobs/link";
import type { Job } from "../screens/jobs/model";
import { langOf } from "../screens/jobs/summary";
import { Button, TextButton } from "../ui/Button";
import { Anew } from "../ui/Anew";
import {
  DRAFT_STAYS,
  differing,
  dropDraft,
  forgetDraft,
  keepDraft,
  readDraft,
} from "../ui/drafts";
import { Field, Textarea } from "../ui/Field";
import { useOffline } from "../ui/Frame";
import { PenIcon } from "../ui/Icon";
import { useLeaving } from "../ui/Leaving";
import { Over } from "../ui/Over";
import { useSlip } from "../ui/Slip";
import { href, navigate } from "./router";

const STEPS = ["Paste the ad", "Check details", "Circle it"];
const PASTE = "Open the ad, copy its text and paste it here.";

/** What did not work, and how to go on. */
interface Wrong {
  error: string;
  hint?: string;
}

/** What the one field holds: an address, a title or the text of an ad. */
function readPasted(value: string) {
  const [, url = "", posting] = /^(https?:\/\/\S+)?\s*([^]*)$/.exec(
    value.trim(),
  )!;
  return { url, posting };
}

/** The title of a pasted ad, if its first line can be one: short, and no
 * sentence. */
function firstLine(posting: string) {
  const line = posting.split("\n")[0].trim();
  return line.length <= 100 && !/[.!?:;,]$/.test(line) ? line : "";
}

const same = (one: Draft, other: Draft) => !differing(one, other).length;

/** Why an ad was not added; only a refusal is sure to have added nothing. */
function refusal(error: unknown): Wrong {
  if (!(error instanceof ApiError) || !isRefusal(error))
    return {
      error: "Chai did not answer. Try again, the job is added only once.",
    };
  if (error.code === "blocked_site")
    return { error: "This site does not let us read its ads.", hint: PASTE };
  if (error.fields.length)
    return { error: "Chai cannot use this address.", hint: PASTE };
  return { error: error.message, hint: PASTE };
}

/** What was pasted and written, until the job has its details. */
const DRAFT = "add-job";
const START = {
  step: 0,
  value: "",
  details: EMPTY,
  /** What the details were read from, and how they were then. */
  from: "",
  read: EMPTY,
  /** What was sent to be added. Without an answer it may be there. */
  sent: null as Draft | null,
  /** The job, once it was added. */
  job: null as Job | null,
};

/**
 * Add a job, from the header, the search or `n`: paste its address or its
 * text, check what chai read, and circle it or not. An address is read by the
 * server, which adds the job at once; a pasted text is added with its details.
 */
export default function AddJob({
  onClose,
  setup,
}: {
  onClose: () => void;
  setup: boolean;
}) {
  const [kept] = useState(() => readDraft(DRAFT, START) ?? START);
  const [step, setStep] = useState(kept.step);
  const [value, setValue] = useState(kept.value);
  // The address as it stands once typing pauses, to look for it.
  const [asked, setAsked] = useState("");
  const [draft, setDraft] = useState(kept.details);
  const [from, setFrom] = useState(kept.from);
  const [asRead, setAsRead] = useState(kept.read);
  const [sent, setSent] = useState(kept.sent);
  const [job, setJob] = useState(kept.job);
  // The corrections of one text are in the way of another one.
  const [asking, setAsking] = useState(false);
  // What another window made of the job.
  const [theirs, setTheirs] = useState<Job | null>(null);
  const [wrong, setWrong] = useState<Wrong | null>(null);
  const [busy, setBusy] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const offline = useOffline();
  const add = useAddJob();
  const correct = useCorrect();
  const decide = useDecide();
  const { say } = useSlip();
  const known = useKnownJob(asked);
  const pasted = readPasted(value);

  const corrected = !!from && !same(draft, asRead);
  // Whether closing now would lose something the person gave.
  const typed =
    step === 0
      ? !!value.trim() || corrected
      : step === 1 && (!job || !same(draft, draftOf(job)));
  useEffect(() => {
    if (typed)
      keepDraft(DRAFT, {
        step,
        value,
        details: draft,
        from,
        read: asRead,
        sent,
        job,
      });
    else dropDraft(DRAFT);
  }, [typed, step, value, draft, from, asRead, sent, job]);
  useEffect(() => {
    const timer = setTimeout(() => setAsked(pasted.url), 300);
    return () => clearTimeout(timer);
  }, [pasted.url]);
  useEffect(() => {
    if (step !== 2) return;
    if (!setup) return title.current?.focus();
    // A late save must not take someone back to a sheet they closed.
    if (job) {
      onClose();
      navigate(href("setup", {}, { step: "done", job: job.id }));
    }
  }, [step, setup, job, onClose]);

  /** Close, and show a job on its own page. */
  function openJob(id: string, triage: string) {
    forgetDraft(DRAFT);
    onClose();
    navigate(href("jobs", {}, jobLink(id, triage)));
  }
  /** Close without a draft; a job that was added stays, and a slip says so. */
  function leave() {
    if (setup && job) return done();
    (job ? forgetDraft : dropDraft)(DRAFT);
    onClose();
    if (job)
      say({
        text: (
          <>
            Added <strong>{titleOf(job)}</strong>.
          </>
        ),
        actions: [{ label: "Open it", run: () => openJob(job.id, job.triage) }],
      });
  }
  /** Close; what was typed and not kept stays a draft. */
  const { leave: close, noRoom } = useLeaving(
    DRAFT,
    () => {
      if (!typed) return leave();
      onClose();
      say({ text: DRAFT_STAYS });
    },
    leave,
  );
  /** Do one thing after the other: a second press waits for the first. */
  async function run(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setWrong(null);
    await work();
    setBusy(false);
  }
  /** Add the job, unless chai had it before: then it is opened. */
  async function addNow(input: Draft) {
    // chai knows an ad by its address, and one without by the key of its draft.
    const { url } = input;
    const again = sent && sent.url === url;
    setSent(input);
    try {
      const added = await add.mutateAsync({ ...input, draft: DRAFT });
      setSent(null);
      if (added.created || again || added.id === job?.id) return added;
      say({
        text: (
          <>
            You had <strong>{titleOf(added)}</strong> already.
          </>
        ),
      });
      openJob(added.id, added.triage);
    } catch (error) {
      if (isRefusal(error)) setSent(null);
      setWrong(refusal(error));
    }
    return null;
  }

  /** Begin with other details: those of a text, or none for an address. */
  function begin(details: Draft, pasted: string) {
    setDraft(details);
    setAsRead(details);
    setFrom(pasted);
    setSent(null);
  }
  /** Read what was pasted: a text here, an address by the server. */
  async function read(anew = false) {
    const { url, posting } = pasted;
    if (posting && value.trim() === from) return setStep(1);
    if (corrected && !anew) return setAsking(true);
    setAsking(false);
    if (posting) {
      // An address that could not be read stays with the text pasted for it.
      const before = readPasted(from).posting ? "" : from;
      const address = url || before;
      const mine = address === before ? job : null;
      const known = mine ? draftOf(mine) : EMPTY;
      const title = firstLine(posting);
      const all = url || !address ? value.trim() : `${address}\n${posting}`;
      begin(
        {
          ...known,
          title: known.title || title,
          url: address,
          // One line that can be a title is the title alone.
          posting: address || title !== posting ? posting : "",
        },
        all,
      );
      setValue(all);
      setJob(mine);
      return setStep(1);
    }
    if (url !== from) begin({ ...EMPTY, url }, url);
    const added = await addNow({ ...EMPTY, url });
    if (!added) return field.current?.select();
    setJob(added);
    if (added.needs_text) {
      setWrong({ error: "Chai could not read this ad.", hint: PASTE });
      return field.current?.select();
    }
    setDraft(draftOf(added));
    setStep(1);
  }
  /** Keep the details of the job, or add the pasted one with them. */
  async function keep(at = job) {
    let now = at;
    if (!now) {
      if (![draft.title, draft.posting, draft.url].some((text) => text.trim()))
        return setWrong({ error: "Write a title or paste the text." });
      // After a lost answer the first words go again, then what came since.
      const first = sent && !draft.url ? sent : draft;
      now = await addNow(first);
      if (!now) return;
      setJob(now);
      if (same(first, draft)) return done();
    }
    try {
      const kept = await correct.mutateAsync({
        id: now.id,
        expected_version: now.version,
        ...draft,
        title: draft.title || undefined,
        company: draft.company || undefined,
      });
      setJob({
        ...now,
        ...draft,
        title: draft.title || now.title,
        company: draft.company || now.company,
        version: kept.version,
      });
    } catch (error) {
      const there =
        isConflict(error) && (await fetchJob(now.id, 0).catch(() => null));
      setTheirs(null);
      if (!there)
        return setWrong({
          error: isRefusal(error)
            ? "The details were not kept. Try again."
            : "Chai did not answer. Try again.",
        });
      // After an answer that was lost they are kept already.
      if (!same(draft, draftOf(there))) return setTheirs(there);
      setJob(there);
    }
    done();
  }
  /** The job is there with its details. */
  function done() {
    // Also when the sheet was closed before the answer came.
    forgetDraft(DRAFT);
    setTheirs(null);
    setStep(2);
  }
  /** Circle the job, which starts its application. */
  async function circle() {
    const outcome = await decide("shortlisted", [job!]);
    if (typeof outcome === "string" || !outcome.done.length)
      return setWrong({
        error:
          outcome === "unknown"
            ? "Chai did not answer. Check your street to see whether it is circled."
            : "It was not circled. Try again.",
      });
    onClose();
    const name = <strong>{titleOf(job!)}</strong>;
    say({
      text: <>Circled {name}.</>,
      actions: [
        {
          label: "Undo",
          undo: true,
          run: async () => {
            const back = await decide("new", outcome.done);
            const undone = typeof back !== "string" && back.done.length > 0;
            say({
              text: undone ? (
                <>{name} is new again.</>
              ) : (
                <>{name} was not changed back. Try it on its page.</>
              ),
              stays: undone ? undefined : "refused",
            });
          },
        },
        ...toItsDesk(outcome.application),
      ],
    });
  }

  const steps = (
    <ol className="ch-steps">
      {STEPS.map((name, index) => (
        <li
          key={name}
          className={index < step ? "done" : index === step ? "now" : undefined}
          aria-current={index === step ? "step" : undefined}
        >
          {setup && index === 2 ? "Review" : name}
        </li>
      ))}
    </ol>
  );
  /** What a form of a step does when it is sent. */
  const sends = (work: () => Promise<void>) => (event: FormEvent) => {
    event.preventDefault();
    void run(work);
  };
  if (step === 2 && setup) return null;
  if (step === 2 && job)
    return (
      <Over title="Add a job" onClose={close}>
        {steps}
        <h2 className="ch-sign" ref={title} tabIndex={-1} lang={langOf(job)}>
          {titleOf(job)}
        </h2>
        <p>
          {placeOf(job) && `${placeOf(job)}. `}
          It is in Jobs now.
        </p>
        {wrong && <p role="alert">{wrong.error}</p>}
        <div className="foot">
          <TextButton onClick={leave}>Leave it there</TextButton>
          <Button
            main
            disabled={offline}
            busy={busy && "Circling it"}
            onClick={() => void run(circle)}
          >
            <PenIcon />
            Circle it
          </Button>
        </div>
      </Over>
    );
  if (theirs)
    return (
      <Compared
        draft={draft}
        theirs={theirs}
        keeping={busy}
        onMine={() => void run(() => keep(theirs))}
        onTheirs={() => {
          setJob(theirs);
          setDraft(draftOf(theirs));
          setTheirs(null);
        }}
        onClose={() => {
          close();
          setTheirs(null);
        }}
      />
    );
  if (step === 1)
    return (
      <Over title="Add a job" onClose={close}>
        {steps}
        <form key="details" onSubmit={sends(() => keep())}>
          <Details
            draft={draft}
            onChange={setDraft}
            companyNeeded={!!job?.company}
            titleNeeded={!!job}
            readOnly={busy}
            error={wrong?.error}
          />
          {noRoom}
          <div className="foot">
            {job ? (
              <TextButton onClick={leave}>Leave it as it is</TextButton>
            ) : (
              <Button onClick={() => setStep(0)}>Back</Button>
            )}
            <Button
              main
              type="submit"
              disabled={offline}
              busy={busy && "Keeping it"}
            >
              Keep it
            </Button>
          </div>
        </form>
      </Over>
    );
  return (
    <Over title="Add a job" onClose={close}>
      {steps}
      {!wrong && <h2 className="ch-sign">Which job did you find?</h2>}
      <form onSubmit={sends(() => read())}>
        <Field label="Its address, or its whole text" {...wrong}>
          <Textarea
            ref={field}
            required={!corrected}
            readOnly={busy}
            rows={wrong ? 1 : 4}
            className="grows"
            data-focus
            autoFocus
            placeholder="https://"
            maxLength={200000}
            value={value}
            onChange={(event) => {
              setValue(event.target.value);
              setWrong(null);
              setAsking(false);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.metaKey || event.ctrlKey))
                event.currentTarget.form?.requestSubmit();
            }}
          />
        </Field>
        {asking && (
          <Anew
            was="You corrected the details of another text."
            back="Go back to my corrections"
            onBack={() => {
              setValue(from);
              setAsking(false);
              setStep(1);
            }}
            anew="Begin with the new text"
            onAnew={() => void run(() => read(true))}
          />
        )}
        {job && <p>Its address is in Jobs now, without the text.</p>}
        {known && known.id !== job?.id && (
          <div className="ch-trouble" role="status">
            <strong>You have this one already.</strong>{" "}
            <bdi>{titleOf(known)}</bdi>
            {known.company && ` at ${known.company}`},{" "}
            {known.triage === "dismissed" && known.dismissal?.at
              ? `put aside ${onDay(known.dismissal.at)}`
              : known.triage === "shortlisted"
                ? "circled"
                : `found ${onDay(known.created_at)}`}
            .{" "}
            <TextButton onClick={() => openJob(known.id, known.triage)}>
              Open it
            </TextButton>
          </div>
        )}
        {noRoom}
        <div className="foot">
          <TextButton onClick={leave}>
            {job ? "Leave it there" : "Cancel"}
          </TextButton>
          <Button
            main
            type="submit"
            disabled={offline}
            busy={busy && "Reading it"}
          >
            Read it
          </Button>
        </div>
      </form>
    </Over>
  );
}

/** The job kept in First steps, including after a reload of Review. */
export function AddedJob({ id }: { id: string }) {
  const { job } = useJob(id);
  if (!job) return null;
  return (
    <p className="any">
      Added{" "}
      <a
        className="ch-link"
        href={href("jobs", {}, jobLink(job.id, job.triage))}
      >
        <bdi lang={langOf(job)}>{titleOf(job)}</bdi>
      </a>
      .
    </p>
  );
}
