import { Fragment, type CSSProperties, type ReactNode } from "react";
import { jobBlocks, type Stretch } from "./jobBlocks";
import { cx } from "./cx";
import { inert } from "./format";
import { marksIn, piecesOf, type Mark } from "./quoted";

/** Words as they are marked in an ad, to say elsewhere what the mark means. */
export function MarkedAs({
  kind,
  children,
}: Pick<Mark, "kind"> & { children: ReactNode }) {
  return <span className={`q ${kind} sq`}>{children}</span>;
}

/**
 * Words with their marks. They come from outside and are drawn as plain text only. Each
 * mark starts with its square, and `at` is the quote whose words the person asked for.
 */
function reader(text: string, marks: readonly Mark[], at?: string) {
  const marked = marksIn(text, marks);
  return (part: Stretch = { from: 0, to: text.length }) =>
    piecesOf(marked, part).map(({ from, to, on }) => {
      const notes = on.flatMap(({ ends, mark }) => (ends && mark.note) || []);
      const here = on.some(({ mark }) => mark.quote === at);
      let drawn: ReactNode = (
        <>
          {inert(text.slice(from, to))}
          {[...new Set(notes)].map((note) => (
            <span key={note} className="unseen" lang="en">
              {" "}
              ({note})
            </span>
          ))}
        </>
      );
      for (const lane of [...new Set(on.map((one) => one.lane))].sort()) {
        const same = on.filter((one) => one.lane === lane);
        drawn = (
          <span
            className={cx(
              "q",
              same[0].mark.kind,
              same.some(({ starts }) => starts) && "sq",
              here && "at",
            )}
            style={{ "--lane": lane } as CSSProperties}
            tabIndex={here ? -1 : undefined}
          >
            {drawn}
          </span>
        );
      }
      return <Fragment key={from}>{drawn}</Fragment>;
    });
}

/** One line of an ad that stands outside its text, such as the name of the job. */
export const AdLine = ({
  text,
  marks,
  at,
}: {
  text: string;
  marks: readonly Mark[];
  at?: string;
}) => reader(text, marks, at)();

/** An ad as it was written, on every page that shows one. */
export function JobText({
  text,
  title,
  lang,
  marks = [],
  at,
}: {
  text: string;
  /** The name of the job, if the page does not have it as its own heading. */
  title?: string;
  lang?: string;
  marks?: readonly Mark[];
  /** The quote whose words are looked for. */
  at?: string;
}) {
  const Heading = title ? "h3" : "h2";
  const read = reader(text, marks, at);
  return (
    <div className="job-text" lang={lang}>
      {title && (
        <h2 className="job-name">
          <AdLine text={title} marks={marks} />
        </h2>
      )}
      {jobBlocks(text).map(({ kind, parts, close }, index) =>
        kind === "heading" ? (
          <Heading key={index}>{read(parts[0])}</Heading>
        ) : kind === "list" ? (
          <ul key={index}>
            {parts.map((part) => (
              <li key={part.from}>{read(part)}</li>
            ))}
          </ul>
        ) : (
          <p key={index} className={close ? "close" : undefined}>
            {read(parts[0])}
          </p>
        ),
      )}
    </div>
  );
}
