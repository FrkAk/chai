import { isConflict, useApiMutation } from "../../query/mutation";
import { onceGone } from "../../shell/Main";
import { TextButton } from "../../ui/Button";
import { named, plural } from "../../ui/format";
import { useSlip } from "../../ui/Slip";
import { writes, type Entry, type Highlight } from "./data";
import { verifying } from "./model";

/** What an entry is called in a sentence. */
const nameOf = (kind: string) =>
  kind === "experience"
    ? "job"
    : ["project", "language"].includes(kind)
      ? kind
      : "entry";

/** What of an entry job checks cannot use yet, in a sentence. */
export function staysOut({ kind, needs_check }: Entry, lines: number) {
  const name = nameOf(kind);
  const these = lines === 1 ? "this line" : "these lines";
  const what = [needs_check && `this ${name}`, lines && these]
    .filter(Boolean)
    .join(" and ");
  const them = Number(needs_check) + lines === 1 ? "it" : "them";
  return `Job checks can use ${what} only after you check ${them}.${
    needs_check && name === "job"
      ? " Until then your totals leave the job out."
      : ""
  }`;
}

/** Which of these entries job checks cannot use yet, by name. */
export function onlyChecked(entries: Entry[]) {
  const names = entries.flatMap(({ needs_check, title }) =>
    needs_check ? title : [],
  );
  return (
    names.length > 0 &&
    `Job checks can use ${named(names)} only after you check ${names.length === 1 ? "it" : "them"} in Profile.`
  );
}

/**
 * What of an entry job checks cannot use yet, and the yes to exactly that, as
 * it stands here. Nothing if they can use all of it.
 */
export function StaysOut({
  entry,
  lines,
  onReviewed,
  closed,
}: {
  entry: Entry;
  lines: Highlight[];
  onReviewed?: () => void;
  /** Only say it. */
  closed?: boolean;
}) {
  const waiting = lines.filter((line) => line.needs_check);
  if (!entry.needs_check && !waiting.length) return null;
  // An untouched import can also say "Not checked". Then name exactly what the yes covers.
  const listed = lines.every((line) => line.approved || line.needs_check);
  return (
    <div className="stack s">
      <p>{staysOut(entry, waiting.length)}</p>
      {waiting.length > 0 && (
        <ul className={listed ? "cv-listed" : undefined}>
          {waiting.map(({ id, text }) => (
            <li className="any" key={id}>
              {text}
            </li>
          ))}
        </ul>
      )}
      {!closed && <Yes entry={entry} lines={waiting} onReviewed={onReviewed} />}
    </div>
  );
}

/** Check the entry, if it waits, and these lines, by the versions shown. */
function Yes({
  entry,
  lines,
  onReviewed,
}: {
  entry: Entry;
  lines: Highlight[];
  onReviewed?: () => void;
}) {
  const { say } = useSlip();
  const facts = [...(entry.needs_check ? [entry] : []), ...lines];
  const review = useApiMutation({
    touches: ["career", "documents"],
    mutationFn: () => writes.review(verifying(facts)),
    onSuccess: () =>
      say({
        text: `Checked ${[
          entry.needs_check && entry.title,
          lines.length > 0 && plural(lines.length, "line"),
        ]
          .filter(Boolean)
          .join(" and ")}.`,
      }),
    onError: (error) =>
      say({
        text: isConflict(error)
          ? `This ${nameOf(entry.kind)} changed. Read it again before you check it.`
          : "Chai could not confirm your answer. Look in Profile.",
        stays: "refused",
      }),
  });
  return (
    <span className="ch-acts">
      <TextButton
        busy={review.isPending && "Checking"}
        onClick={({ currentTarget }) => {
          const article = currentTarget.closest("article");
          onceGone(currentTarget, () =>
            article?.querySelector("button")?.focus(),
          );
          review.mutate(undefined, { onSettled: onReviewed });
        }}
      >
        {facts.length > 1 ? "Yes, all of it is true" : "Yes, it is true"}
      </TextButton>
    </span>
  );
}
