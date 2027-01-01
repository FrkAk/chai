import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, call, type Schema } from "../../api/client";
import { isConflict, useApiMutation } from "../../query/mutation";
import { Button, TextButton } from "../../ui/Button";
import { Fold } from "../../ui/Fold";
import { Check } from "../../ui/Field";
import { useOffline } from "../../ui/Frame";
import { Over } from "../../ui/Over";
import { Waiting } from "../../ui/Trouble";
import { inert, plural } from "../../ui/format";
import { profileChat } from "../ai/talk";
import { refusal } from "../applications/words";
import { KIND_WORDS, PARTS, partOf, periodOf } from "./display";
import { EMPLOYMENTS, LEVELS } from "./entry";
import { groups } from "./model";
import "./compare.css";

type Row = Schema<"ComparedRow">;
type Entry = Row["after"];
type Fact = Schema<"ComparedFact">;
const hidden = "Hidden, you can bring it back";
const route = `${profileChat}/{message_id}/organization` as const;

/** A title alone may name more than one job. */
function name(
  entry: Pick<Entry, "title" | "organization" | "dates" | "detail">,
  employer = "",
) {
  return inert(
    [
      entry.title,
      entry.organization !== employer && entry.organization,
      periodOf(entry.dates),
      entry.detail,
    ]
      .filter(Boolean)
      .join(" · "),
  );
}

/** Keep the star and the owner's instructions beside the words. */
function factText(fact?: Fact) {
  if (!fact) return "";
  return [
    fact.text,
    fact.proof && `“${fact.proof.text}”`,
    fact.web && "Pages to check",
    fact.warning,
    fact.always_include && "Always in my CV",
    !fact.approved && "Not checked",
    fact.visibility === "hidden" && hidden,
    fact.visibility === "ask" && "Ask me first",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Compare a field only if its value changes, keeping each pair together on a phone. */
function differences(
  { before: a, after: b }: Row,
  rows: Row[],
  heading: boolean,
  employer: string,
) {
  const fields: [string, string, string][] = [];
  /** Leave identical fields out of both columns. */
  function field(label: string, old?: string | null, next?: string | null) {
    if ((old || "") !== (next || ""))
      fields.push([label, inert(old || ""), inert(next || "")]);
  }
  if (a) {
    field("", KIND_WORDS[a.kind].is, KIND_WORDS[b.kind].is);
    if (heading) field("", name(a, employer), name(b, employer));
  } else if (
    !["skill", "experience", "project", "education", "language"].includes(
      b.kind,
    )
  )
    field("", null, KIND_WORDS[b.kind].is);
  field("Place", a?.place, b.place);
  field("", a?.narrative, b.narrative);

  if (a?.job?.id !== b.job?.id)
    field(
      heading || !a ? "Job" : "",
      a?.job ? name(a.job) : a ? "On its own" : "",
      b.job ? name(b.job) : "On its own",
    );
  /** Older metadata can contain values without a current form label. */
  function work(
    entry: Entry | null,
    key: string,
    labels: Record<string, string>,
  ) {
    const value = entry?.work[key];
    return value ? (labels[value] ?? value) : "";
  }
  field(
    "Work type",
    work(a, "employment_kind", EMPLOYMENTS),
    work(b, "employment_kind", EMPLOYMENTS),
  );
  field("Level", work(a, "job_level", LEVELS), work(b, "job_level", LEVELS));
  if (!!a?.separate !== b.separate)
    field(
      "Titles at this employer",
      a ? (a.separate ? "Separate" : "Together") : "",
      b.separate ? "Separate" : "Together",
    );
  if ((a?.verified ?? true) !== b.verified)
    field(
      "",
      a && (a.verified ? "Checked" : "Not checked"),
      b.verified ? "Checked" : "Not checked",
    );
  if ((a?.visibility ?? "visible") !== b.visibility)
    field(
      "",
      a?.visibility === "ask" ? "Ask me first" : a ? "Use it" : "",
      b.visibility === "hidden"
        ? hidden
        : b.visibility === "ask"
          ? "Ask me first"
          : "Use it",
    );
  const hiding = b.visibility === "hidden";
  if (hiding && a && Object.keys(a.files).length)
    field("Files", Object.values(a.files).join(", "), hidden);
  const old = a?.skills ?? [];
  const removed = old.filter((s) => !b.skills.includes(s));
  const added = b.skills.filter((s) => !old.includes(s));
  if (hiding && old.length) field("Skills", old.join(", "), hidden);
  else if (a || b.kind !== "skill") {
    if (removed.length || added.length)
      field("Skills", removed.join(", "), added.join(", "));
    else field("Skills", old.join(", "), b.skills.join(", "));
  }
  const facts = a?.facts ?? {};
  // The service preserves Profile's creation order for equal positions.
  const order = Object.keys(b.facts).sort(
    (x, y) => b.facts[x].position - b.facts[y].position,
  );
  const oldOrder = Object.keys(facts)
    .filter((id) => b.facts[id])
    .sort((x, y) => facts[x].position - facts[y].position);
  const changedOrder = order
    .filter((id) => facts[id])
    .some((id, i) => oldOrder[i] !== id);
  if (changedOrder)
    field(
      "New order",
      "",
      order.map((id) => "• " + factText(b.facts[id])).join("\n"),
    );
  const lastExisting = order.indexOf(oldOrder.at(-1) ?? "");
  for (const id of new Set([...order, ...Object.keys(facts)])) {
    const was = facts[id],
      next = b.facts[id];
    const index = order.indexOf(id);
    const placement =
      !changedOrder && next && !was && index < lastExisting
        ? index
          ? "After “" + b.facts[order[index - 1]].text + "”"
          : "First"
        : "";
    const origin = rows.find((row) => row.before?.facts[id])?.before;
    if (!next && rows.some((row) => row.after.facts[id])) continue;
    if (changedOrder && !was && !origin) continue;
    if (hiding && next && next.visibility === was?.visibility) {
      field("", factText(was), hidden);
      continue;
    }
    if (!was && origin) {
      const previous = factText(origin.facts[id]);
      const text = factText(next);
      const source = a ? "From " + name(origin, employer) : "";
      field(
        "",
        [source, previous !== text && previous].filter(Boolean).join(" · "),
        [text, placement].filter(Boolean).join(" · "),
      );
    } else
      field(
        "",
        factText(was),
        [factText(next), placement].filter(Boolean).join(" · "),
      );
  }
  return fields;
}

/** One key for a move and both its ends. */
const choice = (row: Row) => row.group ?? row.key;

/** Independent additions share the same job heading. */
const addition = (row: Row) => /^(fact|skill):/.test(row.key);

/** A withheld fact or a page needs an explicit choice. */
const needsCheck = (row: Row) =>
  Object.values(row.after.facts).some((fact) => fact.web || fact.warning);

/** Describe only relationships present in both snapshots. */
function summary(
  rows: Row[],
  employer = "",
): {
  label: string;
  save?: string;
  split?: boolean;
} {
  const original = rows.filter((r) => r.before);
  const remaining = rows.filter((r) => r.after.visibility !== "hidden");
  const source = original[0]?.before;
  if (rows.length > 1) {
    if (
      source &&
      original.length === 1 &&
      remaining.length === rows.length &&
      source.organization &&
      rows.every(
        (r) =>
          r.after.kind === "experience" &&
          r.after.organization === source.organization,
      )
    )
      return {
        label: `${source.title} becomes ${plural(rows.length, "title")} at ${source.organization}.`,
        save: plural(rows.length, "title"),
        split: true,
      };
    if (
      rows.length === 2 &&
      original.length === 2 &&
      remaining.length === 1 &&
      rows.every(
        (r) =>
          r.before?.kind === "experience" &&
          r.before.organization === source?.organization,
      )
    )
      return { label: "Two job entries become one.", save: "joined job" };
    return {
      label: `Change ${plural(rows.length, "entry", "entries")} together.`,
    };
  }
  const { before, after } = rows[0];
  if (after.job && after.job.id !== before?.job?.id) {
    const job = after.job;
    const destination = [
      job.title + (job.organization ? " at " + job.organization : ""),
      periodOf(job.dates),
      job.detail,
    ]
      .filter(Boolean)
      .join(" · ");
    return {
      label: `${name(after)} ${before ? "moves" : "goes"} under ${destination}.`,
      save: "project link",
    };
  }
  return { label: name(before ?? after, employer) };
}

/** Show the count of all changes that are still folded. */
function fold(lines: ReactNode[], limit: number) {
  const more = lines.length - limit;
  return (
    <>
      {lines.slice(0, limit)}
      {more > 0 && (
        <Fold title={plural(more, "more change")}>{lines.slice(limit)}</Fold>
      )}
    </>
  );
}

/** Keep both headings visible when the columns wrap into a single list. */
function Pair({ fields }: { fields: ReturnType<typeof differences> }) {
  const additions = fields.every(([, old]) => !old);
  const sides = additions ? [2] : [1, 2];
  return (
    <div className={additions ? "stack s" : "entry-pair"}>
      {sides.map((side) => (
        <div key={side} className="stack s">
          {!additions && (
            <span className="ch-soft">{side === 1 ? "Today" : "Proposed"}</span>
          )}
          {fields.map((field, i) => (
            <p key={i}>
              {field[0] && field[side] && (
                <strong>
                  {field[0]}
                  {field[side].includes("\n") ? <br /> : " "}
                </strong>
              )}
              {field[side] || "None"}
            </p>
          ))}
        </div>
      ))}
    </div>
  );
}

/** Put each fact at its destination once, with its source when it moved. */
function EntryChange({
  row,
  rows,
  employer,
}: {
  row: Row;
  rows: Row[];
  employer: string;
}) {
  const { before, after } = row;
  const heading = rows.length > 1;
  const fields = differences(row, rows, heading, employer);
  const moved = rows.filter(
    (r) =>
      r !== row &&
      Object.keys(r.before?.facts ?? {}).some((id) => after.facts[id]),
  );
  const origin = moved.map((r) => name(r.before!, employer)).join(", ");
  const mixed = rows.some((r) => r.after.kind !== after.kind);
  const kind =
    after.kind === "experience"
      ? "job"
      : after.kind === "education"
        ? "education entry"
        : after.kind === "skill"
          ? "skill group"
          : KIND_WORDS[after.kind].is.toLowerCase();
  if (!before)
    return (
      <div className="stack s">
        {heading && <strong>{name(after, employer)}</strong>}
        {after.kind === "skill" && heading && (
          <p>{inert(after.skills.join(", "))}</p>
        )}
        {(mixed || origin || after.kind !== "skill") && (
          <span className="ch-soft">
            {mixed ? "New " + kind : origin ? "New" : "New entry"}
            {origin && ", from " + inert(origin)}
          </span>
        )}
        {fold(
          fields.map(([label, old, next], i) => (
            <p key={i}>
              {label && <strong>{label} </strong>}
              {old && (
                <>
                  Today {old}
                  <br />
                  Proposed{" "}
                </>
              )}
              {next}
            </p>
          )),
          4,
        )}
      </div>
    );
  const identity = heading && name(before) === name(after);
  if (!fields.length && !identity) return null;
  return (
    <div className="stack s">
      {identity && <strong>{name(before, employer)}</strong>}
      {!!fields.length && <Pair fields={fields.slice(0, 4)} />}
      {fields.length > 4 && (
        <Fold title={plural(fields.length - 4, "more change")}>
          <Pair fields={fields.slice(4)} />
        </Fold>
      )}
    </div>
  );
}

/** Profile nests a linked project under its job. */
const sectionOf = ({ after }: Row) =>
  partOf(after.job ? "experience" : after.kind);

/** Reuse the comparison with any source of proposed Profile entries. */
export function CompareEntries({
  rows,
  cv,
  pages,
  omit,
  toggle,
  busy,
}: {
  rows: Row[];
  cv: boolean;
  pages: string[];
  omit: string[];
  toggle: (key: string) => void;
  busy: boolean;
}) {
  const setsByPart = [...groups(rows, choice).values()].map((set) =>
    PARTS.flatMap((part) => set.filter((row) => sectionOf(row) === part.id)),
  );
  const sections = groups(setsByPart, (set) => sectionOf(set[0]));
  return (
    <div className="entry-comparison stack l">
      {PARTS.map((part) => {
        const sets = sections.get(part.id);
        if (!sets) return null;
        const employer = sets[0][0].after.organization;
        const shared =
          part.id === "work" &&
          sets.length > 1 &&
          sets.every((set) =>
            set.every(
              (r) =>
                r.after.organization === employer &&
                (!r.before || r.before.organization === employer),
            ),
          )
            ? employer
            : "";
        return (
          <section key={part.id} className="stack s">
            <h2 className="ch-sign">
              {part.title}
              {shared && " · " + inert(shared)}
            </h2>
            {fold(
              sets.map((set, index) => {
                const row = set[0],
                  key = choice(row),
                  checked = !omit.includes(key);
                if (addition(row)) {
                  const fact = Object.values(row.after.facts)[0];
                  const previous = sets[index - 1]?.[0];
                  const heading = name(row.after, shared);
                  return (
                    <div key={key}>
                      {(!previous ||
                        !addition(previous) ||
                        name(previous.after, shared) !== heading) && (
                        <h3 className="ch-sign">{heading}</h3>
                      )}
                      <section className="entry-choice">
                        <Check
                          checked={checked}
                          disabled={busy}
                          onChange={() => toggle(key)}
                          aria-describedby={fact ? key : undefined}
                        >
                          <strong>
                            {inert(fact?.text ?? row.after.skills[0])}
                          </strong>
                        </Check>
                        {fact && (
                          <div id={key} className="entry-proposal ch-soft">
                            {fact.proof && (
                              <p>
                                {cv ? "From your CV" : "You wrote"}: “
                                {inert(fact.proof.text)}”
                              </p>
                            )}
                            {fact.warning && <p>{fact.warning}</p>}
                            {fact.web && (
                              <p>
                                {pages.length === 1
                                  ? "Page to check"
                                  : "Pages to check"}
                                {pages.length > 0 &&
                                  ": " + inert(pages.join("\n"))}
                              </p>
                            )}
                            {fact.always_include && <p>Always in my CV</p>}
                            {!fact.approved && <p>Not checked</p>}
                          </div>
                        )}
                      </section>
                    </div>
                  );
                }
                const action = summary(set, shared);
                const rename =
                  set.length === 1 &&
                  row.before &&
                  name(row.before) !== name(row.after);
                const skills =
                  set.length === 1 && !row.before && row.after.kind === "skill";
                return (
                  <section key={key} className="entry-choice">
                    <Check
                      checked={checked}
                      disabled={busy}
                      onChange={() => toggle(key)}
                    >
                      {rename && row.before ? (
                        <span className="entry-pair">
                          <span>
                            <span className="ch-soft">Today</span>
                            <strong>{name(row.before, shared)}</strong>
                          </span>
                          <span>
                            <span className="ch-soft">Proposed</span>
                            <strong>{name(row.after, shared)}</strong>
                          </span>
                        </span>
                      ) : (
                        <strong>{inert(action.label)}</strong>
                      )}
                      {skills && " · " + inert(row.after.skills.join(", "))}
                    </Check>
                    {(checked || set.some(needsCheck)) && (
                      <div className="entry-proposal stack s">
                        {fold(
                          set.map((r, i) => (
                            <div key={r.key} className="stack s">
                              {i > 0 &&
                                sectionOf(set[i - 1]) !== sectionOf(r) && (
                                  <h3 className="ch-sign">
                                    {
                                      PARTS.find((p) => p.id === sectionOf(r))!
                                        .title
                                    }
                                  </h3>
                                )}
                              <EntryChange
                                row={r}
                                rows={set}
                                employer={
                                  shared ||
                                  (action.split ? row.after.organization : "")
                                }
                              />
                            </div>
                          )),
                          5,
                        )}
                      </div>
                    )}
                  </section>
                );
              }),
              4,
            )}
          </section>
        );
      })}
    </div>
  );
}

/** A save always names the comparison that is still on the screen. */
export function CompareOrganization({
  message,
  quotes,
  onClose,
}: {
  message: string;
  quotes: Schema<"Quote">[];
  onClose: () => void;
}) {
  const [excluded, setOmit] = useState<string[]>([]);
  const [accepted, setAccepted] = useState<string[]>([]);
  const params = { path: { message_id: message } };
  const read = useQuery({
    queryKey: ["compare-profile", message],
    queryFn: ({ signal }) => call(api.POST(route, { params, signal })),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  const plan = read.data;
  const omit = [
    ...new Set(
      plan?.rows
        .filter(
          (row) =>
            excluded.includes(choice(row)) ||
            (needsCheck(row) && !accepted.includes(choice(row))),
        )
        .map(choice),
    ),
  ];
  const save = useApiMutation({
    touches: ["career"],
    mutationFn: (skip: boolean) =>
      skip
        ? call(api.POST(`${route}/skip`, { params }))
        : call(
            api.POST(`${route}/save`, {
              params,
              body: { digest: plan!.digest, omit },
            }),
          ),
    onSuccess: onClose,
  });
  const busy = useOffline() || save.isPending || read.isFetching;
  const stale = isConflict(save.error);
  const picked = plan?.rows.filter((row) => !omit.includes(choice(row))) ?? [];
  const count = picked.length;
  const single =
    count > 0 && picked.every((r) => choice(r) === choice(picked[0]));
  const saving =
    (picked.some(addition) && plural(count, "change")) ||
    (single && summary(picked).save) ||
    (count &&
    picked.every((r) => r.after.kind === "skill" && r.after.skills.length)
      ? plural(count, "skill group")
      : plural(count, "entry", "entries"));
  return (
    <Over title="Compare changes" size="wide" onClose={onClose}>
      <p>Save only what’s true. Saved facts can go into your CV.</p>
      {quotes.map((q, i) => (
        <p key={i}>“{inert(q.text)}”</p>
      ))}
      {read.isFetching ? (
        <Waiting>Reading the change</Waiting>
      ) : read.error ? (
        <p role="alert">
          {isConflict(read.error)
            ? "This no longer matches your profile. Ask again."
            : refusal(read.error)}
        </p>
      ) : (
        plan && (
          <CompareEntries
            rows={plan.rows}
            cv={plan.cv}
            pages={plan.pages}
            omit={omit}
            busy={busy || stale}
            toggle={(key) => {
              setAccepted(
                omit.includes(key)
                  ? [...accepted, key]
                  : accepted.filter((k) => k !== key),
              );
              setOmit(
                omit.includes(key)
                  ? excluded.filter((k) => k !== key)
                  : [...excluded, key],
              );
            }}
          />
        )
      )}
      {save.error && (
        <p role="alert">
          {stale
            ? "Your profile changed. Check the comparison again."
            : refusal(save.error)}
        </p>
      )}
      <div className="foot">
        <TextButton disabled={busy} onClick={() => save.mutate(true)}>
          Leave out all
        </TextButton>
        {stale ? (
          <Button
            main
            disabled={busy}
            onClick={() => {
              setAccepted([]);
              save.reset();
              void read.refetch();
            }}
          >
            Compare again
          </Button>
        ) : (
          <Button
            main
            disabled={busy || !!read.error || !plan || !count}
            onClick={() => save.mutate(false)}
          >
            Save {saving}
          </Button>
        )}
      </div>
    </Over>
  );
}
