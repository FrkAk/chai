import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { isConflict, useApiMutation } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { useDraft } from "../../ui/drafts";
import { Check, Field, Input, Month, Select, Textarea } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { inert } from "../../ui/format";
import { Over } from "../../ui/Over";
import { Waiting } from "../../ui/Trouble";
import { profileChat } from "../ai/talk";
import { refusal } from "../applications/words";
import { KIND_WORDS, periodOf } from "./display";
import type { Kind } from "./model";

type Plan = Schema<"ProfileComparison">;
type Choice = Schema<"Choice">;
type Item = Schema<"ProfileReplacement">;
const answer = `${profileChat}/{message_id}` as const;

/** Clear these edits with the conversation that owns them. */
export const draftKey = (message: string, index: number) =>
  `profile-change-${message}-${index}`;

/** Options and the star come from the server, never from an edit. */
function editable({ options, always_include, ...choice }: Item): Choice {
  return choice;
}

/** Name the section, the job or the new entry that will hold this item. */
function destination(plan: Plan, key?: string | null) {
  if (!key) return "";
  if (key === "ruled_out") return "What I rule out";
  if (key === "looking_for") return "What I look for";
  const entry = plan.before.entries[key];
  if (!entry)
    return plan.into.find((x) => x.kind === "entry" && x.destination === key)
      ?.text;
  const name = [entry.title, entry.organization].filter(Boolean).join(" at ");
  const repeated = Object.values(plan.before.entries).some(
    (other) =>
      other !== entry &&
      other.title === entry.title &&
      other.organization === entry.organization,
  );
  return repeated
    ? [name, periodOf(entry.dates)].filter(Boolean).join(", ")
    : name;
}

/** Include the facts and files when hiding their parent. */
function now(plan: Plan, label: string, shared?: string) {
  const { kind, id, parent_id, index } = plan.targets[label];
  if (kind === "wish")
    return (
      <p key={label}>
        {destination(plan, id)}
        <br />
        {plan.before.sections[id].items[index!].text}
      </p>
    );
  const entry = plan.before.entries[parent_id ?? id];
  const fact = entry.facts[id];
  const stays = plan.into.some((x) => x.kind === kind && x.destination === id);
  const name = destination(plan, parent_id ?? id);
  return (
    <div key={label} className="stack s">
      {!shared && <strong>{name}</strong>}
      {fact ? (
        <p>
          {fact.text} {fact.always_include && <strong>Always in my CV</strong>}
        </p>
      ) : index != null ? (
        <p>{entry.skills[index]}</p>
      ) : (
        <>
          <p>
            {[periodOf(entry.dates), entry.place].filter(Boolean).join(", ")}
          </p>
          {entry.narrative && <p>{entry.narrative}</p>}
          {!stays && (
            <>
              {!!entry.skills.length && <p>{entry.skills.join(", ")}</p>}
              {Object.values(entry.facts).map((line, i) => (
                <p key={i}>
                  {line.text}{" "}
                  {line.always_include && <strong>Always in my CV</strong>}
                </p>
              ))}
              {Object.values(entry.files).map((file, i) => (
                <p key={i}>{file}</p>
              ))}
            </>
          )}
        </>
      )}
    </div>
  );
}

/** Show the destination beside each proposal when it has no common heading. */
function proposedDetails(plan: Plan, item: Item) {
  const at = destination(plan, item.destination);
  switch (item.kind) {
    case "wish":
      return at;
    case "language":
      return "Language";
    case "skill":
      return at ? `Skill for ${at}` : "Skill";
    case "fact":
      return at ? `Fact for ${at}` : "Fact";
    case "entry": {
      const dates = periodOf({
        kind: item.end || item.ongoing ? "period" : "single",
        start: item.start ?? "",
        end: item.end,
        current: !!item.ongoing,
      });
      return [item.organization, item.place, dates].filter(Boolean).join(", ");
    }
  }
}

/** Show a shared heading once and compare only the fields of an entry that change. */
function Comparison({ plan }: { plan: Plan }) {
  const { into, from, targets, before } = plan;
  const first = targets[from[0]];
  const next = into[0];
  const parent = first?.parent_id;
  const shared =
    parent &&
    from.every((label) => targets[label].parent_id === parent) &&
    into.every((x) => x.destination === parent)
      ? parent
      : undefined;
  if (
    from.length === 1 &&
    into.length === 1 &&
    first.kind === "entry" &&
    next.kind === "entry"
  ) {
    const old = before.entries[first.id];
    const fields = [
      ["Title", old.title, next.text],
      ["Organization", old.organization, next.organization],
      ["Place", old.place, next.place],
      [
        "Start date",
        periodOf({ start: old.dates?.start }),
        periodOf({ start: next.start ?? "" }),
      ],
      [
        "End date",
        old.dates?.current ? "Now" : periodOf({ start: old.dates?.end ?? "" }),
        next.ongoing ? "Now" : periodOf({ start: next.end ?? "" }),
      ],
    ].filter(([, was, proposed]) => (was || "") !== (proposed || ""));
    if (fields.length)
      return (
        <>
          <strong>{destination(plan, first.id)}</strong>
          {fields.map(([name, was, proposed]) => (
            <div key={name} className="compare">
              <div>
                <span className="ch-soft">{name} now</span>
                {was || "None"}
              </div>
              <div>
                <span className="ch-soft">Proposed</span>
                <strong>{proposed || "None"}</strong>
              </div>
            </div>
          ))}
        </>
      );
  }
  const groups = plan.skill_groups ?? [];
  const previous = new Map<string, string[]>();
  const order =
    into.find((item) => (item.options?.length ?? 0) > 1)?.options ??
    Object.keys(before.entries);
  /** The answer may name the old facts in a different order from the jobs. */
  function position(label: string) {
    const target = targets[label];
    return order.indexOf(target.parent_id ?? target.id);
  }
  const ordered =
    order.length > 1
      ? [...from].sort((a, b) => position(a) - position(b))
      : from;
  const rest = ordered.filter((label) => {
    const { id, kind, index } = targets[label];
    if (!groups.length || kind !== "skill" || index == null) return true;
    const entry = before.entries[id];
    previous.set(
      id,
      entry.kind === "skill"
        ? [...(previous.get(id) ?? []), entry.skills[index]]
        : entry.skills,
    );
    return false;
  });
  for (const { destination: key } of groups) {
    if (key) previous.set(key, before.entries[key].skills);
  }
  const sources = [...previous.keys()];
  const jobs = sources.filter((id) => before.entries[id].kind !== "skill");
  const hasOld = rest.length > 0 || sources.length > 0;
  return (
    <>
      {shared && <strong>{destination(plan, shared)}</strong>}
      <div className={hasOld && into.length ? "compare" : "stack s"}>
        {hasOld && (
          <div>
            <span className="ch-soft">
              {jobs.length && jobs.length === sources.length && !rest.length
                ? "On your jobs"
                : "Now"}
            </span>
            {rest.map((label) => now(plan, label, shared))}
            {[...previous].map(([id, skills]) => (
              <div key={id}>
                <strong>{destination(plan, id)}</strong>
                <p>{inert(skills.join(", "))}</p>
              </div>
            ))}
          </div>
        )}
        {!!into.length && (
          <div>
            <span className="ch-soft">
              {groups.length ? "In Skills" : from.length ? "Proposed" : "New"}
            </span>
            {groups.map((group) => (
              <div key={group.heading}>
                <strong>{inert(group.heading)}</strong>
                <p>{inert(group.skills.join(", "))}</p>
              </div>
            ))}
            {into.map((item, i) => {
              if (groups.length && item.kind === "skill") return null;
              const details = shared ? "" : proposedDetails(plan, item);
              return (
                <div key={i} className="stack s">
                  {shared ? (
                    <p>{inert(item.text)}</p>
                  ) : (
                    <strong>{inert(item.text)}</strong>
                  )}
                  {details && <p>{details}</p>}
                  {item.always_include && <strong>Always in my CV</strong>}
                </div>
              );
            })}
          </div>
        )}
      </div>
      {!!jobs.length && <p>The jobs keep all their skills.</p>}
    </>
  );
}

/** Edit just the proposed words. Closing returns to a fresh comparison. */
function Edit({
  items,
  change,
  close,
  reset,
}: {
  items: Choice[];
  change: (next: Choice[]) => void;
  close: () => void;
  reset: () => void;
}) {
  // Keep the original groups together even while two headings briefly match.
  const [headings] = useState(() => items.map((item) => item.heading));
  return (
    <Over title="Edit the change" onClose={close}>
      {items.map((item, i) => {
        const set = (part: Partial<Choice>) =>
          change(items.map((one, j) => (i === j ? { ...one, ...part } : one)));
        return (
          <div key={i} className="stack">
            {headings[i] != null && headings.indexOf(headings[i]) === i && (
              <Field label="Heading">
                <Input
                  value={item.heading ?? ""}
                  maxLength={300}
                  onChange={(e) => {
                    const heading = e.target.value;
                    change(
                      items.map((one, j) =>
                        headings[j] === headings[i] ? { ...one, heading } : one,
                      ),
                    );
                  }}
                />
              </Field>
            )}
            <Field
              label={
                item.kind === "entry"
                  ? "Title"
                  : item.kind === "skill"
                    ? "Skill"
                    : "New wording"
              }
            >
              <Textarea
                data-focus={i === 0 ? true : undefined}
                value={item.text}
                onChange={(e) => set({ text: e.target.value })}
              />
            </Field>
            {item.kind === "entry" && (
              <>
                <Field label="Organization">
                  <Input
                    value={item.organization ?? ""}
                    onChange={(e) =>
                      set({ organization: e.target.value || null })
                    }
                  />
                </Field>
                <Field label="Place">
                  <Input
                    value={item.place ?? ""}
                    onChange={(e) => set({ place: e.target.value || null })}
                  />
                </Field>
                <Field group label="Start">
                  <Month
                    label="Start"
                    value={item.start ?? ""}
                    onChange={(v) => set({ start: v || null })}
                  />
                </Field>
                <Field group label="End">
                  <Month
                    label="End"
                    disabled={!!item.ongoing}
                    value={item.end ?? ""}
                    onChange={(v) => set({ end: v || null })}
                  />
                </Field>
                <Check
                  checked={!!item.ongoing}
                  onChange={(e) =>
                    set({ ongoing: e.target.checked, end: null })
                  }
                >
                  Until now
                </Check>
              </>
            )}
          </div>
        );
      })}
      <div className="foot">
        <TextButton onClick={reset}>Use the original suggestion</TextButton>
        <Button main onClick={close}>
          Compare
        </Button>
      </div>
    </Over>
  );
}

/** One press applies only the comparison the owner just read. */
export function Decision({
  message,
  index,
  change,
}: {
  message: string;
  index: number;
  change: Schema<"ProfileProposal">;
}) {
  const draft = useDraft<Choice[]>(draftKey(message, index), []);
  const [editing, edit] = useState(false);
  const edits = draft.value.length ? draft.value : undefined;
  const path = { message_id: message };
  const pending = change.status === "pending";
  const here = useRef<HTMLElement>(null);
  const read = useQuery({
    queryKey: ["profile-change", message, index, edits],
    queryFn: ({ signal }) =>
      call(
        api.POST(`${answer}/compare`, {
          params: { path },
          body: { index, edits },
          signal,
        }),
      ),
    enabled: pending && !editing,
    placeholderData: (previous) => previous,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
  const plan = read.data;
  const decision = useApiMutation({
    touches: ["career", "preferences"],
    mutationFn: (what: "save" | "skip" | "undo") =>
      what === "save"
        ? call(
            api.POST(`${answer}/save`, {
              params: { path },
              body: { index, edits, digest: plan!.digest },
            }),
          )
        : call(
            api.POST(`${answer}/${what}`, {
              params: { path },
              body: { index },
            }),
          ),
    onSuccess: () => draft.reset(),
    onError: (error) => {
      if (pending && isConflict(error)) void read.refetch();
    },
    onSettled: () => here.current?.focus({ preventScroll: true }),
  });
  const offline = useOffline();
  const busy =
    offline || decision.isPending || read.isFetching || read.isPlaceholderData;
  const items = edits ?? plan?.into.map(editable) ?? [];
  const required = plan?.into.some(
    (item) =>
      (item.kind === "entry" && !item.entry_kind) ||
      (!!item.options?.length && !item.destination),
  );
  const status = {
    saved: "Saved in Profile.",
    undone: "Put back.",
    skipped: "Left out.",
    expired: "This change expired when you restored your data.",
  };
  const remove = plan && !plan.into.length;
  const hide = plan?.from.some((label) => plan.targets[label].index === null);
  const join =
    plan &&
    plan.from.length > 1 &&
    plan.from.every((l) => plan.targets[l].kind === "fact") &&
    plan.into.length === 1 &&
    plan.into[0].kind === "fact";
  /** Name what this press will do to the whole change. */
  function saveLabel(shown: Plan) {
    if (join) return "Join facts";
    if (
      shown.skill_groups?.length &&
      shown.into.every((item) => item.kind === "skill")
    ) {
      const moving = shown.from.some(
        (label) =>
          shown.before.entries[shown.targets[label].id]?.kind === "skill",
      );
      const existing = shown.skill_groups.some((group) => group.destination);
      return (
        (moving || existing ? "Save " : "Add ") +
        (shown.skill_groups.length === 1 ? "group" : "groups")
      );
    }
    if (remove) return hide ? "Hide" : "Remove";
    if (shown.from.length) return "Save change";
    return shown.into.length === 1
      ? "Add " + shown.into[0].kind
      : "Add changes";
  }
  return (
    <section
      className="stack s pick-change"
      aria-label={`Change ${index + 1}`}
      tabIndex={-1}
      ref={here}
    >
      {decision.error && (
        <p role="alert">
          {isConflict(decision.error)
            ? pending
              ? "Your profile changed. Check the comparison again."
              : "This changed again. Chai could not put it back."
            : refusal(decision.error)}
        </p>
      )}
      {change.status !== "pending" ? (
        <div className="ch-acts">
          <strong>{status[change.status]}</strong>
          {change.status === "saved" && (
            <TextButton disabled={busy} onClick={() => decision.mutate("undo")}>
              Undo
            </TextButton>
          )}
        </div>
      ) : (
        <>
          {read.error ? (
            <p role="alert">
              {isConflict(read.error)
                ? "This no longer matches your profile. Ask again."
                : refusal(read.error)}
            </p>
          ) : !plan ? (
            !editing && <Waiting>Reading the change</Waiting>
          ) : (
            <>
              <Comparison plan={plan} />
              {plan.into.map((item, i) => {
                const set = (part: Partial<Choice>) =>
                  draft.change(
                    items.map((one, j) =>
                      i === j ? { ...one, ...part } : one,
                    ),
                  );
                if (
                  item.kind === "entry" &&
                  item.destination?.startsWith("new:")
                )
                  return (
                    <Field label="Type of entry" key={i}>
                      <Select
                        disabled={decision.isPending}
                        value={items[i].entry_kind ?? ""}
                        onChange={(e) =>
                          set({ entry_kind: e.target.value as Kind })
                        }
                      >
                        <option disabled value="">
                          Choose a type
                        </option>
                        {Object.entries(KIND_WORDS).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v.is}
                          </option>
                        ))}
                      </Select>
                    </Field>
                  );
                if ((item.options?.length ?? 0) > 1)
                  return (
                    <Field label="Where to save it" key={i}>
                      <Select
                        disabled={decision.isPending}
                        value={items[i].destination ?? ""}
                        onChange={(e) => set({ destination: e.target.value })}
                      >
                        <option disabled value="">
                          Choose where
                        </option>
                        {item.options!.map((k) => (
                          <option key={k} value={k}>
                            {destination(plan, k)}
                          </option>
                        ))}
                      </Select>
                    </Field>
                  );
              })}
              {join && (
                <p>
                  The new fact replaces the old ones. Saved papers stay as they
                  are.
                </p>
              )}
              {remove && hide && (
                <p>
                  Chai hides the entry or fact. Saved papers stay as they are.
                </p>
              )}
              {Object.keys(plan.before.sections).length > 0 && (
                <p>This changes what chai checks jobs against.</p>
              )}
            </>
          )}
          <div className="ch-acts">
            {plan && !read.error && (
              <Button
                disabled={busy || required}
                onClick={() => decision.mutate("save")}
              >
                {saveLabel(plan)}
              </Button>
            )}
            {!!items.length && (
              <TextButton disabled={busy} onClick={() => edit(true)}>
                Edit
              </TextButton>
            )}
            <TextButton disabled={busy} onClick={() => decision.mutate("skip")}>
              {join ? "Keep separate" : "Leave out"}
            </TextButton>
            {read.error && (
              <TextButton disabled={busy} onClick={() => void read.refetch()}>
                Read again
              </TextButton>
            )}
          </div>
          {editing && (
            <Edit
              items={items}
              change={draft.change}
              close={() => edit(false)}
              reset={() => {
                draft.drop();
                edit(false);
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
