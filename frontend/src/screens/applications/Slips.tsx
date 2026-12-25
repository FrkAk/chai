// What is asked about an application before it changes: how much it is wanted,
// its papers, a wrong status and its end. The stamps are in stamps.tsx.
import { useRef, useState, type ComponentProps } from "react";
import { isConflict } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { Choice } from "../../ui/Choice";
import { Check, Day, Field, Select } from "../../ui/Field";
import { readDay } from "../../ui/days";
import { capital, named, plural } from "../../ui/format";
import { Over } from "../../ui/Over";
import { GoesAndStays } from "../../ui/Sheet";
import { useSlip } from "../../ui/Slip";
import {
  Asking,
  dayAlone,
  useRecorded,
  type SlipName,
  type SlipProps,
} from "./Asking";
import {
  ChangedApplication,
  useDeleteApplication,
  type ApplicationRow,
} from "./data";
import type { Patch } from "./list";
import { Refused } from "./Refused";
import {
  End,
  Invited,
  Offered,
  OtherAnswer,
  OtherEnd,
  OtherTerms,
  OtherTime,
  Sent,
  WhichAnswer,
} from "./stamps";
import { nameOf, PRIORITIES, STAGE_NAMES } from "./words";

/** One of the five priorities, or none yet. */
function PriorityField({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field
      label="How important is it to you?"
      hint="The next deadline comes first, then this."
    >
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">Not decided</option>
        {PRIORITIES.map((word, index) => (
          <option key={word} value={index + 1}>
            {word}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** The priority of several applications. */
export function SetPriority({
  apps,
  set,
  onClose,
}: {
  apps: ApplicationRow[];
  set: (priority: number | null) => Promise<unknown>;
  onClose: () => void;
}) {
  const [value, setValue] = useState("");
  return (
    <Asking
      title={`Priority of ${plural(apps.length, "application")}`}
      action="Keep it"
      onSubmit={() => set(value ? Number(value) : null)}
      onClose={onClose}
    >
      <PriorityField value={value} onChange={setValue} />
    </Asking>
  );
}

/** The day the ad closes, and how much the person wants this job. */
function Plan(props: SlipProps) {
  const { app, onClose } = props;
  const { typed, set, keep, ...typing } = useRecorded<{
    deadline: string;
    priority: string;
  }>(
    props,
    `plan-${app.id}`,
    ({ deadline, priority }) => ({
      deadline: deadline ?? "",
      priority: String(priority ?? ""),
    }),
    {
      deadline: ["The deadline", dayAlone],
      priority: ["The priority", (value) => PRIORITIES[+value - 1]],
    },
  );
  const { deadline, priority } = typed;
  return (
    <Asking
      title="Deadline and priority"
      action="Keep it"
      typed={typing}
      left={
        <TextButton disabled={!deadline} onClick={() => set({ deadline: "" })}>
          No deadline
        </TextButton>
      }
      disabled={readDay(deadline) === null}
      onSubmit={() =>
        keep(
          (next, changed) => ({
            ...(changed.includes("deadline") && {
              deadline: next.deadline || null,
            }),
            ...(changed.includes("priority") && {
              priority: next.priority ? Number(next.priority) : null,
            }),
          }),
          (changed) => (
            <>
              Kept the {named(changed)} for <strong>{nameOf(app)}</strong>.
            </>
          ),
        )
      }
      onClose={onClose}
    >
      <Field group label="They close on">
        <Day
          label="They close on"
          value={deadline}
          onChange={(deadline) => set({ deadline })}
        />
      </Field>
      <PriorityField
        value={priority}
        onChange={(priority) => set({ priority })}
      />
    </Asking>
  );
}

const PAPERS = { cv: "CV", letter: "letter" };

/** The papers it needs before it is ready. */
function Papers(props: SlipProps) {
  const { app, onClose } = props;
  const { typed, set, keep, ...typing } = useRecorded(
    props,
    `papers-${app.id}`,
    ({ required_documents: they }) => ({
      kinds: Object.keys(PAPERS).filter((kind) => they.includes(kind)),
    }),
    {
      kinds: [
        "The list of papers",
        (kinds) =>
          capital(
            named(kinds.map((kind) => PAPERS[kind as keyof typeof PAPERS])),
          ),
      ],
    },
  );
  const { kinds } = typed;
  return (
    <Asking
      title="Which papers do they want?"
      action="Keep it"
      typed={typing}
      onSubmit={() =>
        keep(
          (next) => ({
            required_documents: next.kinds as Patch["required_documents"],
          }),
          () => (
            <>
              Kept the papers for <strong>{nameOf(app)}</strong>.
            </>
          ),
        )
      }
      onClose={onClose}
    >
      {Object.entries(PAPERS).map(([kind, word]) => (
        <Check
          key={kind}
          checked={kinds.includes(kind)}
          onChange={(event) =>
            set({
              kinds: Object.keys(PAPERS).filter((one) =>
                one === kind ? event.target.checked : kinds.includes(one),
              ),
            })
          }
        >
          A {word}
        </Check>
      ))}
      <p className="ch-soft">
        It is ready to send when these are here and nothing they must have is
        open.
      </p>
    </Asking>
  );
}

/** Put a wrong status right, without a stamp. */
function Status({ app, change, onClose, onOpen }: SlipProps) {
  type Stage = Exclude<keyof typeof STAGE_NAMES, "ready">;
  const [stage, setStage] = useState(app.stage as Stage);
  const hints: Partial<Record<Stage, string>> = {
    shortlisted: "Not sent yet",
    applied: "Sent, waiting for an answer",
    closed: "Chai then asks how it ended",
  };
  const stages = Object.keys(STAGE_NAMES).filter(
    (name) => name !== "ready",
  ) as Stage[];
  return (
    <Asking
      title="Fix the status"
      action="Change it"
      onSubmit={async () => {
        if (stage === app.stage) return;
        if (stage !== "closed")
          return change(
            { stage },
            <>
              <strong>{nameOf(app)}</strong> is now {STAGE_NAMES[stage]}.
            </>,
          );
        onOpen("end");
        return false;
      }}
      onClose={onClose}
    >
      <p>Only for mistakes. Stamps are the normal way.</p>
      <Choice
        label="Status"
        options={stages.map((value) => ({
          value,
          label: STAGE_NAMES[value],
          hint: hints[value],
        }))}
        value={stage}
        onChange={setStage}
      />
    </Asking>
  );
}

/** What goes and what stays, before an application is deleted for good. */
function Delete({
  app,
  onClose,
  onOpen,
  onDeleted,
}: SlipProps & {
  /** Leave the page of what is gone. */
  onDeleted?: () => void;
}) {
  const remove = useDeleteApplication();
  const [version] = useState(app.version);
  const stale = isConflict(remove.error);
  const { say } = useSlip();
  /** Delete it and say so. */
  const forGood = () =>
    remove.mutateAsync({ id: app.id, version }).then(
      () => {
        onClose();
        say({
          text: (
            <>
              Deleted <strong>{nameOf(app)}</strong>. The ad stays in Jobs.
            </>
          ),
        });
        onDeleted?.();
      },
      // A newer version needs its own confirmation.
      () => {},
    );
  return (
    <Over title="Delete for good" size="slim" onClose={onClose}>
      <h2 className="ch-sign any">Delete {nameOf(app)}?</h2>
      <GoesAndStays
        goes={[
          "The application",
          ...(app.documents_count
            ? [`${plural(app.documents_count, "version")} of its papers`]
            : []),
          "Its notes and its history",
        ]}
        stays={["The ad, in Jobs", "Profile"]}
      />
      <p>
        This cannot be undone.
        {app.stage !== "closed" &&
          " To only stop working on it, close it instead."}
      </p>
      {remove.error && (
        <Refused error={remove.error} what="That did not work." />
      )}
      <div className="foot">
        {stale ? (
          <TextButton key="back" autoFocus onClick={onClose}>
            Back
          </TextButton>
        ) : app.stage === "closed" ? (
          <TextButton onClick={onClose}>Cancel</TextButton>
        ) : (
          <Button onClick={() => onOpen("end")}>Close it instead</Button>
        )}
        <Button
          disabled={stale}
          busy={remove.isPending && "Deleting"}
          onClick={() => void forGood()}
        >
          Delete for good
        </Button>
      </div>
    </Over>
  );
}

/** How it ended: asked for, or put right when it was closed as this opened. */
function Ends(props: SlipProps) {
  const [closed] = useState(props.app.stage === "closed");
  return closed ? <OtherEnd {...props} /> : <End {...props} />;
}

const SLIPS = {
  sent: Sent,
  end: Ends,
  declined: (props: SlipProps) => <End {...props} start="not_pursued" />,
  refused: (props: SlipProps) => <End {...props} start="rejected" />,
  answer: WhichAnswer,
  invited: Invited,
  offered: Offered,
  other: OtherAnswer,
  time: OtherTime,
  terms: OtherTerms,
  plan: Plan,
  papers: Papers,
  status: Status,
  delete: Delete,
};

/** The slip that is open for an application. */
export function AppSlip({
  open,
  app,
  change,
  ...props
}: Omit<ComponentProps<typeof Delete>, "name"> & { open: SlipName }) {
  const Slip = SLIPS[open];
  const seen = useRef(app.version);
  return (
    <Slip
      {...props}
      name={open}
      app={app}
      change={(patch, text, version = seen.current) =>
        change(patch, text, version).catch((error) => {
          if (isConflict(error) && error.currentVersion !== undefined) {
            // Only another answer can be appended without moving the stage.
            if (open === "other") seen.current = error.currentVersion;
            else if (
              "stage" in patch ||
              "outcome" in patch ||
              "closing_note" in patch ||
              patch.reply?.kind
            )
              throw new ChangedApplication();
          }
          throw error;
        })
      }
    />
  );
}
