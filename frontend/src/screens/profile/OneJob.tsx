// The same title typed twice at one employer: one job with several projects, or not.
import { useRef, useState, type FormEvent } from "react";
import { focusPage, onceGone } from "../../shell/Main";
import { isConflict, useApiMutation } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { Field, Input } from "../../ui/Field";
import { useSlip } from "../../ui/Slip";
import { NotDone } from "../../ui/Trouble";
import { writes, type Entry } from "./data";
import { periodOf } from "./display";
import type { Dates } from "./model";

/** What a press did, and how to take it back. */
interface Done {
  said: string;
  back: () => Promise<unknown>;
}
const touches = ["career", "documents"] as const;

/** Make one job. The service moves everything in one step, or nothing. */
async function join(jobs: Entry[], names: Record<string, string>) {
  const { id } = await writes.join(
    jobs.map(({ id, version }) => ({
      career_id: id,
      expected_version: version,
      title: names[id].trim(),
    })),
  );
  return { said: "Made it one job.", back: () => writes.undoJoin(id) };
}

/** Keep all but the first apart, so that no two of them are joined. */
async function keepApart([, ...others]: Entry[]) {
  /** Write the choice to each, and give the entries as they are then. */
  async function mark(jobs: Entry[], separate: boolean) {
    const marked: Entry[] = [];
    for (const { id, version } of jobs)
      marked.push(
        await writes.updateEntry(id, { separate, expected_version: version }),
      );
    return marked;
  }
  const apart = await mark(others, true);
  return { said: "Kept them apart.", back: () => mark(apart, false) };
}

/** The question above the jobs it is about, and what to call their projects. */
export function OneJob({ jobs }: { jobs: Entry[] }) {
  const { say } = useSlip();
  const box = useRef<HTMLFormElement>(null);
  const [naming, setNaming] = useState(false);
  const [names, setNames] = useState<Record<string, string>>({});
  const [tried, setTried] = useState(false);
  const undo = useApiMutation({
    touches,
    mutationFn: (back: Done["back"]) => back(),
    onError: (error) =>
      say({
        text: isConflict(error)
          ? "This has changed since. Chai left it as it is."
          : "Chai did not answer. Look at your jobs here to see if it worked.",
        stays: "refused",
      }),
  });
  const press = useApiMutation({
    touches,
    mutationFn: (run: () => Promise<Done>) => run(),
    onSuccess: ({ said, back }) => {
      onceGone(box.current, focusPage);
      say({
        text: said,
        actions: [{ label: "Undo", undo: true, run: () => undo.mutate(back) }],
      });
    },
  });
  const missing = ({ id }: Entry) => !names[id]?.trim();

  /** Show the other half, with the focus on its first control. */
  function show(naming: boolean) {
    onceGone(document.activeElement, () =>
      box.current?.querySelector<HTMLElement>("input, button")?.focus(),
    );
    press.reset();
    setTried(false);
    setNaming(naming);
  }

  /** Go to the first empty name, or make one job. */
  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    const empty = jobs.findIndex(missing);
    if (empty >= 0) box.current!.querySelectorAll("input")[empty].focus();
    else if (!press.isPending) press.mutate(() => join(jobs, names));
  }

  const question = naming
    ? "What did you work on?"
    : "Is this one job with different projects?";
  return (
    <form
      ref={box}
      className="stack s"
      aria-label={question}
      noValidate
      onSubmit={submit}
    >
      <p>
        <strong>{question}</strong>
        {naming && " Each one becomes a project under your job."}
      </p>
      {naming && (
        <div className="cols cv-pair">
          {jobs.map((job) => (
            <Field
              key={job.id}
              label={periodOf(job.dates as Partial<Dates>)}
              error={
                tried && missing(job) ? "This cannot be empty." : undefined
              }
            >
              <Input
                autoComplete="off"
                maxLength={300}
                value={names[job.id] ?? ""}
                onChange={(event) =>
                  setNames({ ...names, [job.id]: event.target.value })
                }
              />
            </Field>
          ))}
        </div>
      )}
      {press.error && (
        <NotDone
          error={press.error}
          what="This was not kept."
          unsure="Look at your jobs here, then try again."
        >
          {isConflict(press.error)
            ? "A job was changed in another window. Try again."
            : press.error.message}
        </NotDone>
      )}
      <div className="ch-acts">
        {naming ? (
          <>
            <Button main type="submit" busy={press.isPending && "Making it"}>
              Make it one job
            </Button>
            <TextButton onClick={() => show(false)}>Cancel</TextButton>
          </>
        ) : (
          <>
            <Button onClick={() => show(true)}>Yes, one job</Button>
            <Button
              busy={press.isPending && "Keeping them apart"}
              onClick={() => press.mutate(() => keepApart(jobs))}
            >
              No, keep them apart
            </Button>
          </>
        )}
      </div>
    </form>
  );
}
