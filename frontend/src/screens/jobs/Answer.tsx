import { Fragment, type ReactNode } from "react";
import { TextButton } from "../../ui/Button";
import type { pointsOf } from "./marks";
import type { Job } from "./model";
import { capMarks } from "./summary";

/** Leads to the words of a quote, if they are marked in the ad. */
export type Finder = (quote: string) => ((quote: string) => void) | undefined;

/** Words of the ad or of the person. Those that are marked in the ad lead there. */
function Quote({
  of,
  find,
  children = (
    <q>
      <bdi>{capMarks(of)}</bdi>
    </q>
  ),
}: {
  of: string;
  find?: (quote: string) => void;
  /** What the checker calls them. */
  children?: ReactNode;
}) {
  return find ? (
    <TextButton
      className="to-job"
      title="Show it in the ad"
      onClick={() => find(of)}
    >
      {children}
    </TextButton>
  ) : (
    children
  );
}

/** What an answer rests on: the lines the ad breaks, its points, and what is still open. */
export default function Answer({
  verdict,
  points,
  finder,
}: {
  verdict: NonNullable<Job["verdict"]>;
  points: ReturnType<typeof pointsOf>;
  finder: Finder;
}) {
  const { rows, quotes, rules_out: broken, check = [] } = verdict;
  // What stands beside a line or a point already is not said twice.
  const said = quotes.filter(
    (quote) => ![...rows, ...broken].some((one) => one.quote === quote),
  );
  if (!said.length && !broken.length && !rows.length && !check.length)
    return null;
  return (
    <dl className="ch-said">
      {said.length > 0 && <dt>The ad says</dt>}
      {said.map((quote, index) => (
        <dd key={index}>
          <Quote of={quote} find={finder(quote)} />
        </dd>
      ))}
      {broken.map(({ line, quote }, index) => (
        <Fragment key={index}>
          <dt>You said</dt>
          <dd>
            <Quote of={line} />
          </dd>
          {quote && (
            <>
              <dt>The ad says</dt>
              <dd>
                <Quote of={quote} find={finder(quote)} />
              </dd>
            </>
          )}
        </Fragment>
      ))}
      {points.length > 0 && <dt>They ask</dt>}
      {points.map(
        ({ asks, quote, found, note, line, gone, kind, says }, index) => (
          <dd className="point" key={index}>
            {asks ? (
              <Quote of={quote} find={finder(quote)}>
                <bdi>{capMarks(asks)}</bdi>
              </Quote>
            ) : found ? (
              <Quote of={quote} find={finder(quote)} />
            ) : (
              "Chai could not verify the words of this point"
            )}
            <br />
            <strong className={`${kind} sq`}>{says}</strong>
            {note || line ? (
              <>
                : <bdi>{capMarks(note || line)}</bdi>
              </>
            ) : (
              gone &&
              ": chai cannot show what this rests on. Your profile or your wishes may have changed."
            )}
          </dd>
        ),
      )}
      {check.length > 0 && <dt>Ask or check before you apply</dt>}
      {check.map((text, index) => (
        <dd key={index}>
          <bdi>{capMarks(text)}</bdi>
        </dd>
      ))}
    </dl>
  );
}
